from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from mkb_core.domain.errors import ErrorCode
from mkb_core.service.database import ApplicationDatabase

JobStatus = Literal[
    "PENDING",
    "RUNNING",
    "COMPLETED",
    "COMPLETED_WITH_ERRORS",
    "CANCELLED",
]
ItemStatus = Literal["PENDING", "RUNNING", "SUCCEEDED", "UNCHANGED", "FAILED", "CANCELLED"]


class ImportRequest(BaseModel):
    model_config = ConfigDict(frozen=True)
    knowledge_base_id: str
    paths: tuple[Path, ...]
    recursive: bool = True
    managed_copy: bool = False


class Job(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    knowledge_base_id: str
    status: JobStatus
    request: ImportRequest
    total_items: int
    succeeded_items: int
    failed_items: int


class JobItem(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    job_id: str
    source_path: Path
    status: ItemStatus
    error_code: ErrorCode | None = None
    error_message: str | None = None


class JobPage(BaseModel):
    model_config = ConfigDict(frozen=True)
    items: tuple[Job, ...]
    total: int
    page: int
    page_size: int


class JobService:
    def __init__(self, database: ApplicationDatabase) -> None:
        self._database = database

    def active_job_count(self) -> int:
        row = self._database.execute(
            "SELECT COUNT(*) AS count FROM jobs WHERE status IN ('PENDING', 'RUNNING')"
        ).fetchone()
        assert row is not None  # COUNT(*) 恒返回一行
        return int(row["count"])

    def enqueue_import(self, request: ImportRequest) -> Job:
        job_id = str(uuid4())
        payload = request.model_dump(mode="json")
        self._database.execute(
            """
            INSERT INTO jobs(
                id, kind, status, knowledge_base_id, payload_json, created_at,
                started_at, finished_at, cancel_requested
            ) VALUES (?, 'IMPORT', 'PENDING', ?, ?, ?, NULL, NULL, 0)
            """,
            (
                job_id,
                request.knowledge_base_id,
                json.dumps(payload, ensure_ascii=False),
                datetime.now(UTC).isoformat(),
            ),
        )
        return self.get(job_id)

    def claim_next(self) -> Job | None:
        with self._database.transaction():
            row = self._database.execute(
                "SELECT id FROM jobs WHERE status = 'PENDING' ORDER BY created_at, id LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            job_id = str(row["id"])
            self._database.execute(
                "UPDATE jobs SET status = 'RUNNING', started_at = ? WHERE id = ?",
                (datetime.now(UTC).isoformat(), job_id),
            )
        return self.get(job_id)

    def recover_interrupted(self) -> int:
        items = self._database.execute(
            "UPDATE job_items SET status = 'PENDING', started_at = NULL WHERE status = 'RUNNING'"
        )
        del items
        cursor = self._database.execute(
            "UPDATE jobs SET status = 'PENDING', started_at = NULL WHERE status = 'RUNNING'"
        )
        return cursor.rowcount

    def add_items(self, job_id: str, paths: tuple[Path, ...]) -> None:
        for path in paths:
            resolved = path.resolve()
            self._database.execute(
                """
                INSERT OR IGNORE INTO job_items(
                    id, job_id, source_path, normalized_path, status,
                    error_code, error_message, started_at, finished_at
                ) VALUES (?, ?, ?, ?, 'PENDING', NULL, NULL, NULL, NULL)
                """,
                (str(uuid4()), job_id, str(resolved), str(resolved).casefold()),
            )

    def mark_item_running(self, item_id: str) -> None:
        self._database.execute(
            "UPDATE job_items SET status = 'RUNNING', started_at = ? WHERE id = ?",
            (datetime.now(UTC).isoformat(), item_id),
        )

    def finish_item(
        self,
        item_id: str,
        status: Literal["SUCCEEDED", "UNCHANGED", "FAILED", "CANCELLED"],
        *,
        error_code: ErrorCode | None = None,
        error_message: str | None = None,
    ) -> None:
        self._database.execute(
            """
            UPDATE job_items
            SET status = ?, error_code = ?, error_message = ?, finished_at = ?
            WHERE id = ?
            """,
            (
                status,
                None if error_code is None else error_code.value,
                error_message,
                datetime.now(UTC).isoformat(),
                item_id,
            ),
        )

    def complete(self, job_id: str) -> Job:
        failed = self._database.execute(
            "SELECT COUNT(*) AS count FROM job_items WHERE job_id = ? AND status = 'FAILED'",
            (job_id,),
        ).fetchone()
        assert failed is not None  # COUNT(*) 恒返回一行
        status = "COMPLETED_WITH_ERRORS" if int(failed["count"]) else "COMPLETED"
        self._database.execute(
            "UPDATE jobs SET status = ?, finished_at = ? WHERE id = ?",
            (status, datetime.now(UTC).isoformat(), job_id),
        )
        return self.get(job_id)

    def get(self, job_id: str) -> Job:
        row = self._database.execute(
            """
            SELECT j.*,
                COUNT(i.id) AS total_items,
                SUM(CASE WHEN i.status IN ('SUCCEEDED', 'UNCHANGED') THEN 1 ELSE 0 END)
                    AS succeeded_items,
                SUM(CASE WHEN i.status = 'FAILED' THEN 1 ELSE 0 END) AS failed_items
            FROM jobs AS j
            LEFT JOIN job_items AS i ON i.job_id = j.id
            WHERE j.id = ?
            GROUP BY j.id
            """,
            (job_id,),
        ).fetchone()
        if row is None:
            raise KeyError(job_id)
        request = ImportRequest.model_validate(json.loads(str(row["payload_json"])))
        return Job(
            id=str(row["id"]),
            knowledge_base_id=str(row["knowledge_base_id"]),
            status=cast(JobStatus, str(row["status"])),
            request=request,
            total_items=int(row["total_items"] or 0),
            succeeded_items=int(row["succeeded_items"] or 0),
            failed_items=int(row["failed_items"] or 0),
        )

    def list_jobs(self, *, page: int = 1, page_size: int = 20) -> JobPage:
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("invalid pagination")
        total_row = self._database.execute("SELECT COUNT(*) AS count FROM jobs").fetchone()
        assert total_row is not None  # COUNT(*) 恒返回一行
        rows = self._database.execute(
            """
            SELECT id FROM jobs
            ORDER BY created_at DESC, id
            LIMIT ? OFFSET ?
            """,
            (page_size, (page - 1) * page_size),
        )
        return JobPage(
            items=tuple(self.get(str(row["id"])) for row in rows),
            total=int(total_row["count"]),
            page=page,
            page_size=page_size,
        )

    def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job.status == "PENDING":
            now = datetime.now(UTC).isoformat()
            self._database.execute(
                """
                UPDATE jobs
                SET status = 'CANCELLED', cancel_requested = 1, finished_at = ?
                WHERE id = ?
                """,
                (now, job_id),
            )
            self._database.execute(
                """
                UPDATE job_items
                SET status = 'CANCELLED', finished_at = ?
                WHERE job_id = ? AND status = 'PENDING'
                """,
                (now, job_id),
            )
        elif job.status == "RUNNING":
            self._database.execute(
                "UPDATE jobs SET cancel_requested = 1 WHERE id = ?",
                (job_id,),
            )
        return self.get(job_id)

    def list_items(self, job_id: str) -> list[JobItem]:
        rows = self._database.execute(
            "SELECT * FROM job_items WHERE job_id = ? ORDER BY normalized_path",
            (job_id,),
        )
        return [
            JobItem(
                id=str(row["id"]),
                job_id=str(row["job_id"]),
                source_path=Path(str(row["source_path"])),
                status=cast(ItemStatus, str(row["status"])),
                error_code=(
                    None if row["error_code"] is None else ErrorCode(str(row["error_code"]))
                ),
                error_message=(
                    None if row["error_message"] is None else str(row["error_message"])
                ),
            )
            for row in rows
        ]
