"""后台任务通知 API：401 / 空结果 / 导入完成事件 / 参数校验 / 503。"""

from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, create_app
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.jobs import JobService
from mkb_core.service.notifications import NotificationService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService

HEADERS = {"Authorization": "Bearer local-secret"}


def _build(tmp_path: Path, *, with_notifications: bool = True):
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    services = ApiServices(
        catalog=Catalog(database),
        jobs=JobService(database),
        search=SearchService(tmp_path / "indexes", HashEmbeddingProvider()),
        ask=None,  # type: ignore[arg-type]
        conversations=None,  # type: ignore[arg-type]
        sources=SourceService(Catalog(database), tmp_path / "indexes"),
        notifications=NotificationService(database) if with_notifications else None,
    )
    return database, TestClient(create_app(services, install_token="local-secret"))


def test_completed_import_shows_up_in_feed(tmp_path: Path) -> None:
    database, client = _build(tmp_path)
    try:
        assert client.get("/v1/system/notifications").status_code == 401
        assert (
            client.get("/v1/system/notifications", headers=HEADERS).json()["data"][
                "items"
            ]
            == []
        )

        now = datetime.now(UTC).isoformat()
        database.execute(
            """
            INSERT INTO knowledge_bases(
                id, name, normalized_name, color, created_at, updated_at
            ) VALUES ('kb-1', '工作资料', '工作资料', 'spruce', ?, ?)
            """,
            (now, now),
        )
        database.execute(
            """
            INSERT INTO jobs(
                id, kind, status, knowledge_base_id, payload_json, created_at,
                started_at, finished_at, cancel_requested
            ) VALUES ('job-1', 'IMPORT', 'COMPLETED', 'kb-1', '{}', ?, ?, ?, 0)
            """,
            (now, now, now),
        )
        database.execute(
            """
            INSERT INTO job_items(
                id, job_id, source_path, normalized_path, status
            ) VALUES ('item-1', 'job-1', 'C:\\资料\\合同.pdf',
                      'c:\\资料\\合同.pdf', 'SUCCEEDED')
            """
        )

        payload = client.get("/v1/system/notifications", headers=HEADERS).json()["data"]
        assert len(payload["items"]) == 1
        event = payload["items"][0]
        assert event["id"] == "import:job-1"
        assert event["kind"] == "import"
        assert event["level"] == "success"
        assert event["target"] == "tasks"
        assert "成功处理 1 个文件" in event["message"]
        assert payload["generated_at"]

        assert (
            client.get(
                "/v1/system/notifications?limit=0", headers=HEADERS
            ).status_code
            == 422
        )
    finally:
        database.close()


def test_notifications_unavailable_returns_503(tmp_path: Path) -> None:
    database, client = _build(tmp_path, with_notifications=False)
    try:
        assert (
            client.get("/v1/system/notifications", headers=HEADERS).status_code == 503
        )
    finally:
        database.close()
