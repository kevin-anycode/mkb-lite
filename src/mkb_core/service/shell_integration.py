"""资源管理器右键菜单注册（HKCU，免管理员）：功能 2 的系统集成面。

注册表四键（决策点 ⑤：Win11 收录在"显示更多选项"二级菜单，接受）：

- ``HKCU\\Software\\Classes\\*\\shell\\MKB.Import``     所有文件 → 加入文件库
- ``HKCU\\Software\\Classes\\*\\shell\\MKB.Search``     所有文件 → 用 MKB 搜索内容
- ``HKCU\\Software\\Classes\\Directory\\shell\\MKB.Import`` 文件夹 → 加入文件库
- ``HKCU\\Software\\Classes\\Directory\\shell\\MKB.Search`` 文件夹 → 用 MKB 搜索内容

每个动词键带 MUIVerb（中文菜单文案）+ Icon（安装版 exe）+ MultiSelectModel=
Player（每个选中项各起一个 mkb-shell.ps1，服务端合并窗口聚合），command 子键
默认值即命令行：文件用 ``%1``，目录用 ``%V``。

同一入口三用（设计"安装入口三合一"）：设置页开关（HTTP）、CLI
``mkb-service.exe shell install|uninstall|status``、安装器脚本。键名常量支持
注入测试前缀（如 ``MKBTest``），自动化测试在真实 HKCU 上以探针键验证后
try/finally 清理，绝不触碰真实菜单键。只写 HKCU\\Software\\Classes，不删除/
移动任何用户文件；卸载只删自己创建的键。
"""

from __future__ import annotations

import os
import winreg
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from mkb_core.domain.errors import ErrorCode, MkbError

MENU_PREFIX = "MKB"
KEY_PREFIX_SEPARATOR = "."
VERB_IMPORT = "Import"
VERB_SEARCH = "Search"
# 四键 = {文件通配 *, 目录 Directory} x {导入, 搜索}。
TARGETS: tuple[tuple[str, str], ...] = (("*", "%1"), ("Directory", "%V"))
MENU_LABELS: dict[str, str] = {
    VERB_IMPORT: "加入文件库",
    VERB_SEARCH: "用 MKB 搜索内容",
}
MULTI_SELECT_MODEL = "Player"

_MUIVERB = "MUIVerb"
_ICON = "Icon"
_MULTI_SELECT = "MultiSelectModel"
_COMMAND = "command"


class ShellMenuStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    installed: bool
    keys_present: int
    keys_total: int
    script_path: str
    script_found: bool
    exe_path: str
    labels: tuple[str, ...]
    command_preview: str


