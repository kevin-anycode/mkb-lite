from __future__ import annotations

import ipaddress
import json
import logging
import os
import shutil
import socket
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlparse

import httpx
import uvicorn

from mkb_core.api.app import (
    ApiServices,
    ModelApiServices,
    SelectionSearchApiServices,
    create_app,
)
from mkb_core.generation.answer import AnswerService
from mkb_core.generation.routing import RoutingGenerationClient
from mkb_core.models.catalog import ModelCatalog
from mkb_core.models.downloader import ResumableDownloader
from mkb_core.models.hardware import HardwareDetector
from mkb_core.models.installation import InstallationService
from mkb_core.runtime import boot_trace
from mkb_core.runtime.hotkey_state import NativeHotkeyState
from mkb_core.runtime.model_controller import RuntimeModelController, rebuild_existing_indexes
from mkb_core.service.ask import AskService
from mkb_core.service.catalog import Catalog
from mkb_core.service.cloud_model import CloudModelService
from mkb_core.service.config import ServiceConfig
from mkb_core.service.conversations import ConversationService
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.document_compare import DocumentCompareService
from mkb_core.service.document_scan import DocumentScanService
from mkb_core.service.duplicate_scan import DuplicateScanService
from mkb_core.service.excel_query import ExcelQueryService
from mkb_core.service.favorites import FavoriteService
from mkb_core.service.file_index import FileIndexService, FileIndexWatcher
from mkb_core.service.file_tools import FileToolsService
from mkb_core.service.hotkey_settings import HotkeySettingsService
from mkb_core.service.importer import ImportWorker
from mkb_core.service.jobs import JobService
from mkb_core.service.navigation import NavigationSignalService
from mkb_core.service.notifications import NotificationService
from mkb_core.service.reminders import ReminderService
from mkb_core.service.search import SearchService
from mkb_core.service.selection_search import SelectionSearchService
from mkb_core.service.shell_actions import ShellActionService
from mkb_core.service.shell_integration import ShellIntegrationService
from mkb_core.service.sources import SourceService
from mkb_core.service.storage import StorageService
from mkb_core.service.text_extract import TextExtractService
from mkb_core.service.vault import VaultService
from mkb_core.service.watcher import DirectoryWatcher
from mkb_core.service.web_clips import WebClipsService
from mkb_core.service.worklogs import WorkLogService
from mkb_core.storage.credentials import (
    CredentialVault,
    MemoryCredentialVault,
    WindowsCredentialVault,
)

_LOGGER = logging.getLogger(__name__)

# 环境变量：C# 原生壳（MKB.exe）拉起服务时注入。置位后托盘/宠物/热键的
# Win32 窗口循环不再启动（由壳负责），open_window 走壳的回环 IPC。
_NATIVE_SHELL_ENV = "MKB_NATIVE_SHELL"


def _native_shell_mode() -> bool:
    return os.environ.get(_NATIVE_SHELL_ENV, "").strip() == "1"


def _frontend_dir() -> Path | None:
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidate = Path(base) / "frontend"
        return candidate if (candidate / "index.html").is_file() else None
    dev = Path(__file__).resolve().parents[3] / "apps" / "desktop" / "dist"
    return dev if (dev / "index.html").is_file() else None


def _resolve_model_bundle_root(data_root_bundle: Path | None = None) -> Path | None:
    override = os.environ.get("MKB_MODEL_BUNDLE")
    if override:
        candidate = Path(override)
        return candidate if candidate.is_dir() else None
    if data_root_bundle is not None:
        candidate = data_root_bundle / "packages"
        if candidate.is_dir():
            return candidate
    bundled = Path(sys.executable).resolve().parent / "model-bundle" / "packages"
    return bundled if bundled.is_dir() else None


def _available_port(host: str) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind((host, 0))
        return int(server.getsockname()[1])


class ImportWorkerLoop:
    def __init__(self, worker: ImportWorker, *, poll_seconds: float = 0.25) -> None:
        self._worker = worker
        self._poll_seconds = poll_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="mkb-import-worker",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
        self._thread = None

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                completed = self._worker.run_next()
            except Exception:
                _LOGGER.exception("Import worker iteration failed")
                completed = None
            if completed is None:
                self._stop_event.wait(self._poll_seconds)


