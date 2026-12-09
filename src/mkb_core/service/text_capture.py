"""划词取词：模拟 Ctrl+C + 剪贴板轮询（PowerToys 同款通用做法）。

- 取词逻辑（capture_selection）只依赖 KeyboardSender / ClipboardGateway
  两个 Protocol，Win32 调用全部隔离在 WindowsKeyboardSender 与
  clipboard_win 模块里，单测注入 fake 即可覆盖全部分支；
- 目标应用是否响应的判定核心：SendInput 前记录剪贴板序号，之后按
  每 30ms 轮询一次（最长 700ms） GetClipboardSequenceNumber，序号没变 = 取词失败
  （NO_CHANGE，例如前台是管理员权限窗口被 UIPI 拦截）；
- 只保存/恢复 CF_UNICODETEXT。剪贴板里是图片/文件等非文本类型时读不到
  原内容（None），划词后会被选中文本覆盖且不可恢复——决策点 ㉒，
  该限制在设置面板与用户说明中明示。
"""

from __future__ import annotations

import ctypes
import logging
import sys
import time
from collections.abc import Callable
from ctypes import wintypes
from enum import StrEnum
from typing import Protocol

_LOGGER = logging.getLogger(__name__)

MAX_CAPTURE_CHARS = 2_000  # 与 api.app SearchBody.query 上限对齐
DEFAULT_POLL_TIMEOUT_SECONDS = 0.7
DEFAULT_POLL_INTERVAL_SECONDS = 0.03


class CaptureErrorCode(StrEnum):
    NO_CHANGE = "NO_CHANGE"                # 应用未响应（含 UIPI 拦截/低层钩子抢占）
    EMPTY = "EMPTY"                        # 剪贴板为空或仍是非文本内容
    CLIPBOARD_LOCKED = "CLIPBOARD_LOCKED"  # 剪贴板被其他进程占用
    SEND_INPUT_FAILED = "SEND_INPUT_FAILED"  # 系统拒绝注入按键


_CAPTURE_MESSAGES = {
    CaptureErrorCode.NO_CHANGE: (
        "没有取到选中的文字：当前应用没有响应复制操作。"
        "可能选中的内容不可复制，或该窗口权限较高（以管理员运行），"
        "请直接复制后在 MKB 搜索框粘贴。"
    ),
    CaptureErrorCode.EMPTY: (
        "没有取到选中的文字：请先选中文字再按快捷键。"
    ),
    CaptureErrorCode.CLIPBOARD_LOCKED: (
        "剪贴板正被其他程序占用，请稍后重试。"
    ),
    CaptureErrorCode.SEND_INPUT_FAILED: (
        "系统拒绝了模拟按键，无法自动取词，请复制后手动粘贴搜索。"
    ),
}


class CaptureError(Exception):
    """取词失败（语义化四码），由热键循环记录并降级提示，不允许无反应。"""

    def __init__(self, code: CaptureErrorCode, message: str | None = None) -> None:
        super().__init__(message or _CAPTURE_MESSAGES[code])
        self.code = code
        self.message = message or _CAPTURE_MESSAGES[code]


class KeyboardSender(Protocol):
    def send_ctrl_c(self) -> None:
        """模拟一次 Ctrl+C。失败抛 OSError。"""
        ...


class ClipboardGateway(Protocol):
    def read_text(self) -> str | None:
        """读纯文本；非文本返回 None；剪贴板打不开抛 OSError。"""
        ...

    def write_text(self, text: str) -> None:
        """写纯文本；失败抛 OSError。"""
        ...

    def sequence_number(self) -> int: ...


