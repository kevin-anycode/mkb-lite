from __future__ import annotations

import contextlib
import hmac
import logging
import mimetypes
import os
import subprocess
import sys
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated, Literal, Protocol
from urllib.parse import quote

from fastapi import Depends, FastAPI, Header, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.responses import Response

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.domain.search import SearchFilters
from mkb_core.models.catalog import ExperienceProfile, ModelCatalog
from mkb_core.models.hardware import HardwareReport
from mkb_core.models.installation import InstallationState
from mkb_core.runtime.hotkey_state import NativeHotkeyState
from mkb_core.service.ask import AskService
from mkb_core.service.batch_rename import RenameRule
from mkb_core.service.catalog import Catalog
from mkb_core.service.cloud_model import CloudModelService, provider_presets
from mkb_core.service.conversations import ConversationService
from mkb_core.service.document_compare import DocumentCompareService
from mkb_core.service.document_scan import DocumentScanService
from mkb_core.service.duplicate_scan import DuplicateScanService
from mkb_core.service.excel_query import ExcelQueryService
from mkb_core.service.favorites import FavoriteService
from mkb_core.service.file_index import FileIndexService
from mkb_core.service.file_tools import FileToolsService
from mkb_core.service.hotkey_settings import HotkeySettingsService
from mkb_core.service.jobs import ImportRequest, Job, JobService
from mkb_core.service.navigation import NavigationSignalService
from mkb_core.service.notifications import NotificationService
from mkb_core.service.reminders import ReminderService
from mkb_core.service.scan import ScanResult, default_scan_roots, list_drives, scan_documents
from mkb_core.service.search import SearchService
from mkb_core.service.selection_search import SelectionSearchService
from mkb_core.service.shell_actions import ShellAction, ShellActionService
from mkb_core.service.shell_integration import ShellIntegrationService
from mkb_core.service.sources import SourceService
from mkb_core.service.storage import StorageService
from mkb_core.service.text_extract import TextExtractService
from mkb_core.service.vault import VaultService
from mkb_core.service.watcher import DirectoryWatcher
from mkb_core.service.web_clips import WebClipsService
from mkb_core.service.worklogs import WorkLogService

_API_SCHEMA_VERSION = 1
_MAX_REQUEST_BODY_BYTES = 2 * 1024 * 1024
_MAX_UPLOAD_BODY_BYTES = 512 * 1024 * 1024
_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelApiServices:
    hardware: HardwareReporter
    models_root: Path
    catalog: ModelCatalog
    installation: InstallationManager


class HardwareReporter(Protocol):
    def detect(self, models_root: Path) -> HardwareReport: ...


class InstallationManager(Protocol):
    def status(self) -> InstallationState: ...

    def start(self, profile: ExperienceProfile) -> InstallationState: ...

    def pause(self) -> InstallationState: ...

    def resume(self) -> InstallationState: ...

    def retry(self) -> InstallationState: ...

    def remove(self) -> InstallationState: ...


@dataclass(frozen=True)
class SelectionSearchApiServices:
    """划词搜索：内存取词记录 + hotkey.json 配置 + 热键循环（可缺省便于测试）。"""

    selection: SelectionSearchService
    settings: HotkeySettingsService
    hotkey_loop: NativeHotkeyState | None = None


@dataclass(frozen=True)
class ApiServices:
    catalog: Catalog
    jobs: JobService
    search: SearchService
    ask: AskService
    conversations: ConversationService
    sources: SourceService
    favorites: FavoriteService | None = None
    watcher: DirectoryWatcher | None = None
    models: ModelApiServices | None = None
    cloud_model: CloudModelService | None = None
    storage: StorageService | None = None
    file_index: FileIndexService | None = None
    file_tools: FileToolsService | None = None
    worklogs: WorkLogService | None = None
    reminders: ReminderService | None = None
    document_compare: DocumentCompareService | None = None
    excel_query: ExcelQueryService | None = None
    duplicate_scan: DuplicateScanService | None = None
    document_scan: DocumentScanService | None = None
    notifications: NotificationService | None = None
    web_clips: WebClipsService | None = None
    selection_search: SelectionSearchApiServices | None = None
    shell_actions: ShellActionService | None = None
    shell_integration: ShellIntegrationService | None = None
    text_extract: TextExtractService | None = None
    vault: VaultService | None = None
    navigation: NavigationSignalService | None = None


class KnowledgeBaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    color: str = Field(min_length=1, max_length=32)

    @field_validator("name", "color")
    @classmethod
    def reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be blank")
        return value


class RenameKnowledgeBaseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def reject_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("value must not be blank")
        return value


class ImportBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    knowledge_base_id: str = Field(min_length=1)
    paths: tuple[Path, ...] = Field(min_length=1)
    recursive: bool = True
    managed_copy: bool = False


class SearchBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=2_000)
    knowledge_base_ids: tuple[str, ...] = Field(min_length=1)
    media_types: tuple[str, ...] = ()
    modified_after_ns: int | None = Field(
        default=None,
        ge=0,
        le=9_223_372_036_854_775_807,
    )
    document_ids: tuple[str, ...] = ()
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=100)


class AskBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=8_000)
    knowledge_base_ids: tuple[str, ...] = Field(min_length=1)
    conversation_id: str | None = None


class FavoriteBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["answer", "source"]
    target_id: str = Field(min_length=1)
    document_id: str | None = None


class ModelInstallationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    profile: ExperienceProfile


class ScanDocumentsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roots: tuple[str, ...] = ()
    max_results: int = Field(default=2_000, ge=1, le=5_000)


class RevealPathBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=1_024)


class ReminderBody(BaseModel):
    """自定义提醒：今天 HH:mm，一次。"""

    model_config = ConfigDict(extra="forbid")
    time: str = Field(min_length=4, max_length=5)
    text: str = Field(min_length=1, max_length=80)


class WorklogEntryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entry_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    title: str = Field(min_length=1, max_length=500)
    hours: float = Field(default=0, ge=0, le=24)
    start_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    end_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    status: Literal["planned", "in_progress", "done", "cancelled"] = "planned"


class WorklogEntryUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str | None = Field(default=None, min_length=1, max_length=500)
    hours: float | None = Field(default=None, ge=0, le=24)
    start_time: str | None = None
    end_time: str | None = None
    entry_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    status: Literal["planned", "in_progress", "done", "cancelled"] | None = None


class TextExtractBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paths: tuple[str, ...] = Field(min_length=1, max_length=64)


class FileIndexRootBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=1_024)


class FileOpenBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=1_024)


class ToolPathsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paths: tuple[str, ...] = Field(min_length=1, max_length=50)
    output_name: str | None = Field(default=None, max_length=120)


class ToolPathBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=1_024)
    output_name: str | None = Field(default=None, max_length=120)


class CorrectionRuleBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    wrong: str = Field(min_length=1, max_length=80)
    right: str = Field(default="", max_length=80)


class ScanCorrectBody(ToolPathBody):
    extra_rules: tuple[CorrectionRuleBody, ...] = Field(default=(), max_length=50)


class BatchRenameBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paths: tuple[str, ...] = Field(min_length=1, max_length=200)
    rule: RenameRule


class ComparePathsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    left_path: str = Field(min_length=1, max_length=1_024)
    right_path: str = Field(min_length=1, max_length=1_024)


class ExcelQueryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=1_024)
    question: str = Field(min_length=1, max_length=2_000)


class DuplicateScanStartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    roots: tuple[Annotated[str, Field(min_length=1, max_length=1_024)], ...] = ()


class WebClipCreateBody(BaseModel):
    """bookmarklet / 粘贴 URL 收藏请求体。

    html 是浏览器已渲染的正文 DOM（bookmarklet 预剪裁 + 1.5MB 截断后送来，
    全局请求体上限 2MB）；只有 url 时由服务端抓取。
    """

    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2_048)
    title: str | None = Field(default=None, max_length=500)
    html: str | None = Field(default=None, max_length=1_600_000)
    selected_text: str | None = Field(default=None, max_length=400_000)

    @field_validator("url")
    @classmethod
    def require_http_url(cls, value: str) -> str:
        candidate = value.strip()
        if candidate.lower().split(":", 1)[0] not in {"http", "https"}:
            raise ValueError("url must be http(s)")
        return candidate


class HotkeySettingsBody(BaseModel):
    """划词热键配置：非法键位组合由服务层抛 HOTKEY_INVALID → 400。"""

    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    launch_window: bool = True
    accelerator: str = Field(min_length=1, max_length=64)
    quick_enabled: bool = True
    quick_accelerator: str = Field(default="Alt+Q", min_length=1, max_length=64)


class ShellActionBody(BaseModel):
    """右键动作：mkb-shell.ps1 每个选中项 POST 一次（paths 长度 1~200）。"""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["import", "search"]
    paths: tuple[Annotated[str, Field(min_length=1, max_length=1_024)], ...] = Field(
        min_length=1, max_length=200
    )


class CloudModelBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(min_length=1, max_length=32)
    base_url: str = Field(min_length=1, max_length=512)
    model: str = Field(min_length=1, max_length=128)
    path: str | None = None
    enabled: bool = False
    api_key: str | None = Field(default=None, max_length=512)


class StorageChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1, max_length=500)


class CloudModelListBody(BaseModel):
    """拉取模型列表时的可选覆盖项：允许用表单里尚未保存的地址和 Key。"""

    model_config = ConfigDict(extra="forbid")
    base_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = Field(default=None, max_length=512)


class VaultPasswordBody(BaseModel):
    """保险箱设置/解锁：强度校验在服务层（VAULT_PASSWORD_TOO_WEAK → 400）。"""

    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=128)


class VaultPasswordChangeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=1, max_length=128)


class VaultFolderBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parent_id: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)


class VaultRenameBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=255)


class VaultMoveBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parent_id: str | None = Field(default=None, min_length=1, max_length=64)


class OpenWindowBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    view: Literal[
        "chat", "lan", "search", "quick", "settings", "mail", "worklog"
    ] = "chat"


def _error(status_code: int, code: str, message: str, retryable: bool = False) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "error": {
                "code": code,
                "message": message,
                "retryable": retryable,
            }
        },
    )


