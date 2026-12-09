"""后台文档扫描：把「扫描本机文档」从同步请求改成可后台运行的任务。

设计对齐 ``duplicate_scan``：

- 自管 daemon 线程；同一时刻只允许一个扫描（重复启动抛 409）；
- 状态驻留内存：服务重启后回到 IDLE，不需要清理历史；
- 取消只是让扫描线程尽快停下并丢弃结果，不影响已经导入的文档；
- 扫描完成后结果一直保留到下一次扫描开始，前端可随时回来查看。
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.service.scan import ScanResult, scan_documents

_LOGGER = logging.getLogger(__name__)

DocumentScanState = Literal["IDLE", "SCANNING", "COMPLETED", "CANCELLED", "FAILED"]


class DocumentScanStatus(BaseModel):
    model_config = ConfigDict(frozen=True)
    run_id: str | None = None
    state: DocumentScanState = "IDLE"
    roots: tuple[str, ...] = ()
    # 已遍历的文件数（含被过滤的和非文档），用于显示“正在扫描 N 个文件”。
    scanned_files: int = Field(default=0, ge=0)
    # 已命中的可导入文档数（最终结果可能因 max_results 截断）。
    kept_files: int = Field(default=0, ge=0)
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None
    result: ScanResult | None = None


class DocumentScanService:
    """后台文档扫描：自管线程 + 内存状态，供前端轮询与「完成提醒」。"""

    def __init__(
        self,
        scanner: Callable[..., ScanResult] = scan_documents,
    ) -> None:
        self._scanner = scanner
        self._lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._status = DocumentScanStatus()

    # ------------------------------------------------------------------ 对外操作

    def start(
        self,
        roots: Sequence[str] | None = None,
        *,
        max_results: int = 2_000,
    ) -> DocumentScanStatus:
        """启动一次后台扫描；已有扫描在跑时抛 409。"""
        requested = tuple(root.strip() for root in (roots or ()) if root and root.strip())
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise MkbError(
                    ErrorCode.DOCUMENT_SCAN_ALREADY_RUNNING,
                    "已有一个本机文档扫描在进行。",
                )
            run_id = str(uuid4())
            self._cancel_event.clear()
            self._status = DocumentScanStatus(
                run_id=run_id,
                state="SCANNING",
                roots=requested,
                started_at=datetime.now(UTC).isoformat(),
            )
            self._thread = threading.Thread(
                target=self._run_guarded,
                args=(run_id, requested, max_results),
                name="mkb-document-scan",
                daemon=True,
            )
            self._thread.start()
            return self._status

    def status(self) -> DocumentScanStatus:
        with self._lock:
            return self._status

    def cancel(self) -> DocumentScanStatus:
        """请求取消；不在扫描中时是幂等的，直接返回当前状态。"""
        with self._lock:
            if self._status.state != "SCANNING":
                return self._status
            self._cancel_event.set()
            return self._status

    # ------------------------------------------------------------------ 内部实现

    def _run_guarded(self, run_id: str, roots: tuple[str, ...], max_results: int) -> None:
        try:
            result = self._scanner(
                roots,
                max_results=max_results,
                on_progress=lambda scanned, kept: self._update_progress(
                    run_id, scanned, kept
                ),
                should_stop=self._cancel_event.is_set,
            )
        except Exception as error:
            _LOGGER.exception("Document scan failed")
            self._finish(
                run_id,
                state="FAILED",
                error=str(error) or "扫描失败，请稍后重试。",
            )
            return

        if self._cancel_event.is_set():
            self._finish(run_id, state="CANCELLED")
            return
        self._finish(
            run_id,
            state="COMPLETED",
            kept_files=len(result.items),
            result=result,
        )

    def _update_progress(self, run_id: str, scanned: int, kept: int) -> None:
        with self._lock:
            if self._status.run_id != run_id or self._status.state != "SCANNING":
                return
            self._status = self._status.model_copy(
                update={"scanned_files": scanned, "kept_files": kept}
            )

    def _finish(
        self,
        run_id: str,
        *,
        state: DocumentScanState,
        error: str | None = None,
        kept_files: int | None = None,
        result: ScanResult | None = None,
    ) -> None:
        with self._lock:
            if self._status.run_id != run_id:
                return
            update: dict[str, object] = {
                "state": state,
                "finished_at": datetime.now(UTC).isoformat(),
                "error": error,
                "result": result,
            }
            if kept_files is not None:
                update["kept_files"] = kept_files
            self._status = self._status.model_copy(update=update)