class ShellIntegrationService:
    """winreg 读写封装；hive/前缀/路径可注入，供探针键测试与 CLI 复用。"""

    def __init__(
        self,
        *,
        hive: int = winreg.HKEY_CURRENT_USER,
        key_prefix: str = "",
        script_path: Path | None = None,
        exe_path: Path | None = None,
        icon_path: Path | None = None,
    ) -> None:
        self._hive = hive
        self._prefix = key_prefix
        install_root = Path(
            os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
        )
        self._script_path = script_path or install_root / "MKB" / "mkb-shell.ps1"
        self._exe_path = exe_path or install_root / "MKB" / "mkb-service.exe"
        # 菜单图标指向专用 ico（exe 是 PyInstaller 控制台程序，其内嵌图标不是品牌图标）
        self._icon_path = icon_path or install_root / "MKB" / "mkb.ico"

    # ------------------------------------------------------------------ 查询

    def status(self) -> ShellMenuStatus:
        present = sum(1 for key in self._verb_keys() if self._key_exists(key))
        return ShellMenuStatus(
            installed=present == len(TARGETS) * 2,
            keys_present=present,
            keys_total=len(TARGETS) * 2,
            script_path=str(self._script_path),
            script_found=self._script_path.exists(),
            exe_path=str(self._exe_path),
            labels=tuple(MENU_LABELS.values()),
            command_preview=self._command_value("*", VERB_IMPORT),
        )

    # ------------------------------------------------------------------ 安装

    def install(self) -> ShellMenuStatus:
        """幂等写入四键（CreateKey+SetValueEx 天然覆盖重写）。"""
        for target, placeholder in TARGETS:
            for verb in (VERB_IMPORT, VERB_SEARCH):
                self._write_verb(target, verb, placeholder)
        return self.status()

    def _write_verb(self, target: str, verb: str, placeholder: str) -> None:
        key_path = self._verb_key(target, verb)
        try:
            with winreg.CreateKey(self._hive, key_path) as key:
                winreg.SetValueEx(key, _MUIVERB, 0, winreg.REG_SZ, MENU_LABELS[verb])
                icon_value = (
                    str(self._icon_path) if self._icon_path.exists() else str(self._exe_path)
                )
                winreg.SetValueEx(key, _ICON, 0, winreg.REG_SZ, icon_value)
                winreg.SetValueEx(key, _MULTI_SELECT, 0, winreg.REG_SZ, MULTI_SELECT_MODEL)
                with winreg.CreateKey(key, _COMMAND) as command_key:
                    winreg.SetValueEx(
                        command_key,
                        None,
                        0,
                        winreg.REG_SZ,
                        self._command_value(target, verb, placeholder),
                    )
        except OSError as error:
            raise MkbError(
                ErrorCode.SHELL_MENU_WRITE_FAILED,
                "写入资源管理器右键菜单注册表失败，请确认当前用户可写 HKCU。",
            ) from error

    # ------------------------------------------------------------------ 卸载

    def uninstall(self) -> ShellMenuStatus:
        """幂等删除四键；键不存在时静默跳过。只删本服务创建的键。"""
        for key_path in self._verb_keys():
            try:
                winreg.DeleteKey(self._hive, rf"{key_path}\{_COMMAND}")
            except FileNotFoundError:
                pass
            except OSError as error:
                raise MkbError(
                    ErrorCode.SHELL_MENU_WRITE_FAILED,
                    "清理资源管理器右键菜单注册表失败，请用卸载脚本的 reg delete 兜底。",
                ) from error
            try:
                winreg.DeleteKey(self._hive, key_path)
            except FileNotFoundError:
                pass
            except OSError as error:
                raise MkbError(
                    ErrorCode.SHELL_MENU_WRITE_FAILED,
                    "清理资源管理器右键菜单注册表失败，请用卸载脚本的 reg delete 兜底。",
                ) from error
        return self.status()

    # ------------------------------------------------------------------ 内部

    def _verb_key(self, target: str, verb: str) -> str:
        name = f"{MENU_PREFIX}{KEY_PREFIX_SEPARATOR}{verb}"
        if self._prefix:
            name = f"{self._prefix}{KEY_PREFIX_SEPARATOR}{name}"
        return rf"Software\Classes\{target}\shell\{name}"

    def _verb_keys(self) -> tuple[str, ...]:
        return tuple(
            self._verb_key(target, verb)
            for target, _ in TARGETS
            for verb in (VERB_IMPORT, VERB_SEARCH)
        )

    def _key_exists(self, key_path: str) -> bool:
        try:
            winreg.OpenKey(self._hive, key_path)
        except FileNotFoundError:
            return False
        except OSError as error:
            raise MkbError(
                ErrorCode.SHELL_MENU_WRITE_FAILED,
                "读取资源管理器右键菜单注册表失败。",
            ) from error
        return True

    def _command_value(self, target: str, verb: str, placeholder: str | None = None) -> str:
        del target  # 四键共用同一命令模板，target 仅用于将来按类型区分。
        placeholder = placeholder or "%1"
        action = "import" if verb == VERB_IMPORT else "search"
        # 原生壳优先（MKB.exe 直接 POST /v1/shell/actions，比 ps1 冷启动快
        # 且省一个 PowerShell 进程）；壳不存在（纯服务安装）时退回 ps1。
        shell_candidates = [
            Path(self._exe_path).parent / "MKB.exe",
            self._script_path.parent / "MKB.exe",
        ]
        for candidate in shell_candidates:
            if candidate.is_file():
                return (
                    f'"{candidate}" -ShellAction {action} '
                    f'--path "{placeholder}" -open'
                )
        script = str(self._script_path)
        return (
            "powershell.exe -NoProfile -ExecutionPolicy Bypass -File "
            f'"{script}" -Action {action} -Path "{placeholder}"'
        )
