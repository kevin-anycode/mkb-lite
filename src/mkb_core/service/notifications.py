"""后台任务通知聚合：把导入、扫描、模型安装的结果汇成一条时间线。

设计原则：

- **只读派生**：通知不单独建表，而是从 ``jobs`` / ``duplicate_scan_runs`` /
  ``model_installation``（以及内存里的文档扫描状态）按终态实时派生，服务重启、
  库表迁移都不会丢历史，也不会写脏数据。
- **稳定 id**：每条通知的 ``id`` 由其来源主键决定，前端据此去重；重复轮询不会重复提醒。
- **只报终态**：进行中的任务不产生通知，用户主动取消的导入也不打扰。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.document_scan import DocumentScanService

NotificationKind = Literal[
    "import",
    "document_scan",
    "duplicate_scan",
    "model_installation",
]
NotificationLevel = Literal["success", "warning", "error", "info"]
NotificationTarget = Literal["tasks", "libraries", "duplicates", "settings"]


class TaskNotification(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    kind: NotificationKind
    level: NotificationLevel
    title: str
    message: str
    created_at: str
    target: NotificationTarget
    ref_id: str


class NotificationFeed(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: tuple[TaskNotification, ...]
    generated_at: str


class NotificationService:
    """汇总后台任务的完成/失败事件，供桌面端做统一提醒。"""

    def __init__(
        self,
        database: ApplicationDatabase,
        *,
        document_scan: DocumentScanService | None = None,
    ) -> None:
        self._database = database
        self._document_scan = document_scan

    def list_notifications(self, *, limit: int = 20) -> NotificationFeed:
        if limit < 1:
            raise ValueError("limit must be positive")
        events = [
            *self._import_events(limit),
            *self._duplicate_events(limit),
            *self._document_scan_events(),
            *self._model_events(),
        ]
        events.sort(key=lambda item: item.created_at, reverse=True)
        return NotificationFeed(
            items=tuple(events[:limit]),
            generated_at=datetime.now(UTC).isoformat(),
        )

    # ------------------------------------------------------------------ 导入任务

    def _import_events(self, limit: int) -> list[TaskNotification]:
        rows = self._database.execute(
            """
            SELECT j.id, j.status, j.finished_at, kb.name AS kb_name,
                (SELECT COUNT(*) FROM job_items AS i
                 WHERE i.job_id = j.id AND i.status IN ('SUCCEEDED', 'UNCHANGED'))
                    AS succeeded,
                (SELECT COUNT(*) FROM job_items AS i
                 WHERE i.job_id = j.id AND i.status = 'FAILED') AS failed
            FROM jobs AS j
            LEFT JOIN knowledge_bases AS kb ON kb.id = j.knowledge_base_id
            WHERE j.status IN ('COMPLETED', 'COMPLETED_WITH_ERRORS')
              AND j.finished_at IS NOT NULL
            ORDER BY j.finished_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        events: list[TaskNotification] = []
        for row in rows:
            succeeded = int(row["succeeded"] or 0)
            failed = int(row["failed"] or 0)
            library = str(row["kb_name"] or "文件库")
            if failed > 0:
                level: NotificationLevel = "warning"
                title = "文件导入完成，部分失败"
                message = f"「{library}」成功 {succeeded} 个，失败 {failed} 个。"
            else:
                level = "success"
                title = "文件导入完成"
                message = (
                    f"「{library}」成功处理 {succeeded} 个文件。"
                    if succeeded > 0
                    else f"「{library}」没有新增文件。"
                )
            events.append(
                TaskNotification(
                    id=f"import:{row['id']}",
                    kind="import",
                    level=level,
                    title=title,
                    message=message,
                    created_at=str(row["finished_at"]),
                    target="tasks",
                    ref_id=str(row["id"]),
                )
            )
        return events

    # ------------------------------------------------------------------ 重复扫描

    def _duplicate_events(self, limit: int) -> list[TaskNotification]:
        rows = self._database.execute(
            """
            SELECT r.id, r.state, r.error, r.finished_at,
                (SELECT COUNT(*) FROM duplicate_scan_groups AS g
                 WHERE g.run_id = r.id) AS group_count
            FROM duplicate_scan_runs AS r
            WHERE r.state IN ('COMPLETED', 'FAILED')
              AND r.finished_at IS NOT NULL
            ORDER BY r.finished_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        events: list[TaskNotification] = []
        for row in rows:
            run_id = str(row["id"])
            if str(row["state"]) == "FAILED":
                level: NotificationLevel = "error"
                title = "重复文档扫描失败"
                message = str(row["error"] or "扫描没有完成，请稍后重试。")
            else:
                groups = int(row["group_count"] or 0)
                level = "success" if groups > 0 else "info"
                title = "重复文档扫描完成"
                message = (
                    f"发现 {groups} 组重复或相似文件，可以挑选后清理。"
                    if groups > 0
                    else "没有发现重复文档。"
                )
            events.append(
                TaskNotification(
                    id=f"duplicate_scan:{run_id}",
                    kind="duplicate_scan",
                    level=level,
                    title=title,
                    message=message,
                    created_at=str(row["finished_at"]),
                    target="duplicates",
                    ref_id=run_id,
                )
            )
        return events

    # ------------------------------------------------------------------ 本机文档扫描

    def _document_scan_events(self) -> list[TaskNotification]:
        if self._document_scan is None:
            return []
        status = self._document_scan.status()
        if status.run_id is None or status.finished_at is None:
            return []
        if status.state == "COMPLETED":
            kept = len(status.result.items) if status.result else status.kept_files
            return [
                TaskNotification(
                    id=f"document_scan:{status.run_id}",
                    kind="document_scan",
                    level="success",
                    title="本机文档扫描完成",
                    message=f"找到 {kept} 个可导入的文档，可以挑选后导入文件库。",
                    created_at=status.finished_at,
                    target="libraries",
                    ref_id=status.run_id,
                )
            ]
        if status.state == "FAILED":
            return [
                TaskNotification(
                    id=f"document_scan:{status.run_id}",
                    kind="document_scan",
                    level="error",
                    title="本机文档扫描失败",
                    message=status.error or "扫描没有完成，请稍后重试。",
                    created_at=status.finished_at,
                    target="libraries",
                    ref_id=status.run_id,
                )
            ]
        return []

    # ------------------------------------------------------------------ 模型安装

    def _model_events(self) -> list[TaskNotification]:
        row = self._database.execute(
            """
            SELECT status, updated_at, component_label, error_message
            FROM model_installation
            WHERE singleton_id = 1 AND status IN ('READY', 'FAILED')
            """
        ).fetchone()
        if row is None or not row["updated_at"]:
            return []
        status = str(row["status"])
        updated_at = str(row["updated_at"])
        if status == "READY":
            return [
                TaskNotification(
                    id=f"model_installation:{updated_at}",
                    kind="model_installation",
                    level="success",
                    title="本地模型已就绪",
                    message="现在可以离线问答、摘要和语义检索了。",
                    created_at=updated_at,
                    target="settings",
                    ref_id="model_installation",
                )
            ]
        return [
            TaskNotification(
                id=f"model_installation:{updated_at}",
                kind="model_installation",
                level="error",
                title="本地模型安装失败",
                message=str(row["error_message"] or "安装没有完成，可在设置中重试。"),
                created_at=updated_at,
                target="settings",
                ref_id="model_installation",
            )
        ]
