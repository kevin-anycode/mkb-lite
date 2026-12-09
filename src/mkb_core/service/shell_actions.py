"""资源管理器右键动作：mkb-shell.ps1 的服务端落点（功能 2）。

- **import**：直连 :meth:`JobService.enqueue_import` 进既有导入管线（任务中心
  1s 轮询可见），目标库为独立的「快速收藏」库（不存在自动创建）；
  **刻意绕开 ``POST /v1/imports`` 的 watcher 分支**——右键导入是一次性语义，
  不悄悄建立目录监控关系。源文件按原路径引用（fingerprint_file），不复制/
  移动/覆盖；
- **search**：只记一行 PENDING 动作，query 取首路径文件名去扩展名；前端经
  ``?shell=<id>`` 深链读走后调 consume 置为 consumed（窗口刷新不重复触发）；
- **多选合并**：资源管理器多选会对每个文件各起一个 mkb-shell.ps1（PowerShell
  轻量脚本，0.4s 生命周期），本服务把合并窗口内同 kind 的 PENDING import 动作
  追加到同一条导入任务（复用 :meth:`JobService.add_items` 的 INSERT OR IGNORE
  幂等去重）。合并要求底层 job 仍是 PENDING——job 已被 ImportWorkerLoop 认领
  （RUNNING）后再追加的条目不会被处理，此时直接开新动作新 job（设计测试项
  "RUNNING 后新 job"）。search 动作不合并：每个窗口要拿到自己的动作 id 与
  查询词（验收项"连点两次各开一窗"）。

合并窗口默认 60s（设计 headline），可按风险表建议缩到 2~5s（参数化注入）。
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.jobs import ImportRequest, JobService

ShellActionKind = Literal["import", "search"]
ShellActionStatus = Literal["pending", "consumed"]

# 方案 A：右键「加入文件库」统一进独立的「快速收藏」库，
# 随手存的内容集中一处，不混入用户正式整理的库。
DEFAULT_LIBRARY_NAME = "快速收藏"
DEFAULT_LIBRARY_COLOR = "violet"
MAX_PATHS_PER_REQUEST = 200
DEFAULT_MERGE_WINDOW_SECONDS = 60.0


class ShellAction(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    kind: ShellActionKind
    status: ShellActionStatus
    job_id: str | None = None
    query: str | None = None
    paths: tuple[str, ...] = ()
    created_at: datetime
    updated_at: datetime


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _iso(moment: datetime) -> str:
    return moment.isoformat()


class ShellActionService:
    def __init__(
        self,
        database: ApplicationDatabase,
        catalog: Catalog,
        jobs: JobService,
        *,
        merge_window_seconds: float = DEFAULT_MERGE_WINDOW_SECONDS,
        default_library_name: str = DEFAULT_LIBRARY_NAME,
        now_provider: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._database = database
        self._catalog = catalog
        self._jobs = jobs
        self._merge_window = timedelta(seconds=merge_window_seconds)
        self._default_library_name = default_library_name
        self._now = now_provider
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ 创建

    def create(self, kind: ShellActionKind, paths: Sequence[str]) -> ShellAction:
        cleaned = tuple(dict.fromkeys(p.strip() for p in paths if p and p.strip()))
        if not cleaned:
            raise ValueError("at least one path is required")
        with self._lock:
            moment = self._now()
            if kind == "import":
                merged = self._mergeable_import_action(moment)
                if merged is not None:
                    return self._append_to_import_action(merged, cleaned, moment)
                return self._create_import_action(cleaned, moment)
            return self._create_search_action(cleaned, moment)

    def _create_import_action(
        self, paths: tuple[str, ...], moment: datetime
    ) -> ShellAction:
        job = self._jobs.enqueue_import(
            ImportRequest(
                knowledge_base_id=self._default_knowledge_base_id(),
                paths=tuple(Path(p) for p in paths),
                recursive=True,
                managed_copy=False,
            )
        )
        # 立即落 items：任务中心开箱可见条目数（enqueue 本身不写 job_items，
        # 要等 ImportWorker 认领）；worker 认领时 add_items 再次插入，靠
        # UNIQUE(job_id, normalized_path) + INSERT OR IGNORE 幂等收敛。
        self._jobs.add_items(job.id, tuple(Path(p) for p in paths))
        return self._insert("import", paths, moment, job_id=job.id)

    def _create_search_action(
        self, paths: tuple[str, ...], moment: datetime
    ) -> ShellAction:
        # 文件名（去扩展名）全库搜索（决策点 ⑥）；目录取目录名。
        query = Path(paths[0]).stem or paths[0]
        return self._insert("search", paths, moment, query=query)

    def _insert(
        self,
        kind: ShellActionKind,
        paths: tuple[str, ...],
        moment: datetime,
        *,
        job_id: str | None = None,
        query: str | None = None,
    ) -> ShellAction:
        action_id = str(uuid4())
        created = _iso(moment)
        self._database.execute(
            """
            INSERT INTO shell_actions(
                id, kind, status, job_id, query, paths_json, created_at, updated_at
            ) VALUES (?, ?, 'pending', ?, ?, ?, ?, ?)
            """,
            (
                action_id,
                kind,
                job_id,
                query,
                json.dumps(paths, ensure_ascii=False),
                created,
                created,
            ),
        )
        return self.get(action_id)

    # -------------------------------------------------------- 合并（import 专用）

    def _mergeable_import_action(self, moment: datetime) -> ShellAction | None:
        """合并窗口内、状态仍 pending、且底层 job 尚未被认领的最近 import 动作。"""
        threshold = _iso(moment - self._merge_window)
        row = self._database.execute(
            """
            SELECT sa.id AS action_id
            FROM shell_actions AS sa
            JOIN jobs AS j ON j.id = sa.job_id
            WHERE sa.kind = 'import' AND sa.status = 'pending'
              AND sa.created_at >= ?
            ORDER BY sa.created_at DESC, sa.id
            LIMIT 1
            """,
            (threshold,),
        ).fetchone()
        if row is None:
            return None
        action = self.get(str(row["action_id"]))
        # job 已被 ImportWorkerLoop 认领（RUNNING）后追加的条目不会被处理：
        # 放弃合并，让这次右键开全新的动作与任务。
        status_row = self._database.execute(
            "SELECT status FROM jobs WHERE id = ?", (action.job_id or "",)
        ).fetchone()
        if status_row is None or str(status_row["status"]) != "PENDING":
            return None
        return action

    def _append_to_import_action(
        self, action: ShellAction, paths: tuple[str, ...], moment: datetime
    ) -> ShellAction:
        # INSERT OR IGNORE on normalized_path：重复路径幂等跳过（jobs.add_items）。
        self._jobs.add_items(action.job_id or "", tuple(Path(p) for p in paths))
        merged_paths = tuple(dict.fromkeys((*action.paths, *paths)))
        self._database.execute(
            "UPDATE shell_actions SET paths_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(merged_paths, ensure_ascii=False), _iso(moment), action.id),
        )
        return self.get(action.id)

    def _default_knowledge_base_id(self) -> str:
        """目标库 = 名为「快速收藏」的独立库；不存在时自动创建（方案 A）。"""
        for base in self._catalog.list_knowledge_bases():
            if base.name == self._default_library_name:
                return base.id
        created = self._catalog.create_knowledge_base(
            self._default_library_name, DEFAULT_LIBRARY_COLOR
        )
        return created.id

    # ------------------------------------------------------------- 查询 / 消费

    def get(self, action_id: str) -> ShellAction:
        row = self._database.execute(
            "SELECT * FROM shell_actions WHERE id = ?", (action_id,)
        ).fetchone()
        if row is None:
            raise MkbError(ErrorCode.SHELL_ACTION_NOT_FOUND, "右键动作不存在或已被清理。")
        return self._action_from_row(row)

    def consume(self, action_id: str) -> ShellAction:
        """置为 consumed（幂等）：前端深链消费入口，防窗口刷新重复触发查询。"""
        with self._lock:
            action = self.get(action_id)
            if action.status == "pending":
                self._database.execute(
                    "UPDATE shell_actions SET status = 'consumed', updated_at = ? WHERE id = ?",
                    (_iso(self._now()), action_id),
                )
            return self.get(action_id)

    def _action_from_row(self, row: sqlite3.Row) -> ShellAction:
        return ShellAction(
            id=str(row["id"]),
            kind=str(row["kind"]),  # type: ignore[arg-type]
            status=str(row["status"]),  # type: ignore[arg-type]
            job_id=None if row["job_id"] is None else str(row["job_id"]),
            query=None if row["query"] is None else str(row["query"]),
            paths=tuple(json.loads(str(row["paths_json"]))),
            created_at=datetime.fromisoformat(str(row["created_at"])),
            updated_at=datetime.fromisoformat(str(row["updated_at"])),
        )