def _mark_scan_result(result: ScanResult, known_paths: set[str]) -> ScanResult:
    return result.model_copy(
        update={
            "items": tuple(
                item.model_copy(
                    update={
                        "already_imported": (
                            os.path.normcase(os.path.normpath(item.path)) in known_paths
                        )
                    }
                )
                for item in result.items
            )
        }
    )


def _versioned(data: object, *, status_code: int = 200) -> JSONResponse:
    serializable: object
    if isinstance(data, BaseModel):
        serializable = data.model_dump(mode="json")
    elif isinstance(data, list):
        serializable = [
            item.model_dump(mode="json") if isinstance(item, BaseModel) else item
            for item in data
        ]
    else:
        serializable = data
    return JSONResponse(
        status_code=status_code,
        content={"schema_version": _API_SCHEMA_VERSION, "data": serializable},
    )


def _explorer_command_line(target: Path) -> str:
    """explorer 的命令行：文件夹直接打开；文件用 /select, 在父目录中定位。

    必须整条命令以字符串传给 Popen（CreateProcess 原样接收）：/select, 与
    路径必须连写为一个参数，路径加双引号兼容空格目录。若用 list 形式，
    list2cmdline 会给含空格的参数再包一层引号，explorer 解析不了会回退
    打开「桌面」（实测）。
    """
    if target.is_dir():
        return f'explorer "{target}"'
    return f'explorer /select,"{target}"'


def _visible_explorer_windows() -> set[int]:
    """当前可见的资源管理器窗口句柄集合（非 Windows 返回空集）。"""
    if sys.platform != "win32":
        return set()
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int

    found: set[int] = set()
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def on_window(hwnd: int, _lparam: int) -> bool:
        if user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(32)
            user32.GetClassNameW(hwnd, buf, 32)
            if buf.value == "CabinetWClass":
                found.add(hwnd)
        return True

    user32.EnumWindows(proto(on_window), 0)
    return found


def _bring_new_explorer_window_to_front(known: set[int]) -> None:
    """把 2 秒内新弹出的资源管理器窗口恢复并置前（尽力而为，失败静默）。

    mkb-service 是后台进程，受 Windows 前台锁限制，它拉起的 explorer 窗口
    默认不抢焦点、只在任务栏里最小化闪烁（用户实测「打开文件夹只缩到任务
    栏」）。这里轮询新窗口后 SW_RESTORE + SwitchToThisWindow——后者是任务
    栏激活走的同一条路径，后台进程调用也能生效。
    """
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    ]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD

    def _run() -> None:
        deadline = time.monotonic() + 2.0
        new_hwnd = 0
        while time.monotonic() < deadline and new_hwnd == 0:
            time.sleep(0.1)
            fresh = _visible_explorer_windows() - known
            if fresh:
                new_hwnd = next(iter(fresh))
        if new_hwnd == 0:
            return
        user32.ShowWindow(new_hwnd, 9)  # SW_RESTORE：先恢复最小化的窗口
        # 置前可能被前台锁拒绝：SwitchToThisWindow（任务栏同款）+ SetForeground
        # 轮询重试；每次循环模拟一次 Alt 按下/松开——有键击事件系统会放开前台
        # 锁（经典绕过，后台进程也能置前）。仍不行最后用 AttachThreadInput 借
        # 当前前台线程的激活权。
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        for _ in range(12):
            with contextlib.suppress(Exception):
                user32.SwitchToThisWindow(new_hwnd, False)
            user32.keybd_event(0x12, 0, 0, 0)  # Alt down
            user32.SetForegroundWindow(new_hwnd)
            user32.keybd_event(0x12, 0, 2, 0)  # Alt up
            if user32.GetForegroundWindow() == new_hwnd:
                return
            time.sleep(0.15)
        fg = user32.GetForegroundWindow()
        if fg:
            cur = kernel32.GetCurrentThreadId()
            fg_thread = user32.GetWindowThreadProcessId(fg, None)
            if fg_thread and user32.AttachThreadInput(cur, fg_thread, True):
                user32.SetForegroundWindow(new_hwnd)
                user32.AttachThreadInput(cur, fg_thread, False)

    threading.Thread(target=_run, name="reveal-window-front", daemon=True).start()


def _safe_job(job: Job) -> dict[str, object]:
    return {
        "id": job.id,
        "knowledge_base_id": job.knowledge_base_id,
        "status": job.status,
        "total_items": job.total_items,
        "succeeded_items": job.succeeded_items,
        "failed_items": job.failed_items,
    }


def _shell_action_payload(action: ShellAction) -> dict[str, object]:
    return {
        "id": action.id,
        "kind": action.kind,
        "status": action.status,
        "job_id": action.job_id,
        "query": action.query,
        "paths": list(action.paths),
    }


def _safe_job_page(services: ApiServices, page: int, page_size: int) -> dict[str, object]:
    result = services.jobs.list_jobs(page=page, page_size=page_size)
    return {
        "items": [_safe_job(job) for job in result.items],
        "total": result.total,
        "page": result.page,
        "page_size": result.page_size,
    }