class DirectoryWatchLoop:
    def __init__(self, watcher: DirectoryWatcher, *, poll_seconds: float = 30.0) -> None:
        self._watcher = watcher
        self._poll_seconds = poll_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self) -> int:
        queued = 0
        for root in self._watcher.list_roots():
            try:
                result = self._watcher.reconcile(root.id)
                queued += int(result.import_job_id is not None)
            except (FileNotFoundError, OSError, ValueError):
                _LOGGER.exception("Directory watch scan failed for root %s", root.id)
        return queued

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="mkb-directory-watch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.run_once()
            except Exception:
                _LOGGER.exception("Directory watch loop failed")
            self._stop_event.wait(self._poll_seconds)


def _default_file_index_roots() -> list[Path]:
    """默认索引目录：所有本机固定/可移动磁盘根目录。

    与旧行为不同，系统盘 C: 也会加入；扫描时只跳过 Windows / Program Files /
    ProgramData / AppData 等系统目录，用户放在 C 盘其他位置的资料同样能搜到。
    网络盘和光驱不加入，避免不可达路径拖慢索引。
    """
    roots: list[Path] = []
    if sys.platform == "win32":
        import ctypes

        drive_fixed = 3
        drive_removable = 2
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for index, letter in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
            if not bitmask & (1 << index):
                continue
            drive_root = Path(f"{letter}:\\")
            try:
                drive_type = ctypes.windll.kernel32.GetDriveTypeW(str(drive_root))
            except OSError:
                continue
            if drive_type in (drive_fixed, drive_removable) and drive_root.is_dir():
                roots.append(drive_root)
    if not roots:
        profile = Path(os.environ.get("USERPROFILE", str(Path.home())))
        if profile.is_dir():
            roots.append(profile)
    return roots


class FileIndexRefreshLoop:
    """周期性刷新本机文件名索引；失败只记日志，不影响其他后台循环。"""

    def __init__(
        self,
        service: FileIndexService,
        *,
        first_delay_seconds: float = 300.0,
        poll_seconds: float = 3600.0,
    ) -> None:
        self._service = service
        self._first_delay_seconds = first_delay_seconds
        self._poll_seconds = poll_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="mkb-file-index-loop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def _run(self) -> None:
        if self._stop_event.wait(self._first_delay_seconds):
            return
        while not self._stop_event.is_set():
            try:
                self._service.refresh()
            except Exception:
                _LOGGER.exception("File index refresh loop failed")
            self._stop_event.wait(self._poll_seconds)


def startup_payload(
    *,
    port: int,
    schema_version: int,
    model_status: str,
) -> dict[str, object]:
    return {
        "port": port,
        "pid": os.getpid(),
        "schema_version": schema_version,
        "model_status": model_status,
    }


