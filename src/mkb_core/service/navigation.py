"""窗口导航信号的内存态服务：宠物/托盘点击 → 已开的主窗口切页。

宠物弹卡点击最终 subprocess 调 mkb-open-window.ps1 开窗。主窗口已存在时
脚本只能聚焦旧窗口、URL 里的 view 会被丢弃——窗口起来后停在原页面，
看起来就是「点待办弹出的不是待办页」。本服务把点击时的 view 记成一条
带自增序号的信号，主窗口前端在已有轮询里顺带 poll，发现新序号就切换
到对应页面。

与划词搜索（selection_search）同款模式：纯内存、不建表不加迁移，
信号是一次性导航意图，丢了也就少切一次页，重启无所谓。
"""

from __future__ import annotations

import threading
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict

# view 与主窗口 destinations / initialDestination 对齐；lan=局域网页，
# chat 会被前端当作 lan 处理（独立聊天窗有自己的窗口，主窗里的 chat
# 视图是「在当前窗口打开」的降级形态）。
NavigationView = Literal[
    "home", "search", "quick", "chat", "lan", "mail", "worklog", "settings"
]


class NavigationSignal(BaseModel):
    """GET /v1/window/navigation 的 data。"""

    model_config = ConfigDict(frozen=True)

    seq_id: int = 0
    view: NavigationView | None = None
    at: float | None = None


class NavigationSignalService:
    """最新一条导航信号；序号单调递增，前端按序号去重。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seq_id = 0
        self._view: NavigationView | None = None
        self._at: float | None = None

    def emit(self, view: str) -> int:
        """记录一次导航请求；返回序号。"""
        with self._lock:
            self._seq_id += 1
            self._view = view  # type: ignore[assignment]
            self._at = time.monotonic()
            return self._seq_id

    def poll(self) -> NavigationSignal:
        """前端轮询读最新信号（不清空：靠 seq_id 去重，多窗口各消费一次）。"""
        with self._lock:
            return NavigationSignal(seq_id=self._seq_id, view=self._view, at=self._at)


__all__ = ["NavigationSignal", "NavigationSignalService", "NavigationView"]
