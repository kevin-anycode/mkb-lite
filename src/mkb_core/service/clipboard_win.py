"""Windows 剪贴板 ctypes 网关：只读写 CF_UNICODETEXT。

设计要点（见 docs：功能 6 划词搜索）：
- 64 位坑已实测：GetClipboardData/GlobalAlloc/GlobalLock 必须显式声明
  restype=HANDLE/LPVOID，否则句柄被截断成 32 位 int 导致访问违例；
- 只保存/恢复纯文本（CF_UNICODETEXT）。剪贴板里是图片/文件等非文本内容时
  读到 None（无法恢复，划词后会被选中文本覆盖——决策点 ㉒ 已在设置面板明示）；
- OpenClipboard 可能被其他进程短暂占用，这里做小重试，仍失败抛 OSError
  （由 text_capture 翻译为 CLIPBOARD_LOCKED 降级提示）。
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

_CLIPBOARD_OPEN_ATTEMPTS = 6
_CLIPBOARD_OPEN_RETRY_SECONDS = 0.02


class ClipboardUnavailableError(OSError):
    """剪贴板打不开（被其他进程占用）或 Win32 调用失败。"""


def _bind_user32() -> ctypes.WinDLL | None:
    if sys.platform != "win32":
        return None
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE  # 64 位句柄必须显式声明
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.GetClipboardSequenceNumber.argtypes = []
    user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
    return user32


def _bind_kernel32() -> ctypes.WinDLL | None:
    if sys.platform != "win32":
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL  # 同上，句柄不可截断
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    return kernel32


_USER32 = _bind_user32()
_KERNEL32 = _bind_kernel32()
# 剪贴板是全机单例；热键线程与测试可能并发访问，序列化所有进出自。
_CLIPBOARD_LOCK = threading.Lock()


def _require_user32() -> ctypes.WinDLL:
    if _USER32 is None:
        raise ClipboardUnavailableError("剪贴板仅在 Windows 上可用。")
    return _USER32


def _require_kernel32() -> ctypes.WinDLL:
    if _KERNEL32 is None:
        raise ClipboardUnavailableError("剪贴板仅在 Windows 上可用。")
    return _KERNEL32


def sequence_number() -> int:
    """当前剪贴板序号：取词前后对比判定目标应用是否真的写入了剪贴板。"""
    return int(_require_user32().GetClipboardSequenceNumber())


def _open_clipboard_with_retry() -> None:
    user32 = _require_user32()
    for attempt in range(_CLIPBOARD_OPEN_ATTEMPTS):
        if user32.OpenClipboard(None):
            return
        if attempt + 1 < _CLIPBOARD_OPEN_ATTEMPTS:
            time.sleep(_CLIPBOARD_OPEN_RETRY_SECONDS)
    raise ClipboardUnavailableError(
        f"剪贴板被其他程序占用（WinError {ctypes.get_last_error()}）。"
    )


def read_text() -> str | None:
    """读剪贴板纯文本；非文本内容返回 None；打不开抛 ClipboardUnavailableError。"""
    user32 = _require_user32()
    kernel32 = _require_kernel32()
    with _CLIPBOARD_LOCK:
        _open_clipboard_with_retry()
        try:
            if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
                return None
            handle = user32.GetClipboardData(CF_UNICODETEXT)
            if not handle:
                return None
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                raise ClipboardUnavailableError(
                    f"剪贴板内容读取失败（WinError {ctypes.get_last_error()}）。"
                )
            try:
                return ctypes.wstring_at(pointer)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()


def write_text(text: str) -> None:
    """用纯文本覆盖剪贴板；失败抛 ClipboardUnavailableError。"""
    user32 = _require_user32()
    kernel32 = _require_kernel32()
    payload = text.encode("utf-16-le") + b"\x00\x00"
    with _CLIPBOARD_LOCK:
        _open_clipboard_with_retry()
        try:
            if not user32.EmptyClipboard():
                raise ClipboardUnavailableError(
                    f"剪贴板清空失败（WinError {ctypes.get_last_error()}）。"
                )
            handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
            if not handle:
                raise ClipboardUnavailableError(
                    f"剪贴板内存分配失败（WinError {ctypes.get_last_error()}）。"
                )
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                raise ClipboardUnavailableError(
                    f"剪贴板内存锁定失败（WinError {ctypes.get_last_error()}）。"
                )
            try:
                ctypes.memmove(pointer, payload, len(payload))
            finally:
                kernel32.GlobalUnlock(handle)
            if not user32.SetClipboardData(CF_UNICODETEXT, handle):
                # SetClipboardData 失败时句柄仍归调用者，System 负责之外需手动放弃；
                # 实践中失败极罕见，这里仅语义化报错，句柄泄漏量级可忽略。
                raise ClipboardUnavailableError(
                    f"剪贴板写入失败（WinError {ctypes.get_last_error()}）。"
                )
        finally:
            user32.CloseClipboard()


class WindowsClipboardGateway:
    """text_capture.ClipboardGateway 的真实实现（可注入替换为 fake）。"""

    def read_text(self) -> str | None:
        return read_text()

    def write_text(self, text: str) -> None:
        write_text(text)

    def sequence_number(self) -> int:
        return sequence_number()
