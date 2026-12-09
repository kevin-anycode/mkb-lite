"""窗口导航信号服务：宠物/托盘点击 → 已开主窗口切页。"""

from __future__ import annotations

import threading

from mkb_core.service.navigation import NavigationSignalService


def test_emit_then_poll_returns_latest_signal() -> None:
    service = NavigationSignalService()
    assert service.poll().seq_id == 0
    assert service.poll().view is None

    service.emit("worklog")
    signal = service.poll()
    assert signal.seq_id == 1
    assert signal.view == "worklog"
    assert signal.at is not None


def test_seq_id_monotonically_increases_and_keeps_last_view() -> None:
    service = NavigationSignalService()
    service.emit("mail")
    service.emit("settings")
    signal = service.poll()
    assert signal.seq_id == 2
    assert signal.view == "settings"


def test_poll_does_not_consume_signal() -> None:
    """多窗口（主窗 + 以后可能的副窗）各轮询一次都要能拿到同一条信号。"""
    service = NavigationSignalService()
    service.emit("lan")
    first = service.poll()
    second = service.poll()
    assert first.seq_id == second.seq_id
    assert first.view == second.view == "lan"


def test_emit_is_thread_safe() -> None:
    service = NavigationSignalService()
    threads = [
        threading.Thread(target=service.emit, args=("worklog",)) for _ in range(20)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    # 20 次 emit 恰好 20 个序号，无丢失
    assert service.poll().seq_id == 20
