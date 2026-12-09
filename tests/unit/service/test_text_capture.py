"""划词取词单测：真剪贴板 + fake 键盘覆盖主链路，纯 fake 覆盖异常分支。

设计要求"取词逻辑与 Win32 调用分离"：capture_selection 只依赖
KeyboardSender/ClipboardGateway Protocol；真剪贴板用例在本机（Windows）
直接读写 CF_UNICODETEXT，测试前后保存并恢复用户原剪贴板内容。
"""

import contextlib
import sys

import pytest

from mkb_core.service.text_capture import (
    CaptureError,
    CaptureErrorCode,
    WindowsKeyboardSender,
    capture_selection,
)


class FakeKeyboard:
    """模拟目标应用对 Ctrl+C 的响应：respond 后剪贴板出现响应文本。"""

    def __init__(self, gateway, respond_text: str | None) -> None:
        self._gateway = gateway
        self._respond_text = respond_text
        self.sent = 0

    def send_ctrl_c(self) -> None:
        self.sent += 1
        if self._respond_text is not None:
            self._gateway.write_text(self._respond_text)


class FakeClipboard:
    """纯内存网关：可控异常分支（不碰真实剪贴板）。"""

    def __init__(self, text: str | None, *, read_error: OSError | None = None) -> None:
        self.text = text
        self.read_error = read_error
        self.written: list[str] = []
        self._seq = 100

    def read_text(self) -> str | None:
        if self.read_error is not None:
            raise self.read_error
        return self.text

    def write_text(self, text: str) -> None:
        self.written.append(text)
        self.text = text
        self._seq += 1

    def sequence_number(self) -> int:
        return self._seq


@pytest.fixture()
def real_clipboard_guard():
    """备份并在测试后尽力恢复用户当前剪贴板（真剪贴板用例专用）。"""
    if sys.platform != "win32":
        pytest.skip("真剪贴板用例仅适用于 Windows")
    from mkb_core.service.clipboard_win import read_text, write_text

    original = read_text()
    yield {"read_text": read_text, "write_text": write_text, "original": original}
    if original is not None:
        with contextlib.suppress(OSError):
            write_text(original)


def test_capture_returns_selection_and_restores_clipboard(real_clipboard_guard) -> None:
    from mkb_core.service.clipboard_win import WindowsClipboardGateway, read_text

    guard = real_clipboard_guard
    guard["write_text"]("原始内容A")
    gateway = WindowsClipboardGateway()
    keyboard = FakeKeyboard(gateway, "选中的文字B")

    captured = capture_selection(keyboard, gateway)

    assert captured == "选中的文字B"
    assert keyboard.sent == 1
    # 纯文本剪贴板必须恢复原内容
    assert read_text() == "原始内容A"


def test_capture_no_change_raises_and_keeps_clipboard(real_clipboard_guard) -> None:
    from mkb_core.service.clipboard_win import WindowsClipboardGateway, read_text

    guard = real_clipboard_guard
    guard["write_text"]("保持不变")
    keyboard = FakeKeyboard(WindowsClipboardGateway(), respond_text=None)  # 应用不响应

    with pytest.raises(CaptureError) as excinfo:
        capture_selection(keyboard, WindowsClipboardGateway(), poll_timeout_seconds=0.2)
    assert excinfo.value.code is CaptureErrorCode.NO_CHANGE
    assert read_text() == "保持不变"


def test_capture_empty_after_change_raises_empty(real_clipboard_guard) -> None:
    from mkb_core.service.clipboard_win import WindowsClipboardGateway, read_text

    guard = real_clipboard_guard
    guard["write_text"]("稍后清空")
    # 应用把剪贴板清成空串（或非文本后 read 为空）→ EMPTY
    keyboard = FakeKeyboard(WindowsClipboardGateway(), "")
    with pytest.raises(CaptureError) as excinfo:
        capture_selection(keyboard, WindowsClipboardGateway())
    assert excinfo.value.code is CaptureErrorCode.EMPTY
    assert read_text() == "稍后清空"


def test_capture_truncates_to_max_chars() -> None:
    long_text = "字" * 3000
    clipboard = FakeClipboard("占位")
    keyboard = FakeKeyboard(clipboard, long_text)

    captured = capture_selection(keyboard, clipboard)

    assert captured == "字" * 2000
    # 原剪贴板恢复为占位文本
    assert clipboard.text == "占位"


def test_capture_locked_on_read_raises_clipboard_locked() -> None:
    clipboard = FakeClipboard(None, read_error=OSError("剪贴板被占用"))
    keyboard = FakeKeyboard(clipboard, None)

    with pytest.raises(CaptureError) as excinfo:
        capture_selection(keyboard, clipboard)
    assert excinfo.value.code is CaptureErrorCode.CLIPBOARD_LOCKED
    assert keyboard.sent == 0  # 打不开剪贴板就不该发按键


def test_capture_send_failure_restores_and_raises() -> None:
    class BrokenKeyboard:
        def send_ctrl_c(self) -> None:
            raise OSError("injection blocked")

    clipboard = FakeClipboard("原文本")
    with pytest.raises(CaptureError) as excinfo:
        capture_selection(BrokenKeyboard(), clipboard)
    assert excinfo.value.code is CaptureErrorCode.SEND_INPUT_FAILED
    assert clipboard.written == ["原文本"]  # 尽力恢复原剪贴板


def test_capture_non_text_cannot_be_restored_but_still_captures() -> None:
    # 原剪贴板是非文本（read_text → None）：决策点 ㉒，无法恢复但仍要出结果。
    clipboard = FakeClipboard(None)
    keyboard = FakeKeyboard(clipboard, "新文本")

    captured = capture_selection(keyboard, clipboard)

    assert captured == "新文本"
    # written 里只有 fake 键盘（模拟应用复制）的一次写入；取词逻辑对 None
    # 原内容不做恢复写入。
    assert clipboard.written == ["新文本"]


@pytest.mark.skipif(sys.platform != "win32", reason="SendInput 仅 Windows")
def test_windows_keyboard_sender_event_layout() -> None:
    """不真发按键（会打扰前台应用），只验证 64 位 INPUT 结构与事件编码。"""
    import ctypes

    from mkb_core.service.text_capture import (
        _INPUT,
        _KEYEVENTF_KEYUP,
        _KEYEVENTF_SCANCODE,
    )

    # x64 上 INPUT 必须是 40 字节（union 含 MOUSEINPUT），否则 SendInput 行为未定义
    assert ctypes.sizeof(_INPUT) == 40

    down = WindowsKeyboardSender._event(0x1D, 0x11, key_up=False)
    assert down.type == 1  # INPUT_KEYBOARD
    assert down.union.ki.wVk == 0x11
    assert down.union.ki.wScan == 0x1D
    assert down.union.ki.dwFlags == _KEYEVENTF_SCANCODE

    up = WindowsKeyboardSender._event(0x2E, 0x43, key_up=True)
    assert up.union.ki.dwFlags == _KEYEVENTF_SCANCODE | _KEYEVENTF_KEYUP

    sender = WindowsKeyboardSender()
    assert sender._user32 is not None  # Windows 上必须拿到 user32 绑定
