"""启动打点：把「服务卡在哪一步」写到 logs/startup.log。

PyInstaller 单文件首次启动要先解包 190MB，杀毒扫描、磁盘慢或数据目录权限
异常时可能停在这一步；而 uvicorn 的日志级别是 warning，正常启动什么都不
打印。结果就是启动器一直等 /health，用户只看到「正在启动本地服务」不动。

每一步落一行时间戳（含 pid），启动器等 60 秒还没好时会把这个文件直接打到
窗口里，从而区分「解包阶段卡住」「打开数据库卡住」「模型/局域网初始化卡住」。
"""

from __future__ import annotations

import datetime
import os
import sys
from pathlib import Path


def enabled() -> bool:
    """开发/测试默认不打点，安装版 exe（frozen）默认开启。"""
    if os.environ.get("MKB_BOOT_TRACE") == "1":
        return True
    return bool(getattr(sys, "frozen", False))


def default_log_path(data_root: Path | None = None) -> Path:
    if data_root is not None:
        return Path(data_root) / "logs" / "startup.log"
    root = os.environ.get("APPDATA")
    base = Path(root) if root else Path.home() / "AppData" / "Roaming"
    return base / "com.mkb.desktop" / "logs" / "startup.log"


def trace(message: str, data_root: Path | None = None) -> None:
    if not enabled():
        return
    try:
        path = default_log_path(data_root)
        path.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with path.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp}  [{os.getpid()}] {message}\n")
    except Exception:
        # 打点失败绝不能影响启动。
        pass


def reset(data_root: Path | None = None) -> None:
    if not enabled():
        return
    try:
        path = default_log_path(data_root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
    except Exception:
        pass
