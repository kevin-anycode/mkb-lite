"""划词搜索的内存态服务：最新取词记录 + 前端窗口心跳。

- 划词记录是易失临时数据 → 纯内存、不建表不加迁移；只保留最新一条，
  App 每 3s 轮询 /poll，用 seq_id 去重（新 seq_id 恰触发一次跳搜索页）；
- poll 兼窗口心跳：心跳超过 10s（按前端 3s 轮询节奏留出容忍）视为窗口未开，
  热键循环据此决定是否自动开窗 / 发系统 Toast；
- 热键状态（registered/conflict/error）由热键循环推过来，poll 一并带回，
  前端可在不改键的情况下发现"快捷键被占用"。
"""

from __future__ import annotations

import threading
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict

MAX_TEXT_CHARS = 2_000
HEARTBEAT_TIMEOUT_SECONDS = 10.0


class HotkeyState(BaseModel):
    """热键注册状态（热键循环写入、poll/GET 读出）。"""

    model_config = ConfigDict(frozen=True)
    registered: bool = False
    conflict: bool = False
    error: str | None = None
    accelerator: str = ""


class SelectionSnapshot(BaseModel):
    """GET /v1/selection-search/poll 的 data（调用即心跳）。"""

    model_config = ConfigDict(frozen=True)
    seq_id: int
    status: Literal["captured", "error", "none"]
    text: str = ""
    error_code: str | None = None
    message: str | None = None
    captured_at: float | None = None
    hotkey_registered: bool = False
    hotkey_conflict: bool = False
    hotkey_error: str | None = None


class SelectionSearchService:
    def __init__(self, *, heartbeat_timeout_seconds: float = HEARTBEAT_TIMEOUT_SECONDS) -> None:
        self._lock = threading.Lock()
        self._heartbeat_timeout = heartbeat_timeout_seconds
        self._seq_id = 0
        self._status: Literal["captured", "error", "none"] = "none"
        self._text = ""
        self._error_code: str | None = None
        self._message: str | None = None
        self._captured_at: float | None = None
        self._hotkey = HotkeyState()
        self._last_heartbeat: float | None = None

    # ------------------------------------------------------------- 记录（热键线程）

    def record_text(self, text: str) -> int:
        with self._lock:
            self._seq_id += 1
            self._status = "captured"
            self._text = text
            self._error_code = None
            self._message = None
            self._captured_at = time.monotonic()
            return self._seq_id

    def record_error(self, error_code: str, message: str) -> int:
        with self._lock:
            self._seq_id += 1
            self._status = "error"
            self._text = ""
            self._error_code = error_code
            self._message = message
            self._captured_at = time.monotonic()
            return self._seq_id

    def update_hotkey_state(self, state: HotkeyState) -> None:
        with self._lock:
            self._hotkey = state

    # ------------------------------------------------------------- 查询（HTTP 线程）

    def poll(self) -> SelectionSnapshot:
        """返回最新记录并刷新窗口心跳。"""
        with self._lock:
            self._last_heartbeat = time.monotonic()
            return self._snapshot_locked()

    def peek(self) -> SelectionSnapshot:
        """只读快照，不刷新心跳（测试/内部检查用，不作为前端心跳入口）。"""
        with self._lock:
            return self._snapshot_locked()

    def _snapshot_locked(self) -> SelectionSnapshot:
        return SelectionSnapshot(
            seq_id=self._seq_id,
            status=self._status,
            text=self._text,
            error_code=self._error_code,
            message=self._message,
            captured_at=self._captured_at,
            hotkey_registered=self._hotkey.registered,
            hotkey_conflict=self._hotkey.conflict,
            hotkey_error=self._hotkey.error,
        )

    def hotkey_state(self) -> HotkeyState:
        with self._lock:
            return self._hotkey

    def window_alive(self, *, now: float | None = None) -> bool:
        """前端窗口是否还活着（心跳超时视为未开窗）。"""
        moment = time.monotonic() if now is None else now
        with self._lock:
            if self._last_heartbeat is None:
                return False
            return moment - self._last_heartbeat <= self._heartbeat_timeout