def capture_selection(
    keyboard: KeyboardSender,
    clipboard: ClipboardGateway,
    *,
    poll_timeout_seconds: float = DEFAULT_POLL_TIMEOUT_SECONDS,
    poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
    max_chars: int = MAX_CAPTURE_CHARS,
    clock: Callable[[], float] = time.monotonic,
    sleeper: Callable[[float], None] = time.sleep,
) -> str:
    """保存剪贴板 → 模拟 Ctrl+C → 等序号变化 → 读词 → 恢复剪贴板。

    失败一律抛 CaptureError（保证"取词失败必有明确提示"），且尽力恢复
    原剪贴板内容；原内容为非文本（read_text 返回 None）时无法恢复。
    """
    try:
        original = clipboard.read_text()
    except OSError as error:
        raise CaptureError(CaptureErrorCode.CLIPBOARD_LOCKED) from error

    def _restore_best_effort() -> None:
        if original is None:
            return  # 非文本内容无法恢复（决策点 ㉒）
        try:
            clipboard.write_text(original)
        except OSError:
            _LOGGER.warning("划词后恢复剪贴板原文失败", exc_info=True)

    baseline = clipboard.sequence_number()
    try:
        keyboard.send_ctrl_c()
    except OSError as error:
        _restore_best_effort()
        raise CaptureError(CaptureErrorCode.SEND_INPUT_FAILED) from error

    changed = False
    deadline = clock() + poll_timeout_seconds
    while clock() < deadline:
        if clipboard.sequence_number() != baseline:
            changed = True
            break
        sleeper(poll_interval_seconds)
    if not changed:
        _restore_best_effort()
        raise CaptureError(CaptureErrorCode.NO_CHANGE)

    try:
        text = clipboard.read_text()
    except OSError as error:
        _restore_best_effort()
        raise CaptureError(CaptureErrorCode.CLIPBOARD_LOCKED) from error
    _restore_best_effort()

    if text is None or not text.strip():
        raise CaptureError(CaptureErrorCode.EMPTY)
    return text.strip()[:max_chars]


# --------------------------------------------------------------------------
# 真实键盘注入：SendInput 4 条扫描码事件（Ctrl↓ C↓ C↑ Ctrl↑），
# 非废弃的 keybd_event；结构与句柄宽度严格按 64 位声明。
# --------------------------------------------------------------------------

_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_SCANCODE = 0x0008
_INPUT_KEYBOARD = 1
_SCAN_LCONTROL = 0x1D
_SCAN_C = 0x2E
_VK_CONTROL = 0x11
_VK_C = 0x43


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [
        ("ki", _KEYBDINPUT),
        ("mi", _MOUSEINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUTUNION)]


class WindowsKeyboardSender:
    """KeyboardSender 的真实实现；与取词逻辑分离便于注入 fake。"""

    def __init__(self) -> None:
        if sys.platform == "win32":
            self._user32 = ctypes.WinDLL("user32", use_last_error=True)
            self._user32.SendInput.argtypes = [
                wintypes.UINT,
                ctypes.POINTER(_INPUT),
                ctypes.c_int,
            ]
            self._user32.SendInput.restype = wintypes.UINT
        else:
            self._user32 = None

    def send_ctrl_c(self) -> None:
        if self._user32 is None:
            raise OSError("模拟按键仅在 Windows 上可用。")
        events = (
            self._event(_SCAN_LCONTROL, _VK_CONTROL, key_up=False),
            self._event(_SCAN_C, _VK_C, key_up=False),
            self._event(_SCAN_C, _VK_C, key_up=True),
            self._event(_SCAN_LCONTROL, _VK_CONTROL, key_up=True),
        )
        array = (_INPUT * len(events))(*events)
        sent = self._user32.SendInput(len(events), array, ctypes.sizeof(_INPUT))
        if sent != len(events):
            raise OSError(
                f"SendInput 只注入了 {sent}/{len(events)} 条按键事件"
                f"（WinError {ctypes.get_last_error()}）。"
            )

    @staticmethod
    def _event(scan: int, virtual_key: int, *, key_up: bool) -> _INPUT:
        item = _INPUT()
        item.type = _INPUT_KEYBOARD
        item.union.ki = _KEYBDINPUT(
            wVk=virtual_key,
            wScan=scan,
            dwFlags=_KEYEVENTF_SCANCODE | (_KEYEVENTF_KEYUP if key_up else 0),
            time=0,
            dwExtraInfo=0,
        )
        return item