def create_app(
    services: ApiServices,
    *,
    install_token: str,
    model_status: str | Callable[[], str] = "unknown",
    development: bool = False,
    frontend_dir: Path | None = None,
    folder_picker: Callable[[], str | None] | None = None,
    uploads_dir: Path | Callable[[], Path] | None = None,
) -> FastAPI:
    model_status_provider = model_status if callable(model_status) else lambda: model_status
    app = FastAPI(
        title="MKB Local API",
        version="1",
        docs_url="/docs" if development else None,
        redoc_url=None,
        openapi_url="/openapi.json" if development else None,
    )
    app.state.services = services
    app.add_middleware(
        CORSMiddleware,
        # 网页收藏 bookmarklet 从任意公网页面调用本机服务：loopback 监听 +
        # Bearer install-token 兜底（无 token 的页面不可调用任何接口）。
        allow_origins=["*"],
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
        # Chromium/Edge 对"公网页面 → 127.0.0.1"会追加 Private Network Access
        # 预检（Access-Control-Request-Private-Network）；不开这开关浏览器会
        # 直接拦截收藏请求（Starlette 会回 400 Disallowed CORS private-network）。
        allow_private_network=True,
    )

    @app.middleware("http")
    async def limit_request_body(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        content_length = request.headers.get("content-length")
        body_cap = (
            _MAX_UPLOAD_BODY_BYTES
            # 保险箱走同样的 multipart 通道，享受与 /v1/uploads 相同的 512MB 上限。
            if request.url.path.startswith(("/v1/uploads", "/v1/vault/files"))
            else _MAX_REQUEST_BODY_BYTES
        )
        if content_length is not None:
            try:
                too_large = int(content_length) > body_cap
            except ValueError:
                return _error(400, "INVALID_REQUEST", "请求内容无效。")
            if too_large:
                return _error(413, "REQUEST_TOO_LARGE", "上传内容超过大小限制。")
        return await call_next(request)

    def require_install_token(
        authorization: Annotated[str | None, Header()] = None,
    ) -> None:
        expected = f"Bearer {install_token}"
        if authorization is None or not hmac.compare_digest(authorization, expected):
            raise _UnauthorizedError

    def require_install_token_or_query(
        request: Request,
        authorization: Annotated[str | None, Header()] = None,
        token: Annotated[str | None, Query(include_in_schema=False)] = None,
    ) -> None:
        # 文件流接口要放进 <iframe>/<embed>，这类请求带不了 Authorization 头，
        # 因此额外接受 ?token= 查询参数；服务只监听本机回环地址。
        expected = f"Bearer {install_token}"
        if authorization is not None and hmac.compare_digest(authorization, expected):
            return
        if token is not None and hmac.compare_digest(f"Bearer {token}", expected):
            return
        raise _UnauthorizedError

    authorized = Depends(require_install_token)
    authorized_file = Depends(require_install_token_or_query)

    @app.exception_handler(_UnauthorizedError)
    async def unauthorized_handler(request: Request, error: _UnauthorizedError) -> JSONResponse:
        del request, error
        return _error(401, "UNAUTHORIZED", "需要本机应用授权。")

    @app.exception_handler(RequestValidationError)
    async def validation_handler(
        request: Request,
        error: RequestValidationError,
    ) -> JSONResponse:
        del request, error
        return _error(422, "INVALID_REQUEST", "请求内容无效。")

    @app.exception_handler(MkbError)
    async def domain_error_handler(request: Request, error: MkbError) -> JSONResponse:
        del request
        if error.code is ErrorCode.KNOWLEDGE_BASE_NAME_CONFLICT:
            return _error(409, error.code.value, "文件库名称已存在。")
        if error.code is ErrorCode.DUPLICATE_SCAN_ALREADY_RUNNING:
            return _error(409, error.code.value, "已有一个重复文档扫描在进行。")
        if error.code is ErrorCode.DOCUMENT_SCAN_ALREADY_RUNNING:
            return _error(409, error.code.value, "已有一个本机文档扫描在进行。")
        if error.code is ErrorCode.WEB_CLIP_FETCH_FAILED:
            return _error(502, error.code.value, str(error) or "网页抓取失败。")
        if error.code in {ErrorCode.WEB_CLIP_NO_CONTENT, ErrorCode.WEB_CLIP_INVALID_URL}:
            return _error(422, error.code.value, str(error) or "请求内容无效。")
        if error.code in {
            ErrorCode.KNOWLEDGE_BASE_NOT_FOUND,
            ErrorCode.DOCUMENT_NOT_FOUND,
            ErrorCode.DUPLICATE_SCAN_NOT_FOUND,
            ErrorCode.WEB_CLIP_NOT_FOUND,
            ErrorCode.SHELL_ACTION_NOT_FOUND,
            ErrorCode.VAULT_ENTRY_NOT_FOUND,
            ErrorCode.MEETING_NOT_FOUND,
        }:
            return _error(404, error.code.value, "未找到请求的内容。")
        if error.code is ErrorCode.VAULT_NAME_CONFLICT:
            return _error(409, error.code.value, str(error) or "名称已存在。")
        if error.code is ErrorCode.VAULT_LOCKED:
            return _error(423, error.code.value, str(error) or "保险箱已锁定。")
        if error.code in {ErrorCode.LICENSE_REQUIRED, ErrorCode.QUOTA_EXCEEDED}:
            # 402 让前端明确区分「需要付费解锁」和普通参数错误。
            return _error(402, error.code.value, str(error))
        if error.code in {
            ErrorCode.LICENSE_INVALID,
            ErrorCode.LICENSE_EXPIRED,
            ErrorCode.LICENSE_MACHINE_MISMATCH,
        }:
            return _error(400, error.code.value, str(error))
        # MkbError 的 message 就是面向用户的具体原因（如邮箱登录失败），透传给前端。
        return _error(400, error.code.value, str(error) or "无法完成请求。")

    @app.exception_handler(Exception)
    async def unexpected_error_handler(request: Request, error: Exception) -> JSONResponse:
        del request
        _LOGGER.exception("Unhandled local API error", exc_info=error)
        return _error(
            500,
            "INTERNAL_ERROR",
            "本机服务暂时无法完成请求。",
            retryable=True,
        )

    @app.get("/health")
    def health() -> dict[str, object]:
        return {
            "schema_version": _API_SCHEMA_VERSION,
            "status": "ok",
            "model_status": model_status_provider(),
            # 原生壳（MKB.exe）接管托盘/宠物/热键：它启动服务时会带 MKB_NATIVE_SHELL=1，
            # 壳据此判断要不要重启一个「别人的」服务，避免出现双宠物/双托盘图标。
            "native_shell": os.environ.get("MKB_NATIVE_SHELL", "").strip() == "1",
        }

    def model_services() -> ModelApiServices:
        if services.models is None:
            raise RuntimeError("model management is unavailable")
        return services.models

    @app.get("/v1/hardware", dependencies=[authorized])
    def hardware() -> JSONResponse:
        managed = model_services()
        report = managed.hardware.detect(managed.models_root)
        recommendation = managed.catalog.recommend(report)
        return _versioned(
            {
                "report": report.model_dump(mode="json"),
                "recommendation": recommendation.model_dump(mode="json"),
            }
        )


    @app.post("/v1/window/open", dependencies=[authorized])
    def open_app_window(body: OpenWindowBody) -> JSONResponse:
        """用和托盘/宠物相同的方式打开一个独立应用窗口（浏览器 app 模式）。"""
        # 主窗口已存在时 mkb-open-window.ps1 只会聚焦旧窗口、丢弃 view；
        # 这里先记一条导航信号，让已开的主窗口在轮询里切到目标页。
        # chat/quick 是独立窗口专用 view，主窗口没有对应页面，跳过。
        if services.navigation is not None and body.view not in {"chat", "quick"}:
            services.navigation.emit(body.view)
        try:
            from mkb_core.runtime.window_open import open_window

            open_window(body.view)
        except Exception as error:  # pragma: no cover - 依赖本机桌面环境
            return _error(500, "WINDOW_OPEN_FAILED", f"打开窗口失败：{error}")
        return _versioned({"view": body.view, "opened": True})

    @app.get("/v1/window/navigation", dependencies=[authorized])
    def poll_window_navigation() -> JSONResponse:
        """主窗口轮询导航信号：宠物/托盘点击后把已开的主窗切到对应页。"""
        if services.navigation is None:
            return _versioned({"seq_id": 0, "view": None, "at": None})
        return _versioned(services.navigation.poll())


    # 前端拖拽上传的 fetch 把 token 放在查询参数里（与文件流接口同一惯例），
    # 这里必须用 authorized_file：只认 Authorization 头会让拖拽发送永远 401
    # （2026-11-13 用户实测：拖入文件必失败，横幅卡在「正在接收拖入的…」）。


    @app.get("/v1/model-catalog", dependencies=[authorized])
    def model_catalog() -> JSONResponse:
        managed = model_services()
        report = managed.hardware.detect(managed.models_root)
        recommendation = managed.catalog.recommend(report)
        components = {item.id: item for item in managed.catalog.components}
        profiles = []
        for profile in managed.catalog.profiles:
            download_bytes = sum(
                file.size_bytes
                for component_id in profile.component_ids
                for file in components[component_id].files
            )
            profiles.append(
                {
                    "profile": profile.profile.value,
                    "label": profile.label,
                    "download_bytes": download_bytes,
                    "install_bytes": profile.install_bytes,
                    "available": profile.available,
                    "recommended": profile.profile is recommendation.profile,
                }
            )
        return _versioned(
            {
                "profiles": profiles,
                "recommendation_reason": recommendation.reason,
                "install_allowed": recommendation.install_allowed,
                "free_disk_bytes": report.free_disk_bytes,
            }
        )

    @app.get("/v1/model-installation", dependencies=[authorized])
    def model_installation() -> JSONResponse:
        return _versioned(model_services().installation.status())

    @app.post("/v1/model-installation/start", dependencies=[authorized])
    def start_model_installation(body: ModelInstallationBody) -> JSONResponse:
        return _versioned(model_services().installation.start(body.profile), status_code=202)

    @app.post("/v1/model-installation/pause", dependencies=[authorized])
    def pause_model_installation() -> JSONResponse:
        return _versioned(model_services().installation.pause())

    @app.post("/v1/model-installation/resume", dependencies=[authorized])
    def resume_model_installation() -> JSONResponse:
        return _versioned(model_services().installation.resume())

    @app.post("/v1/model-installation/retry", dependencies=[authorized])
    def retry_model_installation() -> JSONResponse:
        return _versioned(model_services().installation.retry(), status_code=202)

    @app.get("/v1/knowledge-bases", dependencies=[authorized])
    def list_knowledge_bases() -> JSONResponse:
        return _versioned(services.catalog.list_knowledge_bases())

    @app.post("/v1/knowledge-bases", dependencies=[authorized])
    def create_knowledge_base(body: KnowledgeBaseRequest) -> JSONResponse:
        knowledge_base = services.catalog.create_knowledge_base(body.name, body.color)
        return _versioned(knowledge_base, status_code=201)

    @app.patch("/v1/knowledge-bases/{knowledge_base_id}", dependencies=[authorized])
    def rename_knowledge_base(
        knowledge_base_id: str,
        body: RenameKnowledgeBaseRequest,
    ) -> JSONResponse:
        return _versioned(
            services.catalog.rename_knowledge_base(knowledge_base_id, body.name)
        )

    @app.delete("/v1/knowledge-bases/{knowledge_base_id}", dependencies=[authorized])
    def delete_knowledge_base(knowledge_base_id: str) -> Response:
        services.catalog.delete_knowledge_base(knowledge_base_id)
        return Response(status_code=204)

    @app.get(
        "/v1/knowledge-bases/{knowledge_base_id}/documents",
        dependencies=[authorized],
    )
    def list_documents(
        knowledge_base_id: str,
        page: int = 1,
        page_size: int = 20,
    ) -> JSONResponse:
        return _versioned(
            services.catalog.list_documents(
                knowledge_base_id,
                page=page,
                page_size=page_size,
            )
        )

    @app.post("/v1/imports", dependencies=[authorized])
    def create_import(body: ImportBody) -> JSONResponse:
        if services.storage is not None and services.storage.is_migrating:
            return _error(409, "STORAGE_MIGRATING", "正在迁移文档存储位置，请稍后再开始导入。")
        if (
            services.watcher is not None
            and body.recursive
            and len(body.paths) == 1
            and body.paths[0].is_dir()
        ):
            root = services.watcher.register(body.knowledge_base_id, body.paths[0])
            synced = services.watcher.reconcile(root.id)
            if synced.import_job_id is not None:
                return _versioned(
                    _safe_job(services.jobs.get(synced.import_job_id)), status_code=202
                )
        job = services.jobs.enqueue_import(
            ImportRequest(
                knowledge_base_id=body.knowledge_base_id,
                paths=body.paths,
                recursive=body.recursive,
                managed_copy=body.managed_copy,
            )
        )
        return _versioned(_safe_job(job), status_code=202)

    @app.get("/v1/import-roots", dependencies=[authorized])
    def list_import_roots(knowledge_base_id: str | None = None) -> JSONResponse:
        if services.watcher is None:
            return _versioned([])
        return _versioned(list(services.watcher.list_roots(knowledge_base_id)))

    @app.delete("/v1/import-roots/{root_id}", dependencies=[authorized])
    def remove_import_root(root_id: str) -> Response:
        if services.watcher is None:
            return _error(404, "IMPORT_ROOT_NOT_FOUND", "监测目录不存在。")
        try:
            services.watcher.remove(root_id)
        except KeyError:
            return _error(404, "IMPORT_ROOT_NOT_FOUND", "监测目录不存在。")
        return Response(status_code=204)

    def file_index_services() -> FileIndexService:
        if services.file_index is None:
            raise RuntimeError("file index is unavailable")
        return services.file_index

    @app.get("/v1/file-index", dependencies=[authorized])
    def file_index_status() -> JSONResponse:
        if services.file_index is None:
            return _error(503, "FILE_INDEX_UNAVAILABLE", "本机文件索引不可用。")
        return _versioned(services.file_index.status())

    @app.post("/v1/file-index/roots", dependencies=[authorized])
    def add_file_index_root(body: FileIndexRootBody) -> JSONResponse:
        if services.file_index is None:
            return _error(503, "FILE_INDEX_UNAVAILABLE", "本机文件索引不可用。")
        try:
            root = services.file_index.add_root(Path(body.path))
        except NotADirectoryError:
            return _error(404, "PATH_NOT_FOUND", "文件夹不存在，可能已被移动或删除。")
        services.file_index.refresh_async()
        return _versioned(root, status_code=201)

    @app.delete("/v1/file-index/roots/{root_id}", dependencies=[authorized])
    def remove_file_index_root(root_id: str) -> Response:
        if services.file_index is None:
            return _error(503, "FILE_INDEX_UNAVAILABLE", "本机文件索引不可用。")
        try:
            services.file_index.remove_root(root_id)
        except KeyError:
            return _error(404, "FILE_INDEX_ROOT_NOT_FOUND", "索引目录不存在。")
        return Response(status_code=204)

    @app.post("/v1/file-index/rescan", dependencies=[authorized])
    def rescan_file_index() -> JSONResponse:
        if services.file_index is None:
            return _error(503, "FILE_INDEX_UNAVAILABLE", "本机文件索引不可用。")
        return _versioned(services.file_index.refresh_async(), status_code=202)

    @app.get("/v1/file-search", dependencies=[authorized])
    def search_local_files(
        q: str = "",
        limit: Annotated[int, Query(ge=1, le=50)] = 20,
    ) -> JSONResponse:
        if services.file_index is None:
            return _error(503, "FILE_INDEX_UNAVAILABLE", "本机文件索引不可用。")
        imported = frozenset(services.catalog.all_document_paths())
        hits = services.file_index.search(q, limit=limit, imported_paths=imported)
        return _versioned({"query": q, "items": [hit.model_dump(mode="json") for hit in hits]})

    @app.get("/v1/file-index/recent", dependencies=[authorized])
    def recent_local_files(limit: int = 12) -> JSONResponse:
        if services.file_index is None:
            return _error(503, "FILE_INDEX_UNAVAILABLE", "本机文件索引不可用。")
        imported = frozenset(services.catalog.all_document_paths())
        hits = services.file_index.recent(limit=max(1, min(limit, 50)))
        return _versioned(
            {
                "items": [
                    hit.model_copy(
                        update={
                            "already_imported": (
                                os.path.normcase(os.path.normpath(hit.path)) in imported
                            )
                        }
                    ).model_dump(mode="json")
                    for hit in hits
                ]
            }
        )

    @app.post("/v1/file-index/open", dependencies=[authorized])
    def open_local_file(body: FileOpenBody) -> Response:
        if services.file_index is None:
            return _error(503, "FILE_INDEX_UNAVAILABLE", "本机文件索引不可用。")
        try:
            services.file_index.open_file(body.path)
        except FileNotFoundError:
            return _error(404, "PATH_NOT_FOUND", "文件不存在，可能已被移动或删除。")
        return Response(status_code=204)


    @app.get("/v1/jobs/{job_id}", dependencies=[authorized])
    def get_job(job_id: str) -> JSONResponse:
        try:
            return _versioned(_safe_job(services.jobs.get(job_id)))
        except KeyError:
            return _error(404, "JOB_NOT_FOUND", "未找到导入任务。")

    @app.get("/v1/jobs", dependencies=[authorized])
    def list_jobs(page: int = 1, page_size: int = 20) -> JSONResponse:
        return _versioned(_safe_job_page(services, page, page_size))

    @app.post("/v1/jobs/{job_id}/cancel", dependencies=[authorized])
    def cancel_job(job_id: str) -> JSONResponse:
        try:
            return _versioned(_safe_job(services.jobs.cancel(job_id)))
        except KeyError:
            return _error(404, "JOB_NOT_FOUND", "未找到导入任务。")

    @app.post("/v1/search", dependencies=[authorized])
    def search(body: SearchBody) -> JSONResponse:
        result = services.search.search(
            body.query,
            body.knowledge_base_ids,
            SearchFilters(
                media_types=body.media_types,
                modified_after_ns=body.modified_after_ns,
                document_ids=body.document_ids,
            ),
            page=body.page,
            page_size=body.page_size,
        )
        return _versioned(result)

    @app.post("/v1/ask", dependencies=[authorized])
    def ask(body: AskBody) -> JSONResponse:
        return _versioned(
            services.ask.ask(
                body.question,
                body.knowledge_base_ids,
                body.conversation_id,
            )
        )

    @app.get("/v1/conversations/{conversation_id}", dependencies=[authorized])
    def get_conversation(conversation_id: str) -> JSONResponse:
        try:
            return _versioned(services.conversations.list_messages(conversation_id))
        except ValueError:
            return _error(404, "CONVERSATION_NOT_FOUND", "未找到对话。")

    @app.delete("/v1/conversations/{conversation_id}", dependencies=[authorized])
    def delete_conversation(conversation_id: str) -> Response:
        try:
            services.conversations.delete_conversation(conversation_id)
        except ValueError:
            return _error(404, "CONVERSATION_NOT_FOUND", "未找到对话。")
        return Response(status_code=204)

    @app.get("/v1/conversations", dependencies=[authorized])
    def list_conversations(page: int = 1, page_size: int = 20) -> JSONResponse:
        return _versioned(
            services.conversations.list_conversations(page=page, page_size=page_size)
        )

    @app.get("/v1/favorites", dependencies=[authorized])
    def list_favorites(q: str = "", page: int = 1, page_size: int = 20) -> JSONResponse:
        if services.favorites is None:
            return _error(503, "FAVORITES_UNAVAILABLE", "收藏服务不可用。")
        return _versioned(services.favorites.list(q, page=page, page_size=page_size))

    @app.get("/v1/favorites/lookup", dependencies=[authorized])
    def lookup_favorite(kind: Literal["answer", "source"], target_id: str) -> JSONResponse:
        if services.favorites is None:
            return _error(503, "FAVORITES_UNAVAILABLE", "收藏服务不可用。")
        return _versioned(services.favorites.find(kind, target_id))

    @app.post("/v1/favorites", dependencies=[authorized])
    def create_favorite(body: FavoriteBody) -> JSONResponse:
        if services.favorites is None:
            return _error(503, "FAVORITES_UNAVAILABLE", "收藏服务不可用。")
        if body.kind == "answer":
            try:
                message = services.conversations.get_message(body.target_id)
                if message.role != "assistant":
                    return _error(422, "INVALID_FAVORITE", "只能收藏回答。")
                title = services.conversations.get(message.conversation_id).title
            except ValueError:
                return _error(404, "MESSAGE_NOT_FOUND", "回答不存在。")
            snapshot = {
                "conversation_id": message.conversation_id,
                "citations": [item.model_dump(mode="json") for item in message.citations],
            }
            favorite = services.favorites.add(
                "answer", message.id, title, message.content, snapshot
            )
        else:
            if body.document_id is None:
                return _error(422, "INVALID_FAVORITE", "请选择原文所在文档。")
            excerpt = services.sources.get_excerpt(body.document_id, body.target_id)
            favorite = services.favorites.add(
                "source", excerpt.chunk_id, excerpt.filename, excerpt.text,
                {"document_id": excerpt.document_id,
                 "locators": [item.model_dump(mode="json") for item in excerpt.locators]},
            )
        return _versioned(favorite, status_code=201)

    @app.delete("/v1/favorites/{favorite_id}", dependencies=[authorized])
    def delete_favorite(favorite_id: str) -> Response:
        if services.favorites is None:
            return _error(503, "FAVORITES_UNAVAILABLE", "收藏服务不可用。")
        try:
            services.favorites.remove(favorite_id)
        except KeyError:
            return _error(404, "FAVORITE_NOT_FOUND", "收藏不存在。")
        return Response(status_code=204)

    # 网页一键收藏：bookmarklet 从任意公网页面直接 POST（见 CORS 与
    # Private-Network 预检头），应用内"收藏 → 网页"tab 提供粘贴 URL 辅助入口。
    # 新建 201 duplicate:false；重复收藏 200 duplicate:true；正文空 422；
    # 服务端抓取失败 502。删除复用 SourceService.delete_document 完整清理链路。
    @app.post("/v1/web-clips", dependencies=[authorized])
    def create_web_clip(body: WebClipCreateBody) -> JSONResponse:
        if services.web_clips is None:
            return _error(503, "WEB_CLIPS_UNAVAILABLE", "网页收藏服务不可用。")
        result = services.web_clips.create(
            url=body.url,
            title=body.title,
            html=body.html,
            selected_text=body.selected_text,
        )
        return _versioned(result, status_code=200 if result.duplicate else 201)

    @app.get("/v1/web-clips", dependencies=[authorized])
    def list_web_clips(q: str = "", page: int = 1, page_size: int = 20) -> JSONResponse:
        if services.web_clips is None:
            return _error(503, "WEB_CLIPS_UNAVAILABLE", "网页收藏服务不可用。")
        return _versioned(services.web_clips.list(q, page=page, page_size=page_size))

    # 注意：lookup 必须注册在 /{clip_id} 通配路由之前。
    @app.get("/v1/web-clips/lookup", dependencies=[authorized])
    def lookup_web_clip(
        path: Annotated[str, Query(min_length=1, max_length=1_024)],
    ) -> JSONResponse:
        if services.web_clips is None:
            return _error(503, "WEB_CLIPS_UNAVAILABLE", "网页收藏服务不可用。")
        return _versioned(services.web_clips.lookup_by_document_path(path))

    @app.delete("/v1/web-clips/{clip_id}", dependencies=[authorized])
    def delete_web_clip(clip_id: str) -> Response:
        if services.web_clips is None:
            return _error(503, "WEB_CLIPS_UNAVAILABLE", "网页收藏服务不可用。")
        services.web_clips.remove(clip_id)
        return Response(status_code=204)

    @app.get("/v1/sources/{document_id}/path", dependencies=[authorized])
    def reveal_source_path(document_id: str) -> JSONResponse:
        return _versioned({"path": str(services.sources.reveal_path(document_id))})

    # 注意：必须注册在 /{chunk_id} 通配路由之前，否则 "file"/"open" 会被当成 chunk_id。
    @app.get("/v1/sources/{document_id}/file", dependencies=[authorized_file])
    def download_source_file(document_id: str) -> FileResponse:
        path, media_type = services.sources.document_file(document_id)
        # content-disposition 必须是 inline，否则 iframe 预览会变成下载。
        safe_name = path.name.encode("ascii", "ignore").decode() or "file"
        return FileResponse(
            path,
            media_type=media_type,
            headers={"Content-Disposition": f'inline; filename="{safe_name}"'},
        )

    @app.post("/v1/sources/{document_id}/open", dependencies=[authorized])
    def open_source_file(document_id: str) -> Response:
        services.sources.open_document(document_id)
        return Response(status_code=204)

    @app.get("/v1/sources/{document_id}/{chunk_id}", dependencies=[authorized])
    def get_source(document_id: str, chunk_id: str) -> JSONResponse:
        return _versioned(services.sources.get_excerpt(document_id, chunk_id))

    @app.get("/v1/documents/{document_id}", dependencies=[authorized])
    def get_document_content(document_id: str) -> JSONResponse:
        return _versioned(services.sources.get_document_content(document_id))

    @app.delete("/v1/documents/{document_id}", dependencies=[authorized])
    def delete_document(document_id: str) -> Response:
        services.sources.delete_document(document_id)
        return Response(status_code=204)

    @app.get("/v1/system/scan-roots", dependencies=[authorized])
    def list_scan_roots() -> JSONResponse:
        return _versioned(
            {
                "items": [root.model_dump(mode="json") for root in default_scan_roots()],
                "drives": [drive.model_dump(mode="json") for drive in list_drives()],
            }
        )

    @app.post("/v1/system/scan-documents", dependencies=[authorized])
    def scan_system_documents(body: ScanDocumentsBody) -> JSONResponse:
        result = scan_documents(body.roots, max_results=body.max_results)
        return _versioned(_mark_scan_result(result, services.catalog.all_document_paths()))

    # 后台扫描：start 立即返回 202，前端轮询状态；扫描完成可关掉弹窗，不影响结果。
    @app.get("/v1/system/document-scan", dependencies=[authorized])
    def get_document_scan() -> JSONResponse:
        if services.document_scan is None:
            return _error(503, "DOCUMENT_SCAN_UNAVAILABLE", "后台扫描服务不可用。")
        status = services.document_scan.status()
        if status.result is not None:
            status = status.model_copy(
                update={
                    "result": _mark_scan_result(
                        status.result, services.catalog.all_document_paths()
                    )
                }
            )
        return _versioned(status)

    @app.post("/v1/system/document-scan/start", dependencies=[authorized])
    def start_document_scan(body: ScanDocumentsBody) -> JSONResponse:
        if services.document_scan is None:
            return _error(503, "DOCUMENT_SCAN_UNAVAILABLE", "后台扫描服务不可用。")
        status = services.document_scan.start(body.roots, max_results=body.max_results)
        return _versioned(status, status_code=202)

    @app.post("/v1/system/document-scan/cancel", dependencies=[authorized])
    def cancel_document_scan() -> JSONResponse:
        if services.document_scan is None:
            return _error(503, "DOCUMENT_SCAN_UNAVAILABLE", "后台扫描服务不可用。")
        return _versioned(services.document_scan.cancel())

    # 后台任务通知：导入 / 扫描 / 模型安装的终态汇总，桌面端轮询后统一提醒。
    @app.get("/v1/system/notifications", dependencies=[authorized])
    def list_task_notifications(
        limit: int = Query(default=20, ge=1, le=50),
    ) -> JSONResponse:
        if services.notifications is None:
            return _error(503, "NOTIFICATIONS_UNAVAILABLE", "通知服务不可用。")
        return _versioned(services.notifications.list_notifications(limit=limit))

    @app.post("/v1/system/reveal-path", dependencies=[authorized])
    def reveal_path_in_explorer(body: RevealPathBody) -> Response:
        target = Path(body.path)
        if not target.exists():
            return _error(404, "PATH_NOT_FOUND", "文件或文件夹不存在，可能已被移动。")
        known = _visible_explorer_windows()
        subprocess.Popen(_explorer_command_line(target))
        _bring_new_explorer_window_to_front(known)
        return Response(status_code=204)

    def cloud_services() -> CloudModelService:
        if services.cloud_model is None:
            raise RuntimeError("cloud model service is unavailable")
        return services.cloud_model

    @app.get("/v1/cloud-model/presets", dependencies=[authorized])
    def list_cloud_model_presets() -> JSONResponse:
        return _versioned({"items": provider_presets()})

    @app.get("/v1/cloud-model", dependencies=[authorized])
    def get_cloud_model() -> JSONResponse:
        return _versioned(cloud_services().status())

    @app.put("/v1/cloud-model", dependencies=[authorized])
    def update_cloud_model(body: CloudModelBody) -> JSONResponse:
        try:
            config = cloud_services().update(
                provider=body.provider,
                base_url=body.base_url,
                model=body.model,
                path=body.path,
                enabled=body.enabled,
                api_key=body.api_key or None,
            )
        except ValueError:
            return _error(422, "API_KEY_REQUIRED", "启用云端模型前，请先填写 API Key。")
        return _versioned(cloud_services().status() if config else {})

    @app.delete("/v1/cloud-model", dependencies=[authorized])
    def clear_cloud_model() -> Response:
        cloud_services().clear()
        return Response(status_code=204)

    @app.post("/v1/cloud-model/test", dependencies=[authorized])
    def test_cloud_model() -> JSONResponse:
        client = cloud_services().build_client(timeout_seconds=30.0)
        if client is None:
            return _error(422, "CLOUD_MODEL_NOT_READY", "请先填写服务商、地址、模型名和 API Key。")
        started = time.monotonic()
        try:
            sample = client.complete(
                "你是一个连通性测试助手。",
                "请只回复两个字：正常",
                30.0,
            )
        except MkbError as error:
            return _error(502, "CLOUD_MODEL_FAILED", error.args[0])
        finally:
            client.close()
        latency_ms = int((time.monotonic() - started) * 1000)
        return _versioned({"ok": True, "latency_ms": latency_ms, "sample": sample.strip()[:50]})

    @app.post("/v1/cloud-model/models", dependencies=[authorized])
    def list_cloud_models(body: CloudModelListBody) -> JSONResponse:
        try:
            models = cloud_services().available_models(
                base_url=body.base_url,
                api_key=body.api_key or None,
            )
        except ValueError:
            return _error(
                422, "CLOUD_MODEL_NOT_READY", "请先填写接口地址和 API Key，再获取模型列表。"
            )
        except MkbError as error:
            return _error(502, "CLOUD_MODEL_FAILED", error.args[0])
        return _versioned({"items": models})


    @app.get("/v1/reminders", dependencies=[authorized])
    def list_reminders() -> JSONResponse:
        if services.reminders is None:
            return _error(503, "REMINDERS_UNAVAILABLE", "提醒服务不可用。")
        items = [item.model_dump(mode="json") for item in services.reminders.items()]
        # 工作日志角标口径（用户定规「除了完成和取消的，其他都要统计」）：
        # 只看今天——非 done/cancelled 的任务都算；历史日期的遗留未完成
        # 不进角标（全量口径实测把旧账数进来，用户预期 2 显示成 7）。
        # 定时提醒按 items 里 kind=custom 的条数计，前端两者相加。
        pending_worklogs = (
            services.worklogs.pending_count(date.today().isoformat())
            if services.worklogs is not None
            else 0
        )
        return _versioned(
            {
                "items": items,
                "count": len(items),
                "pending_worklogs": pending_worklogs,
            }
        )

    @app.get("/v1/reminders/history", dependencies=[authorized])
    def list_reminder_history(query: str | None = None, limit: int = 100) -> JSONResponse:
        if services.reminders is None:
            return _error(503, "REMINDERS_UNAVAILABLE", "提醒服务不可用。")
        items = [
            item.model_dump(mode="json")
            for item in services.reminders.history(query=query, limit=limit)
        ]
        return _versioned({"items": items, "count": len(items)})

    @app.post("/v1/reminders", dependencies=[authorized])
    def create_reminder(body: ReminderBody) -> JSONResponse:
        if services.reminders is None:
            return _error(503, "REMINDERS_UNAVAILABLE", "提醒服务不可用。")
        try:
            item = services.reminders.add_custom(body.time, body.text)
        except ValueError as error:
            return _error(400, "REMINDER_INVALID", str(error))
        return _versioned(item.model_dump(mode="json"))

    @app.delete("/v1/reminders/{reminder_id}", dependencies=[authorized])
    def delete_reminder(reminder_id: str) -> JSONResponse:
        if services.reminders is None:
            return _error(503, "REMINDERS_UNAVAILABLE", "提醒服务不可用。")
        if not services.reminders.delete_custom(reminder_id):
            return _error(404, "REMINDER_NOT_FOUND", "提醒不存在。")
        return _versioned({"deleted": True})

    @app.get("/v1/worklogs", dependencies=[authorized])
    def list_worklogs(date: str) -> JSONResponse:
        if services.worklogs is None:
            return _error(503, "WORKLOGS_UNAVAILABLE", "工作日志不可用。")
        return _versioned({"date": date, "items": services.worklogs.list_by_date(date)})

    @app.post("/v1/worklogs", dependencies=[authorized])
    def create_worklog(body: WorklogEntryBody) -> JSONResponse:
        if services.worklogs is None:
            return _error(503, "WORKLOGS_UNAVAILABLE", "工作日志不可用。")
        entry = services.worklogs.create(
            entry_date=body.entry_date,
            title=body.title,
            hours=body.hours,
            start_time=body.start_time,
            end_time=body.end_time,
            status=body.status,
        )
        return _versioned(entry, status_code=201)

    @app.post("/v1/worklogs/{entry_id}", dependencies=[authorized])
    def update_worklog(entry_id: str, body: WorklogEntryUpdateBody) -> JSONResponse:
        if services.worklogs is None:
            return _error(503, "WORKLOGS_UNAVAILABLE", "工作日志不可用。")
        return _versioned(
            services.worklogs.update(
                entry_id,
                title=body.title,
                hours=body.hours,
                start_time=body.start_time,
                end_time=body.end_time,
                entry_date=body.entry_date,
                status=body.status,
            )
        )

    @app.delete("/v1/worklogs/{entry_id}", dependencies=[authorized])
    def delete_worklog(entry_id: str) -> Response:
        if services.worklogs is None:
            return _error(503, "WORKLOGS_UNAVAILABLE", "工作日志不可用。")
        services.worklogs.delete(entry_id)
        return Response(status_code=204)

    @app.post("/v1/worklogs/{entry_id}/attachments", dependencies=[authorized])
    async def upload_worklog_attachments(
        entry_id: str, files: list[UploadFile]
    ) -> JSONResponse:
        if services.worklogs is None:
            return _error(503, "WORKLOGS_UNAVAILABLE", "工作日志不可用。")
        saved = []
        for upload in files:
            record = services.worklogs.add_attachment(
                entry_id, upload.filename or "附件", await upload.read()
            )
            saved.append(record)
        return _versioned({"attachments": saved})

    @app.post("/v1/worklogs/{entry_id}/attachments/{index}/open", dependencies=[authorized])
    def open_worklog_attachment(entry_id: str, index: int) -> Response:
        if services.worklogs is None:
            return _error(503, "WORKLOGS_UNAVAILABLE", "工作日志不可用。")
        try:
            services.worklogs.open_attachment(entry_id, index)
        except MkbError as error:
            return _error(400, error.code.value, str(error))
        return Response(status_code=204)

    @app.get("/v1/worklogs/month", dependencies=[authorized])
    def list_worklogs_month(month: str) -> JSONResponse:
        if services.worklogs is None:
            return _error(503, "WORKLOGS_UNAVAILABLE", "工作日志不可用。")
        return _versioned({"month": month, "items": services.worklogs.list_by_month(month)})

    @app.get("/v1/worklogs/weekly-report", dependencies=[authorized])
    def get_worklog_weekly_report(until: str | None = None) -> JSONResponse:
        if services.worklogs is None:
            return _error(503, "WORKLOGS_UNAVAILABLE", "工作日志不可用。")
        until_date = date.fromisoformat(until) if until else None
        return _versioned(
            services.worklogs.weekly_report(until=until_date).model_dump(mode="json")
        )

    @app.get("/v1/worklogs/weekly-report/export", dependencies=[authorized_file])
    def export_worklog_weekly_report(
        format: Literal["html", "pdf"] = "html", until: str | None = None
    ) -> Response:
        if services.worklogs is None:
            return _error(503, "WORKLOGS_UNAVAILABLE", "工作日志不可用。")
        until_date = date.fromisoformat(until) if until else None
        report = services.worklogs.weekly_report(until=until_date)
        if format == "pdf":
            content: str | bytes = services.worklogs.export_pdf(report)
            media = "application/pdf"
            ext = "pdf"
        else:
            content = services.worklogs.export_html(report)
            media = "text/html; charset=utf-8"
            ext = "html"
        filename = f"工作周报_{report.week_start}_{report.week_end}.{ext}"
        quoted = quote(filename)
        return Response(
            content=content,
            media_type=media,
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quoted}"},
        )

    @app.post("/v1/compare", dependencies=[authorized])
    def compare_local_documents(body: ComparePathsBody) -> JSONResponse:
        if services.document_compare is None:
            return _error(503, "COMPARE_UNAVAILABLE", "文档对比服务不可用。")
        try:
            result = services.document_compare.compare_paths(body.left_path, body.right_path)
        except FileNotFoundError as error:
            return _error(404, "PATH_NOT_FOUND", str(error))
        return _versioned(result)

    @app.post("/v1/compare/files", dependencies=[authorized])
    async def compare_uploaded_documents(files: list[UploadFile]) -> JSONResponse:
        if services.document_compare is None:
            return _error(503, "COMPARE_UNAVAILABLE", "文档对比服务不可用。")
        if len(files) != 2:
            return _error(400, "COMPARE_INVALID_INPUT", "请恰好选择两份文件进行对比。")
        payloads = [
            (upload.filename or f"文件{index}", await upload.read())
            for index, upload in enumerate(files, start=1)
        ]
        return _versioned(services.document_compare.compare_uploads(payloads))

    # 注意：history 必须注册在 /{compare_id} 通配路由之前。
    @app.get("/v1/compare/history", dependencies=[authorized])
    def list_compare_history(page: int = 1, page_size: int = 20) -> JSONResponse:
        if services.document_compare is None:
            return _error(503, "COMPARE_UNAVAILABLE", "文档对比服务不可用。")
        return _versioned(
            services.document_compare.list_history(page=page, page_size=page_size)
        )

    @app.get("/v1/compare/{compare_id}", dependencies=[authorized])
    def get_compare_result(compare_id: str) -> JSONResponse:
        if services.document_compare is None:
            return _error(503, "COMPARE_UNAVAILABLE", "文档对比服务不可用。")
        payload = services.document_compare.get(compare_id)
        if payload is None:
            return _error(404, "COMPARE_NOT_FOUND", "未找到该次对比记录。")
        return _versioned(payload)

    # Excel 自然语言查数：LLM 只做 NL→DSL 翻译，计算全在本地；四态均 HTTP 200，
    # 文件级错误（不存在/非 xlsx/超限）走 404/400。同步 def 路由，同 /v1/ask 模式。
    @app.post("/v1/excel-query", dependencies=[authorized])
    def excel_query(body: ExcelQueryBody) -> JSONResponse:
        if services.excel_query is None:
            return _error(503, "EXCEL_QUERY_UNAVAILABLE", "表格查数服务不可用。")
        try:
            result = services.excel_query.query(body.path, body.question)
        except FileNotFoundError as error:
            return _error(404, "PATH_NOT_FOUND", str(error))
        return _versioned(result)

    @app.get("/v1/excel-query/history", dependencies=[authorized])
    def list_excel_query_history(page: int = 1, page_size: int = 20) -> JSONResponse:
        if services.excel_query is None:
            return _error(503, "EXCEL_QUERY_UNAVAILABLE", "表格查数服务不可用。")
        return _versioned(services.excel_query.list_history(page=page, page_size=page_size))

    # 重复文档扫描：只读发现，绝不自动删除或移动任何文件；自管后台线程 +
    # 状态表，前端 1s 轮询状态，groups 单独分页查询。
    def duplicate_scan_service() -> DuplicateScanService:
        if services.duplicate_scan is None:
            raise RuntimeError("duplicate scan is unavailable")
        return services.duplicate_scan

    @app.post("/v1/duplicate-scan/start", dependencies=[authorized])
    def start_duplicate_scan(body: DuplicateScanStartBody) -> JSONResponse:
        if services.duplicate_scan is None:
            return _error(503, "DUPLICATE_SCAN_UNAVAILABLE", "重复文档扫描服务不可用。")
        return _versioned(
            duplicate_scan_service().start(body.roots or None), status_code=202
        )

    @app.get("/v1/duplicate-scan", dependencies=[authorized])
    def duplicate_scan_status() -> JSONResponse:
        if services.duplicate_scan is None:
            return _error(503, "DUPLICATE_SCAN_UNAVAILABLE", "重复文档扫描服务不可用。")
        return _versioned(duplicate_scan_service().status())

    @app.post("/v1/duplicate-scan/pause", dependencies=[authorized])
    def pause_duplicate_scan() -> JSONResponse:
        if services.duplicate_scan is None:
            return _error(503, "DUPLICATE_SCAN_UNAVAILABLE", "重复文档扫描服务不可用。")
        return _versioned(duplicate_scan_service().pause())

    @app.post("/v1/duplicate-scan/resume", dependencies=[authorized])
    def resume_duplicate_scan() -> JSONResponse:
        if services.duplicate_scan is None:
            return _error(503, "DUPLICATE_SCAN_UNAVAILABLE", "重复文档扫描服务不可用。")
        return _versioned(duplicate_scan_service().resume())

    @app.post("/v1/duplicate-scan/cancel", dependencies=[authorized])
    def cancel_duplicate_scan() -> JSONResponse:
        if services.duplicate_scan is None:
            return _error(503, "DUPLICATE_SCAN_UNAVAILABLE", "重复文档扫描服务不可用。")
        return _versioned(duplicate_scan_service().cancel())

    @app.get("/v1/duplicate-scan/groups", dependencies=[authorized])
    def list_duplicate_scan_groups(
        kind: Literal["NAME", "EXACT", "TEXT_SAME", "SIMILAR"] | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> JSONResponse:
        if services.duplicate_scan is None:
            return _error(503, "DUPLICATE_SCAN_UNAVAILABLE", "重复文档扫描服务不可用。")
        return _versioned(
            duplicate_scan_service().list_groups(kind=kind, page=page, page_size=page_size)
        )

    # 划词搜索：热键循环把取词结果写进内存服务；poll 调用即窗口心跳（>10s
    # 无心跳视为窗口未开，热键线程据此自动开窗/发 Toast）。改键热更新经命令
    # 队列同步等热键线程结果：非法组合 400 HOTKEY_INVALID，冲突 200+conflict。
    # ------------------------------------------------------------- 每日简报


    @app.post("/v1/extract", dependencies=[authorized])
    def submit_text_extract(body: TextExtractBody) -> JSONResponse:
        if services.text_extract is None:
            return _error(503, "TEXT_EXTRACT_UNAVAILABLE", "文字提取服务不可用。")
        return _versioned(
            {"items": services.text_extract.submit(list(body.paths))}, status_code=202
        )

    @app.get("/v1/extract", dependencies=[authorized])
    def list_text_extracts() -> JSONResponse:
        if services.text_extract is None:
            return _error(503, "TEXT_EXTRACT_UNAVAILABLE", "文字提取服务不可用。")
        return _versioned({"items": services.text_extract.list_jobs()})

    @app.get("/v1/extract/export", dependencies=[authorized_file])
    def export_text_extract(job_ids: str, format: Literal["docx", "pdf"] = "docx") -> Response:
        if services.text_extract is None:
            return _error(503, "TEXT_EXTRACT_UNAVAILABLE", "文字提取服务不可用。")
        ids = [i.strip() for i in job_ids.split(",") if i.strip()]
        if not ids:
            return _error(400, "EXTRACT_INVALID", "请选择至少一个任务。")
        if format == "docx":
            content = services.text_extract.export_docx(ids)
            media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            ext = "docx"
        else:
            content = services.text_extract.export_pdf(ids)
            media = "application/pdf"
            ext = "pdf"
        return Response(
            content=content,
            media_type=media,
            headers={
                "Content-Disposition": f'attachment; filename="extract-{ids[0][:8]}.{ext}"'
            },
        )

    @app.get("/v1/extract/{job_id}", dependencies=[authorized])
    def get_text_extract(job_id: str) -> JSONResponse:
        if services.text_extract is None:
            return _error(503, "TEXT_EXTRACT_UNAVAILABLE", "文字提取服务不可用。")
        return _versioned(services.text_extract.get(job_id))

    @app.post("/v1/extract/{job_id}/cancel", dependencies=[authorized])
    def cancel_text_extract(job_id: str) -> JSONResponse:
        if services.text_extract is None:
            return _error(503, "TEXT_EXTRACT_UNAVAILABLE", "文字提取服务不可用。")
        return _versioned(services.text_extract.cancel(job_id))

    @app.delete("/v1/extract/{job_id}", dependencies=[authorized])
    def delete_text_extract(job_id: str) -> Response:
        if services.text_extract is None:
            return _error(503, "TEXT_EXTRACT_UNAVAILABLE", "文字提取服务不可用。")
        services.text_extract.delete(job_id)
        return Response(status_code=204)

    @app.get("/v1/extract/model-status", dependencies=[authorized])
    def text_extract_model_status() -> JSONResponse:
        if services.text_extract is None:
            return _error(503, "TEXT_EXTRACT_UNAVAILABLE", "文字提取服务不可用。")
        return _versioned({"ready": services.text_extract._asr.is_ready()})

    # ------------------------------------------------------------ 文件工具箱

    def tools() -> FileToolsService:
        if services.file_tools is None:
            raise MkbError(ErrorCode.FILE_TOOL_FAILED, "文件工具箱不可用。")
        return services.file_tools

    @app.get("/v1/tools/recent", dependencies=[authorized])
    def list_tool_results(limit: int = 12) -> JSONResponse:
        return _versioned(
            {"items": [item.model_dump(mode="json") for item in tools().list_recent(limit=limit)]}
        )

    @app.post("/v1/tools/merge-pdf", dependencies=[authorized])
    def merge_pdfs(body: ToolPathsBody) -> JSONResponse:
        return _versioned(tools().merge_pdfs(list(body.paths), body.output_name))

    @app.post("/v1/tools/split-pdf", dependencies=[authorized])
    def split_pdf(body: ToolPathBody) -> JSONResponse:
        return _versioned(tools().split_pdf(body.path, body.output_name))

    @app.post("/v1/tools/compress-pdf", dependencies=[authorized])
    def compress_pdf(body: ToolPathBody) -> JSONResponse:
        return _versioned(tools().compress_pdf(body.path, body.output_name))

    @app.post("/v1/tools/pdf-to-word", dependencies=[authorized])
    def pdf_to_word(body: ToolPathBody) -> JSONResponse:
        return _versioned(tools().pdf_to_word(body.path, body.output_name))

    @app.post("/v1/tools/image-to-text", dependencies=[authorized])
    def image_to_text(body: ToolPathBody) -> JSONResponse:
        return _versioned(tools().image_to_text(body.path, body.output_name))

    @app.post("/v1/tools/pdf-table-to-excel", dependencies=[authorized])
    def pdf_table_to_excel(body: ToolPathBody) -> JSONResponse:
        return _versioned(tools().pdf_table_to_excel(body.path, body.output_name))

    @app.post("/v1/tools/scan-correct", dependencies=[authorized])
    def scan_correct(body: ScanCorrectBody) -> JSONResponse:
        extra_rules = [(item.wrong, item.right) for item in body.extra_rules]
        return _versioned(
            tools().correct_scan(body.path, body.output_name, extra_rules)
        )

    @app.post("/v1/tools/batch-rename/preview", dependencies=[authorized])
    def preview_batch_rename(body: BatchRenameBody) -> JSONResponse:
        return _versioned(tools().preview_batch_rename(list(body.paths), body.rule))

    @app.post("/v1/tools/batch-rename/apply", dependencies=[authorized])
    def apply_batch_rename(body: BatchRenameBody) -> JSONResponse:
        return _versioned(tools().apply_batch_rename(list(body.paths), body.rule))

    @app.post(
        "/v1/tools/batch-rename/undo/{rename_id}", dependencies=[authorized]
    )
    def undo_batch_rename(rename_id: str) -> JSONResponse:
        return _versioned(tools().undo_batch_rename(rename_id))

    @app.get("/v1/tools/batch-rename/operations", dependencies=[authorized])
    def list_batch_rename_operations(limit: int = 10) -> JSONResponse:
        return _versioned(
            {
                "items": [
                    item.model_dump(mode="json")
                    for item in tools().list_batch_rename_operations(limit=limit)
                ]
            }
        )

    # ------------------------------------------------------------ 会议纪要


    @app.get("/v1/selection-search/poll", dependencies=[authorized])
    def poll_selection_search() -> JSONResponse:
        if services.selection_search is None:
            return _error(503, "SELECTION_SEARCH_UNAVAILABLE", "划词搜索服务不可用。")
        return _versioned(services.selection_search.selection.poll())

    def _hotkey_config_payload(bundle: SelectionSearchApiServices) -> dict[str, object]:
        settings = bundle.settings.get()
        state = bundle.selection.hotkey_state()
        return {
            "enabled": settings.enabled,
            "launch_window": settings.launch_window,
            "accelerator": settings.accelerator,
            "registered": state.registered,
            "conflict": state.conflict,
            "error": state.error,
            "quick_enabled": settings.quick_enabled,
            "quick_accelerator": settings.quick_accelerator,
        }

    @app.get("/v1/selection-search/hotkey", dependencies=[authorized])
    def get_selection_hotkey() -> JSONResponse:
        bundle = services.selection_search
        if bundle is None:
            return _error(503, "SELECTION_SEARCH_UNAVAILABLE", "划词搜索服务不可用。")
        return _versioned(_hotkey_config_payload(bundle))

    @app.put("/v1/selection-search/hotkey", dependencies=[authorized])
    def update_selection_hotkey(body: HotkeySettingsBody) -> JSONResponse:
        bundle = services.selection_search
        if bundle is None:
            return _error(503, "SELECTION_SEARCH_UNAVAILABLE", "划词搜索服务不可用。")
        if bundle.hotkey_loop is None:
            return _error(503, "HOTKEY_LOOP_UNAVAILABLE", "热键服务不可用。")
        # 非法组合在写盘前被拒（HOTKEY_INVALID → 400）。
        bundle.settings.update(
            enabled=body.enabled,
            launch_window=body.launch_window,
            accelerator=body.accelerator,
            quick_enabled=body.quick_enabled,
            quick_accelerator=body.quick_accelerator,
        )
        state = bundle.hotkey_loop.apply_settings()
        return _versioned(
            {
                "enabled": body.enabled,
                "launch_window": body.launch_window,
                "accelerator": state.accelerator,
                "registered": state.registered,
                "conflict": state.conflict,
                "error": state.error,
                "quick_enabled": body.quick_enabled,
                "quick_accelerator": body.quick_accelerator,
            }
        )

    # 桌面宠物：设置页与托盘菜单共用同一个开关（写 pet.json，立刻生效）。
    _pet_entitlement_cache: dict[str, float | bool] = {"at": -1e9, "entitled": True}


    @app.get("/v1/reminders/alive", dependencies=[authorized])
    def reminders_alive(ids: str) -> JSONResponse:
        """粘性到点卡的时效自查（壳轮询）：逗号分隔 id，返回仍有效的子集。

        条目被删/停用/跨天时壳据此自动收卡，语义同 PetLoop._validate_sticky_reminder。
        """
        if services.reminders is None:
            return _versioned({"alive": []})
        id_list = [item for item in ids.split(",") if item]
        if not id_list:
            return _versioned({"alive": []})
        try:
            alive = services.reminders.still_valid(id_list)
        except Exception:
            _LOGGER.warning("reminders_alive 校验失败", exc_info=True)
            return _versioned({"alive": sorted(id_list)})
        return _versioned({"alive": sorted(alive)})

    # 右键集成（功能 2）：注册表动词经 mkb-shell.ps1 调用。动作创建即 202
    # （import 直连 jobs 管线、任务中心可见；search 由前端 ?shell=<id> 深链
    # 消费）；查询/消费供前端用；install/uninstall/status 供设置页开关。
    @app.post("/v1/shell/actions", dependencies=[authorized])
    def create_shell_action(body: ShellActionBody) -> JSONResponse:
        if services.shell_actions is None:
            return _error(503, "SHELL_ACTIONS_UNAVAILABLE", "右键动作服务不可用。")
        action = services.shell_actions.create(body.kind, body.paths)
        return _versioned(_shell_action_payload(action), status_code=202)

    @app.get("/v1/shell/actions/{action_id}", dependencies=[authorized])
    def get_shell_action(action_id: str) -> JSONResponse:
        if services.shell_actions is None:
            return _error(503, "SHELL_ACTIONS_UNAVAILABLE", "右键动作服务不可用。")
        return _versioned(_shell_action_payload(services.shell_actions.get(action_id)))

    @app.post("/v1/shell/actions/{action_id}/consume", dependencies=[authorized])
    def consume_shell_action(action_id: str) -> JSONResponse:
        if services.shell_actions is None:
            return _error(503, "SHELL_ACTIONS_UNAVAILABLE", "右键动作服务不可用。")
        return _versioned(
            _shell_action_payload(services.shell_actions.consume(action_id))
        )

    @app.get("/v1/shell-integration", dependencies=[authorized])
    def get_shell_integration() -> JSONResponse:
        if services.shell_integration is None:
            return _error(503, "SHELL_MENU_UNAVAILABLE", "右键菜单服务不可用。")
        return _versioned(services.shell_integration.status().model_dump(mode="json"))

    @app.post("/v1/shell-integration/install", dependencies=[authorized])
    def install_shell_integration() -> JSONResponse:
        if services.shell_integration is None:
            return _error(503, "SHELL_MENU_UNAVAILABLE", "右键菜单服务不可用。")
        return _versioned(
            services.shell_integration.install().model_dump(mode="json")
        )

    @app.post("/v1/shell-integration/uninstall", dependencies=[authorized])
    def uninstall_shell_integration() -> JSONResponse:
        if services.shell_integration is None:
            return _error(503, "SHELL_MENU_UNAVAILABLE", "右键菜单服务不可用。")
        return _versioned(
            services.shell_integration.uninstall().model_dump(mode="json")
        )


    # ------------------------------------------------------------- 保险箱
    # 密码派生与加解密全在服务进程内存中完成；锁定（或空闲自动锁定）后
    # 名称/内容接口一律 423 VAULT_LOCKED。文件流接口带 ?token= 以支持
    # iframe/新标签页预览（同 /v1/sources/{id}/file 的做法）。

    def vault_services() -> VaultService:
        if services.vault is None:
            raise RuntimeError("vault is unavailable")
        return services.vault

    @app.get("/v1/vault/status", dependencies=[authorized])
    def vault_status() -> JSONResponse:
        if services.vault is None:
            return _error(503, "VAULT_UNAVAILABLE", "保险箱服务不可用。")
        return _versioned(services.vault.status())

    @app.post("/v1/vault/setup", dependencies=[authorized])
    def setup_vault(body: VaultPasswordBody) -> JSONResponse:
        if services.vault is None:
            return _error(503, "VAULT_UNAVAILABLE", "保险箱服务不可用。")
        return _versioned(vault_services().setup(body.password), status_code=201)

    @app.post("/v1/vault/unlock", dependencies=[authorized])
    def unlock_vault(body: VaultPasswordBody) -> JSONResponse:
        if services.vault is None:
            return _error(503, "VAULT_UNAVAILABLE", "保险箱服务不可用。")
        return _versioned(vault_services().unlock(body.password))

    @app.post("/v1/vault/lock", dependencies=[authorized])
    def lock_vault() -> JSONResponse:
        if services.vault is None:
            return _error(503, "VAULT_UNAVAILABLE", "保险箱服务不可用。")
        return _versioned(vault_services().lock())

    @app.put("/v1/vault/password", dependencies=[authorized])
    def change_vault_password(body: VaultPasswordChangeBody) -> JSONResponse:
        if services.vault is None:
            return _error(503, "VAULT_UNAVAILABLE", "保险箱服务不可用。")
        vault_services().change_password(body.current_password, body.new_password)
        return _versioned(vault_services().status())

    @app.get("/v1/vault/entries", dependencies=[authorized])
    def list_vault_entries(parent_id: str | None = None) -> JSONResponse:
        if services.vault is None:
            return _error(503, "VAULT_UNAVAILABLE", "保险箱服务不可用。")
        entries = vault_services().list_entries(parent_id)
        return _versioned({"items": [entry.model_dump(mode="json") for entry in entries]})

    @app.get("/v1/vault/folders", dependencies=[authorized])
    def list_vault_folders(exclude_id: str | None = None) -> JSONResponse:
        if services.vault is None:
            return _error(503, "VAULT_UNAVAILABLE", "保险箱服务不可用。")
        folders = vault_services().list_folders(exclude_id)
        return _versioned({"items": [folder.model_dump(mode="json") for folder in folders]})

    @app.post("/v1/vault/folders", dependencies=[authorized])
    def create_vault_folder(body: VaultFolderBody) -> JSONResponse:
        if services.vault is None:
            return _error(503, "VAULT_UNAVAILABLE", "保险箱服务不可用。")
        folder = vault_services().create_folder(body.parent_id, body.name)
        return _versioned(folder, status_code=201)

    @app.post("/v1/vault/files", dependencies=[authorized])
    async def upload_vault_files(
        parent_id: str | None = None, files: list[UploadFile] | None = None
    ) -> JSONResponse:
        if services.vault is None:
            return _error(503, "VAULT_UNAVAILABLE", "保险箱服务不可用。")
        if not files:
            return _error(422, "INVALID_REQUEST", "没有收到要放入保险箱的文件。")
        payloads = [(upload.filename or "未命名", await upload.read()) for upload in files[:200]]
        return _versioned(vault_services().add_files(parent_id, payloads), status_code=201)

    @app.patch("/v1/vault/entries/{entry_id}", dependencies=[authorized])
    def rename_vault_entry(entry_id: str, body: VaultRenameBody) -> JSONResponse:
        if services.vault is None:
            return _error(503, "VAULT_UNAVAILABLE", "保险箱服务不可用。")
        return _versioned(vault_services().rename(entry_id, body.name))

    @app.post("/v1/vault/entries/{entry_id}/move", dependencies=[authorized])
    def move_vault_entry(entry_id: str, body: VaultMoveBody) -> JSONResponse:
        if services.vault is None:
            return _error(503, "VAULT_UNAVAILABLE", "保险箱服务不可用。")
        return _versioned(vault_services().move(entry_id, body.parent_id))

    @app.delete("/v1/vault/entries/{entry_id}", dependencies=[authorized])
    def delete_vault_entry(entry_id: str) -> Response:
        if services.vault is None:
            return _error(503, "VAULT_UNAVAILABLE", "保险箱服务不可用。")
        vault_services().remove(entry_id)
        return Response(status_code=204)

    @app.get("/v1/vault/entries/{entry_id}/content", dependencies=[authorized_file])
    def read_vault_entry(entry_id: str) -> Response:
        entry, content = vault_services().read_file(entry_id)
        media_type = mimetypes.guess_type(entry.name)[0] or "application/octet-stream"
        quoted = quote(entry.name)
        return Response(
            content=content,
            media_type=media_type,
            headers={
                # inline 供浏览器直接预览（PDF/图片/文本）；未知类型由浏览器下载。
                "Content-Disposition": f"inline; filename*=UTF-8''{quoted}",
                "Cache-Control": "no-store",
            },
        )

    def current_uploads_dir() -> Path | None:
        if uploads_dir is None:
            return None
        return uploads_dir() if callable(uploads_dir) else uploads_dir

    @app.get("/v1/storage", dependencies=[authorized])
    def get_storage() -> JSONResponse:
        if services.storage is None:
            return _error(404, "STORAGE_UNAVAILABLE", "存储服务不可用。")
        return _versioned(services.storage.usage())

    @app.put("/v1/storage", dependencies=[authorized])
    def change_storage(body: StorageChangeRequest) -> JSONResponse:
        if services.storage is None:
            return _error(404, "STORAGE_UNAVAILABLE", "存储服务不可用。")
        if services.jobs.active_job_count() > 0:
            return _error(
                409, "IMPORT_IN_PROGRESS", "有导入任务正在进行，等它完成后再更改存储位置。"
            )
        if services.storage.is_migrating:
            return _error(409, "STORAGE_MIGRATING", "正在迁移文档存储位置，请稍候。")
        try:
            result = services.storage.change_uploads_root(Path(body.path))
        except ValueError as error:
            return _error(422, "INVALID_STORAGE_PATH", str(error))
        usage = services.storage.usage()
        return _versioned({
            **usage.model_dump(),
            "moved": result.moved,
            "skipped_missing": result.skipped_missing,
        })

    @app.post("/v1/uploads", dependencies=[authorized])
    async def upload_files(files: list[UploadFile]) -> JSONResponse:
        if services.storage is not None and services.storage.is_migrating:
            return _error(409, "STORAGE_MIGRATING", "正在迁移文档存储位置，请稍后再试。")
        active_uploads = current_uploads_dir()
        if active_uploads is None or not files:
            return _error(422, "INVALID_REQUEST", "没有收到要上传的文件。")
        import re
        import uuid

        active_uploads.mkdir(parents=True, exist_ok=True)
        saved: list[str] = []
        for upload in files[:200]:
            safe_name = re.sub(r'[^\w.\-一-鿿]+', "_", upload.filename or "file")[:120]
            # UUID 作为子目录防碰撞，保持用户可见的文件名干净。
            destination_dir = active_uploads / f"{uuid.uuid4().hex}"
            destination_dir.mkdir(parents=True, exist_ok=True)
            destination = destination_dir / safe_name
            with destination.open("wb") as handle:
                while True:
                    block = await upload.read(1024 * 1024)
                    if not block:
                        break
                    handle.write(block)
            saved.append(str(destination))
        return _versioned({"paths": saved})

    @app.post("/v1/system/pick-folder", dependencies=[authorized])
    def pick_folder_endpoint() -> JSONResponse:
        picker = folder_picker or _default_folder_picker
        try:
            chosen = picker()
        except MkbError:
            raise
        except Exception:
            return _versioned({"path": None})
        return _versioned({"path": chosen})


    if frontend_dir is not None and (frontend_dir / "index.html").is_file():
        @app.get("/", include_in_schema=False)
        def webapp_index() -> FileResponse:
            # 前端资源文件名带 hash，可长缓存；入口页必须每次校验，
            # 否则应用升级后窗口会继续使用旧界面。
            response = FileResponse(frontend_dir / "index.html")
            response.headers["Cache-Control"] = "no-cache"
            return response

        # 浏览器标签页 favicon 直接使用前端自带图标。
        def _favicon_response(*, prefer_svg: bool = False) -> Response:
            fallback = frontend_dir / ("favicon.svg" if prefer_svg else "favicon.ico")
            if fallback.is_file():
                media = "image/svg+xml" if prefer_svg else "image/x-icon"
                return FileResponse(fallback, media_type=media)
            return Response(status_code=404)

        @app.get("/favicon.ico", include_in_schema=False)
        def favicon_ico() -> Response:
            return _favicon_response()

        @app.get("/favicon.svg", include_in_schema=False)
        def favicon_svg() -> Response:
            return _favicon_response(prefer_svg=True)

        # 整个前端目录挂载到根路径：favicon、manifest 等根级静态文件也要能访问。
        # 必须注册在 "/" 入口路由之后，让入口页的 no-cache 头优先生效。
        app.mount("/", StaticFiles(directory=frontend_dir, html=True), name="webapp")

    return app


def _default_folder_picker() -> str | None:
    from mkb_core.service.picker import pick_folder

    return pick_folder()


class _UnauthorizedError(Exception):
    pass
