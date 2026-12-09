from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.document_scan import DocumentScanService
from mkb_core.service.notifications import NotificationService
from mkb_core.service.scan import ScannedFile, ScanResult


def _open(tmp_path):
    return ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")


def _iso(seconds: int) -> str:
    return (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat()


def _insert_library(database, library_id: str = "kb-1", name: str = "工作资料") -> None:
    database.execute(
        """
        INSERT INTO knowledge_bases(
            id, name, normalized_name, color, created_at, updated_at
        ) VALUES (?, ?, ?, 'spruce', ?, ?)
        """,
        (library_id, name, name.casefold(), _iso(0), _iso(0)),
    )


def _insert_job(
    database,
    job_id: str,
    *,
    status: str,
    finished_seconds_ago: int,
    items: tuple[str, ...] = (),
) -> None:
    database.execute(
        """
        INSERT INTO jobs(
            id, kind, status, knowledge_base_id, payload_json, created_at,
            started_at, finished_at, cancel_requested
        ) VALUES (?, 'IMPORT', ?, 'kb-1', '{}', ?, ?, ?, 0)
        """,
        (
            job_id,
            status,
            _iso(finished_seconds_ago + 10),
            _iso(finished_seconds_ago + 5),
            _iso(finished_seconds_ago),
        ),
    )
    for index, item_status in enumerate(items):
        database.execute(
            """
            INSERT INTO job_items(
                id, job_id, source_path, normalized_path, status
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                f"{job_id}-item-{index}",
                job_id,
                f"C:\\资料\\文件{index}.pdf",
                f"c:\\资料\\文件{index}.pdf",
                item_status,
            ),
        )


def test_empty_database_has_no_notifications(tmp_path) -> None:
    database = _open(tmp_path)
    try:
        feed = NotificationService(database).list_notifications()
        assert feed.items == ()
        assert feed.generated_at
    finally:
        database.close()


def test_import_completion_is_aggregated(tmp_path) -> None:
    database = _open(tmp_path)
    try:
        _insert_library(database)
        _insert_job(
            database,
            "job-ok",
            status="COMPLETED",
            finished_seconds_ago=10,
            items=("SUCCEEDED", "UNCHANGED"),
        )
        _insert_job(
            database,
            "job-partial",
            status="COMPLETED_WITH_ERRORS",
            finished_seconds_ago=5,
            items=("SUCCEEDED", "FAILED"),
        )
        feed = NotificationService(database).list_notifications()

        assert [item.id for item in feed.items] == [
            "import:job-partial",
            "import:job-ok",
        ]
        partial, ok = feed.items
        assert partial.level == "warning"
        assert "成功 1 个，失败 1 个" in partial.message
        assert partial.target == "tasks"
        assert partial.ref_id == "job-partial"
        assert ok.level == "success"
        assert "成功处理 2 个文件" in ok.message
        assert "「工作资料」" in ok.message
    finally:
        database.close()


def test_cancelled_import_is_not_notified(tmp_path) -> None:
    database = _open(tmp_path)
    try:
        _insert_library(database)
        _insert_job(database, "job-cancelled", status="CANCELLED", finished_seconds_ago=1)
        assert NotificationService(database).list_notifications().items == ()
    finally:
        database.close()


def test_duplicate_scan_completion_reports_group_count(tmp_path) -> None:
    database = _open(tmp_path)
    try:
        finished = _iso(3)
        database.execute(
            """
            INSERT INTO duplicate_scan_runs(
                id, state, phase, roots_json, started_at, updated_at, finished_at
            ) VALUES ('run-1', 'COMPLETED', 'done', '[]', ?, ?, ?)
            """,
            (_iso(30), finished, finished),
        )
        for index in range(2):
            database.execute(
                """
                INSERT INTO duplicate_scan_groups(
                    id, run_id, kind, member_count, total_bytes, created_at
                ) VALUES (?, 'run-1', 'EXACT', 2, 100, ?)
                """,
                (f"group-{index}", finished),
            )
        feed = NotificationService(database).list_notifications()

        assert len(feed.items) == 1
        event = feed.items[0]
        assert event.id == "duplicate_scan:run-1"
        assert event.target == "duplicates"
        assert event.level == "success"
        assert "2 组" in event.message
    finally:
        database.close()


def test_document_scan_completion_uses_run_id(tmp_path) -> None:
    database = _open(tmp_path)
    try:
        scanner = lambda roots, **_: ScanResult(  # noqa: E731
            roots=(),
            items=(
                ScannedFile(path="C:\\资料\\合同.pdf", size_bytes=1, modified_ns=1),
                ScannedFile(path="C:\\资料\\周报.docx", size_bytes=1, modified_ns=1),
            ),
        )
        scan = DocumentScanService(scanner)
        service = NotificationService(database, document_scan=scan)
        scan.start(())

        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and scan.status().state != "COMPLETED":
            time.sleep(0.01)

        feed = service.list_notifications()
        assert len(feed.items) == 1
        event = feed.items[0]
        assert event.id == f"document_scan:{scan.status().run_id}"
        assert event.target == "libraries"
        assert "2 个可导入的文档" in event.message
    finally:
        database.close()


def test_model_installation_ready_and_failed(tmp_path) -> None:
    database = _open(tmp_path)
    try:
        service = NotificationService(database)
        database.execute(
            "UPDATE model_installation SET status = 'READY', updated_at = ? WHERE singleton_id = 1",
            (_iso(1),),
        )
        ready = service.list_notifications().items
        assert len(ready) == 1
        assert ready[0].kind == "model_installation"
        assert ready[0].level == "success"
        assert ready[0].target == "settings"

        database.execute(
            """
            UPDATE model_installation
            SET status = 'FAILED', error_message = '磁盘空间不足', updated_at = ?
            WHERE singleton_id = 1
            """,
            (_iso(0),),
        )
        failed = service.list_notifications().items
        assert len(failed) == 1
        assert failed[0].level == "error"
        assert "磁盘空间不足" in failed[0].message
    finally:
        database.close()


def test_limit_keeps_newest_events(tmp_path) -> None:
    database = _open(tmp_path)
    try:
        _insert_library(database)
        for index in range(5):
            _insert_job(
                database,
                f"job-{index}",
                status="COMPLETED",
                finished_seconds_ago=index,
                items=("SUCCEEDED",),
            )
        feed = NotificationService(database).list_notifications(limit=2)
        assert [item.id for item in feed.items] == ["import:job-0", "import:job-1"]
    finally:
        database.close()
