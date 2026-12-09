"""原生壳模式门控：MKB_NATIVE_SHELL=1 时开窗走壳的回环 IPC。

C# 壳（apps/desktop-win）接管托盘/宠物/热键窗口；Python 侧只保留
pet.json 偏好读写与 /v1/pet、/v1/pet/feed 的数据供给。
"""

from __future__ import annotations

from mkb_core.runtime.service_host import _native_shell_mode


def test_native_shell_mode_off_by_default(monkeypatch) -> None:
    monkeypatch.delenv("MKB_NATIVE_SHELL", raising=False)
    assert _native_shell_mode() is False


def test_native_shell_mode_on_when_set(monkeypatch) -> None:
    monkeypatch.setenv("MKB_NATIVE_SHELL", "1")
    assert _native_shell_mode() is True


def test_native_shell_mode_ignores_other_values(monkeypatch) -> None:
    monkeypatch.setenv("MKB_NATIVE_SHELL", "0")
    assert _native_shell_mode() is False
    monkeypatch.setenv("MKB_NATIVE_SHELL", "")
    assert _native_shell_mode() is False


def test_open_window_prefers_ipc_in_native_mode(monkeypatch) -> None:
    """原生壳模式 open_window 走 IPC；IPC 失败退回脚本路径。"""
    import sys

    from mkb_core.runtime import window_open as tray_win32

    monkeypatch.setenv("MKB_NATIVE_SHELL", "1")
    calls: list[str] = []

    def fake_ipc(view: str) -> None:
        calls.append(view)

    monkeypatch.setattr(tray_win32, "_open_window_via_ipc", fake_ipc)
    tray_win32.open_window("chat")
    assert calls == ["chat"]

    # IPC 失败 → 退回 ps1（monkeypatch 脚本函数避免真起进程）
    ipc_calls: list[str] = []

    def failing_ipc(view: str) -> None:
        ipc_calls.append(view)
        raise ConnectionError("shell not running")

    script_calls: list[str] = []

    def fake_script(view: str) -> None:
        script_calls.append(view)

    monkeypatch.setattr(tray_win32, "_open_window_via_ipc", failing_ipc)
    monkeypatch.setattr(tray_win32, "_open_window_via_script", fake_script)
    tray_win32.open_window("home")
    assert ipc_calls == ["home"]
    assert script_calls == ["home"]

    # 非原生模式直接走脚本
    monkeypatch.delenv("MKB_NATIVE_SHELL", raising=False)
    monkeypatch.setattr(tray_win32, "_open_window_via_ipc", fake_ipc)
    tray_win32.open_window("quick")
    assert calls == ["chat"]  # ipc 未被再次调用
    assert script_calls == ["home", "quick"]

    if sys.platform != "win32":
        # 非 Windows 仅验证函数逻辑，无需清理
        return
