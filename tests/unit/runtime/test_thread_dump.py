"""启动看门狗：卡在启动阶段时能拿到全线程栈。"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from mkb_core.runtime import thread_dump


def test_dump_writes_every_thread_stack(tmp_path: Path) -> None:
    log = tmp_path / "logs" / "startup.log"
    gate = threading.Event()
    marker = threading.Event()

    def _parked() -> None:
        marker.set()
        gate.wait(timeout=10)

    parked = threading.Thread(target=_parked, name="parked-thread", daemon=True)
    parked.start()
    assert marker.wait(timeout=5)

    thread_dump.dump_to(log)
    gate.set()

    text = log.read_text(encoding="utf-8")
    assert "thread dump" in text
    assert "parked-thread" in text
    assert "_parked" in text  # 栈里能看到卡住的具体函数


def test_arm_dumps_after_deadline(tmp_path: Path) -> None:
    log = tmp_path / "logs" / "startup.log"
    thread_dump.arm(deadline_seconds=0.2, log_path=log)
    time.sleep(0.6)
    thread_dump.release()

    assert log.exists()
    assert "thread dump" in log.read_text(encoding="utf-8")


def test_release_cancels_the_dump(tmp_path: Path) -> None:
    log = tmp_path / "logs" / "startup.log"
    thread_dump.arm(deadline_seconds=0.2, log_path=log)
    time.sleep(0.05)
    thread_dump.release()
    time.sleep(0.4)

    assert not log.exists() or "thread dump" not in log.read_text(encoding="utf-8")