class ServiceHost:
    def __init__(
        self,
        *,
        data_root: Path,
        host: str = "127.0.0.1",
        port: int = 0,
    ) -> None:
        try:
            address = ipaddress.ip_address(host)
        except ValueError as error:
            raise ValueError("service host must be a numeric loopback address") from error
        if not address.is_loopback:
            raise ValueError("service host must be loopback-only")
        if not 0 <= port <= 65_535:
            raise ValueError("port must be between 0 and 65535")
        self.data_root = data_root.resolve()
        self.host = host
        self.port = port

    def run(self) -> None:
        # 单实例保护：端口绑定仲裁（绑定是内核原子操作，无竞态窗口）。
        # 自动端口模式下也先尝试绑 7490——被占说明已有实例，直接退出。
        # （此前 fallback 随机端口会让两实例并存：双托盘、双弹卡、图标僵死。）

        # 启动看门狗：90 秒还没就绪就把所有线程的栈写进 startup.log，
        # 直接暴露「卡在哪一行」；服务起来后取消。
        from mkb_core.runtime import thread_dump

        dump_log = Path(
            os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))
        ) / "com.mkb.desktop" / "logs" / "startup.log"
        thread_dump.install_faulthandler(dump_log)
        thread_dump.arm(log_path=dump_log)
        boot_trace.trace("loading config", self.data_root)
        config = ServiceConfig.load(self.data_root)
        token = config.ensure_install_token()
        boot_trace.trace("config ready", self.data_root)
        database = ApplicationDatabase.open(config.paths.database, config.paths.backups)
        boot_trace.trace("database opened", self.data_root)
        models = RuntimeModelController(config.paths.models, config.paths.logs)
        boot_trace.trace("model controller ready", self.data_root)
        model_catalog = ModelCatalog.load_builtin()
        allowed_hosts = {
            host.casefold()
            for component in model_catalog.components
            for artifact in component.files
            for host in (
                *(urlparse(mirror).hostname for mirror in artifact.mirrors),
                *artifact.redirect_hosts,
            )
            if host is not None
        }
        download_http = httpx.Client(
            follow_redirects=False,
            timeout=httpx.Timeout(30, read=60),
        )
        try:

            catalog = Catalog(database)
            # 开箱即用：没有任何文件库时自动建默认库（用户删光后重启也会恢复一个），
            # 否则内容搜索的范围为空、搜索按钮永久禁用（新装机器实测踩坑）。
            if not catalog.list_knowledge_bases():
                try:
                    catalog.create_knowledge_base("我的文档", "spruce")
                    _LOGGER.info("已自动创建默认文件库「我的文档」")
                except Exception:
                    _LOGGER.warning("默认文件库创建失败", exc_info=True)
            conversations = ConversationService(database)
            search = SearchService(config.paths.indexes, models.embedding)
            jobs = JobService(database)
            recovered_jobs = jobs.recover_interrupted()
            if recovered_jobs:
                _LOGGER.info("Recovered %d interrupted import job(s)", recovered_jobs)

            def activate_packages(packages: dict[str, Path]) -> None:
                models.activate(packages)
                try:
                    rebuild_existing_indexes(config.paths.indexes, models.embedding)
                except (OSError, ValueError):
                    _LOGGER.exception("Existing vector indexes could not be rebuilt")

            installation = InstallationService(
                database,
                config.paths.models,
                model_catalog,
                ResumableDownloader(download_http, allowed_hosts=allowed_hosts),
                disk_free=lambda: shutil.disk_usage(config.paths.models).free,
                on_activate=activate_packages,
                on_remove=models.deactivate,
            )
            bundle_root = _resolve_model_bundle_root(self.data_root / "model-bundle")
            # 未安装时导入内置包；已 READY 但内置目录版本更新（应用升级换模型）时
            # 也要重新导入，交给 install_from_bundle 内部判断版本一致性。
            needs_bundle_import = bundle_root is not None and (
                installation.status().status != "READY"
                or not installation.active_matches_catalog()
            )
            if needs_bundle_import:
                bundled_packages_root = bundle_root

                def import_bundled_ai() -> None:
                    try:
                        installation.install_from_bundle(bundled_packages_root)
                    except Exception:
                        _LOGGER.exception("Bundled local AI could not be imported")

                threading.Thread(
                    target=import_bundled_ai,
                    name="mkb-bundle-import",
                    daemon=True,
                ).start()
            bundled_ready = False
            # 这里只处理"从未安装"的同步导入（保持原有启动即就绪语义）；
            # 版本升级重导入由上面的后台线程执行，导入完成后热激活新版本，
            # 期间升级包目录里的旧版本模型仍可通过 activate_from_disk 服务。
            bundle_root = _resolve_model_bundle_root(self.data_root / "model-bundle")
            if bundle_root is not None and installation.status().status != "READY":
                try:
                    state = installation.install_from_bundle(bundle_root)
                    bundled_ready = state.status == "READY"
                except Exception:
                    _LOGGER.exception("Bundled local AI could not be imported")
            if not bundled_ready:
                try:
                    models.activate_from_disk()
                except (OSError, ValueError, RuntimeError):
                    _LOGGER.exception("Installed local AI could not be activated")
            vault: CredentialVault
            try:
                vault = WindowsCredentialVault("MKB")
            except Exception:
                _LOGGER.warning("Windows credential vault unavailable; using memory vault")
                vault = MemoryCredentialVault()
            cloud_model = CloudModelService(
                config.paths.database.parent / "config" / "cloud-model.json",
                vault,
            )
            storage = StorageService(
                config.paths.database.parent / "config" / "storage.json",
                catalog,
                config.paths.database.parent / "uploads",
            )
            sources = SourceService(catalog, config.paths.indexes, storage.uploads_root)
            watcher = DirectoryWatcher(database, jobs, catalog, sources)
            file_index = FileIndexService(database)
            file_index_watcher = FileIndexWatcher(file_index)
            # Listary 式开箱即用：首次启动（尚无任何索引目录且从未扫描过）或
            # 从旧版本升级（auto_roots_version=0）时，自动加入所有本机磁盘。
            # 迁移只做一次；用户之后删除目录不会被反复加回来。
            file_index_status = file_index.status()
            auto_roots_version = file_index.auto_roots_version()
            if file_index_status.last_scan_at is None or auto_roots_version < 1:
                for folder in _default_file_index_roots():
                    try:
                        file_index.add_root(folder)
                    except (NotADirectoryError, OSError):
                        continue
                file_index.mark_auto_roots_done(1)
                file_index.refresh_async()
            worklogs = WorkLogService(
                database,
                config.paths.database.parent / "worklog-files",
                models.generation,
            )
            reminders = ReminderService(
                worklogs,
                config.paths.database.parent / "config" / "reminders.json",
            )
            # 同步纯 CPU 服务（毫秒~秒级），无后台线程，不进启停序列。
            document_compare = DocumentCompareService(database)
            answer_engine = RoutingGenerationClient(models.generation, cloud_model)
            # Excel 查数与 ask 共用云优先回落通道；纯同步服务，无后台线程。
            excel_query = ExcelQueryService(database, answer_engine)
            # 重复文档扫描：自管 daemon 线程（用户触发），启动时把上次遗留的
            # SCANNING/PAUSED 运行置为 CANCELLED（保留部分结果）。
            duplicate_scan = DuplicateScanService(database)
            recovered_scans = duplicate_scan.recover_interrupted()
            if recovered_scans:
                _LOGGER.info("Recovered %d interrupted duplicate scan run(s)", recovered_scans)
            # 后台任务通知：从 jobs / 扫描表 / 模型安装表实时派生，不额外落库。
            document_scan = DocumentScanService()
            notifications = NotificationService(database, document_scan=document_scan)
            # 网页一键收藏：同步服务，导入复用 jobs 管线（ImportWorkerLoop 消化），
            # 删除走 SourceService 完整清理链路；无后台线程，不进启停序列。
            web_clips = WebClipsService(
                database,
                catalog,
                sources,
                jobs,
                storage.uploads_root,
            )
            # 保险箱：加密文件柜（独立于 uploads，不随存储位置迁移）。主密钥仅
            # 解锁后驻留内存，空闲 15 分钟自动上锁；同步服务，无后台线程。
            # 注意变量名避开上方邮件凭据库的 `vault: CredentialVault`。
            vault_service = VaultService(
                database, config.paths.database.parent / "vault"
            )
            # 划词搜索：内存记录（无迁移）+ hotkey.json 配置 + 常驻热键线程
            # （RegisterHotKey 消息泵，进启停序列；Win32 面仅 Windows 可用）。
            selection_search = SelectionSearchService()
            # 宠物/托盘点击 → 已开主窗口切页的导航信号（纯内存，同划词搜索）。
            window_navigation = NavigationSignalService()
            hotkey_settings = HotkeySettingsService(
                config.paths.database.parent / "config" / "hotkey.json"
            )
            # 全局热键由原生壳（C# HotkeyLoop.cs）注册，服务端只回填注册状态。
            hotkey_loop = NativeHotkeyState(
                settings=hotkey_settings,
                selection=selection_search,
            )
            # 右键集成（功能 2）：动作落库 + HKCU 注册表菜单。纯同步服务，
            # 无后台线程，不进启停序列；注册表写入只发生在设置页开关 / CLI。
            shell_actions = ShellActionService(database, catalog, jobs)
            shell_integration = ShellIntegrationService()
            # 文字提取：OCR/文本抽取服务（定时任务由独立线程执行，接口立即返回）。
            text_extract = TextExtractService(
                database, config.paths.root, models.generation,
            )
            file_tools = FileToolsService(database, config.paths.root)
            # 「退出 MKB」：原生壳/托盘的菜单只负责发信号，由主线程优雅关闭 uvicorn。
            quit_callbacks: list[Callable[[], None]] = []

            def request_quit() -> None:
                for callback in list(quit_callbacks):
                    try:
                        callback()
                    except Exception:
                        _LOGGER.warning("退出 MKB 回调失败", exc_info=True)

            def _force_exit_timer() -> None:
                """5 秒后硬退出兜底：优雅关闭正常完成时进程已结束，此线程
                随进程消亡；卡住时它保证「退出 MKB」一定真的退出。"""
                def _hard_exit() -> None:
                    time.sleep(5)
                    _LOGGER.warning("优雅关闭超时 5 秒，强制退出进程")
                    os._exit(0)

                threading.Thread(target=_hard_exit, daemon=True).start()

            # 宠物窗口/托盘在原生壳里；开源 lite 版不包含宠物模块。
            services = ApiServices(
                catalog=catalog,
                jobs=jobs,
                search=search,
                ask=AskService(
                    conversations,
                    search,
                    # 纯 CPU 生成约 8 字/秒，60 秒内答不完，本机回落会整体失败；放宽到 180 秒。
                    AnswerService(answer_engine, timeout_seconds=180.0),
                    engine_provider=lambda: answer_engine.last_engine,
                    cloud_error_provider=lambda: answer_engine.last_cloud_error,
                ),
                conversations=conversations,
                sources=sources,
                favorites=FavoriteService(database),
                watcher=watcher,
                file_index=file_index,
                file_tools=file_tools,
                navigation=window_navigation,
                worklogs=worklogs,
                reminders=reminders,
                document_compare=document_compare,
                excel_query=excel_query,
                duplicate_scan=duplicate_scan,
                document_scan=document_scan,
                notifications=notifications,
                web_clips=web_clips,
                vault=vault_service,
                selection_search=SelectionSearchApiServices(
                    selection=selection_search,
                    settings=hotkey_settings,
                    hotkey_loop=hotkey_loop,
                ),
                shell_actions=shell_actions,
                shell_integration=shell_integration,
                text_extract=text_extract,
                cloud_model=cloud_model,
                storage=storage,
                models=ModelApiServices(
                    hardware=HardwareDetector(),
                    models_root=config.paths.models,
                    catalog=model_catalog,
                    installation=installation,
                ),
            )
            # 端口仲裁（单实例最终裁决，无竞态）：自动模式下先试绑 7490——
            # 绑定失败（被占）说明已有实例，直接退出；绑定成功就用 7490。
            selected_port = self.port
            if not selected_port:
                import socket as _socket

                probe = _socket.socket(_socket.AF_INET, _socket.SOCK_STREAM)
                try:
                    probe.bind((self.host, 7490))
                    selected_port = 7490
                except OSError:
                    _LOGGER.warning(
                        "7490 已被占用：已有 MKB 服务在运行，本实例退出（防双开）"
                    )
                    probe.close()
                    return
                finally:
                    probe.close()
            application = create_app(
                services,
                install_token=token,
                model_status=lambda: models.status,
                frontend_dir=_frontend_dir(),
                uploads_dir=storage.uploads_root,
            )
            print(
                json.dumps(
                    startup_payload(
                        port=selected_port,
                        schema_version=database.schema_version,
                        model_status=models.status,
                    )
                ),
                flush=True,
            )
            server = uvicorn.Server(
                uvicorn.Config(
                    application,
                    host=self.host,
                    port=selected_port,
                    log_level="warning",
                    access_log=False,
                )
            )
            # 托盘/宠物菜单的「退出 MKB」→ uvicorn 优雅收尾（会走下面的 finally）。
            quit_callbacks.append(lambda: setattr(server, "should_exit", True))
            quit_callbacks.append(_force_exit_timer)
            import_worker_loop = ImportWorkerLoop(
                ImportWorker(
                    jobs, catalog, config.paths.indexes, models.embedding, storage.uploads_root
                )
            )
            directory_watch_loop = DirectoryWatchLoop(watcher)
            file_index_loop = FileIndexRefreshLoop(file_index)
            import_worker_loop.start()
            directory_watch_loop.start()
            file_index_loop.start()
            file_index_watcher.start()
            text_extract.start()
            boot_trace.trace("starting loops", self.data_root)
            boot_trace.trace("loops started, running server", self.data_root)
            thread_dump.release()
            try:
                server.run()
            finally:
                file_index_loop.stop()
                file_index_watcher.stop()
                directory_watch_loop.stop()
                import_worker_loop.stop()
                text_extract.stop()
        finally:
            models.deactivate()
            download_http.close()
            database.close()
