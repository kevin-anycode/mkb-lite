"""启动/卡死诊断：thread dump + faulthandler。

参考 LocalSend / LAN Messenger 对「界面冻结」的处理：慢操作异步化 + 每步
可观测 + 卡死时能拿到全部线程的栈。这里提供两件武器：

- ``arm`` / ``release``：启动 90 秒还没完成时，把所有线程调用栈写进
  startup.log，直接暴露「卡在哪一行」。
- ``install_faulthandler``：硬崩溃（access violation）时栈写进同一文件。
"""

from __future__ import annotations

import datetime
import faulthandler
import os
import sys
import threading
import traceback
from pathlib import Path

_DUMP_WAIT_SECONDS = 90.0

_released = threading.Event()


def dump_to(path: Path) -> None:
    """把所有线程的栈写进 path（尽力而为，绝不抛异常）。"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            f"==== thread dump {datetime.datetime.now():%Y-%m-%d %H:%M:%S} "
            f"(pid {os.getpid()}) ====",
        ]
        thread_names = {t.ident: t.name for t in threading.enumerate()}
        frames = sys._current_frames()
        for thread_id, frame in frames.items():
            name = thread_names.get(thread_id, f"tid-{thread_id}")
            lines.append(f"\n--- {name} (tid {thread_id}) ---")
            summary = traceback.StackSummary.extract(traceback.walk_stack(frame))
            for frame_info in summary:
                lines.append(
                    f'  File "{frame_info.filename}", line {frame_info.lineno}, '
                    f"in {frame_info.name}"
                )
                if frame_info.line:
                    lines.append(f"    {frame_info.line.strip()}")
        with path.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    except Exception:
        pass


def arm(deadline_seconds: float = _DUMP_WAIT_SECONDS, *, log_path: Path) -> None:
    """启动看门狗：deadline 秒后还没 release 就 dump 全线程栈。"""

    def _watch() -> None:
        if _released.wait(deadline_seconds):
            return
        dump_to(log_path)

    _released.clear()
    threading.Thread(target=_watch, name="mkb-thread-dump", daemon=True).start()


def release() -> None:
    _released.set()


def install_faulthandler(log_path: Path) -> None:
    """硬崩溃（access violation 等）时把栈写进同一个日志。"""
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        faulthandler.enable(file=log_path.open("a", encoding="utf-8"))
    except Exception:
        pass
