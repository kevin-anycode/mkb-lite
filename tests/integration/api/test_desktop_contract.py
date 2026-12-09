from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, create_app
from mkb_core.domain.models import SourceDocument
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.conversations import ConversationService
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.jobs import ImportRequest, JobService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService


class UnusedAskService:
    pass


@pytest.fixture
def desktop_api(
    tmp_path: Path,
) -> tuple[TestClient, ApplicationDatabase, Catalog, JobService, ConversationService, Path]:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    jobs = JobService(database)
    conversations = ConversationService(database)
    services = ApiServices(
        catalog=catalog,
        jobs=jobs,
        search=SearchService(tmp_path / "indexes", HashEmbeddingProvider()),
        ask=UnusedAskService(),
        conversations=conversations,
        sources=SourceService(catalog, tmp_path / "indexes"),
    )
    client = TestClient(create_app(services, install_token="desktop-token"))
    yield client, database, catalog, jobs, conversations, tmp_path
    database.close()


def auth() -> dict[str, str]:
    return {"Authorization": "Bearer desktop-token"}


def test_rename_list_documents_and_delete_knowledge_base(
    desktop_api: tuple[
        TestClient,
        ApplicationDatabase,
        Catalog,
        JobService,
        ConversationService,
        Path,
    ],
) -> None:
    client, _, catalog, _, _, tmp_path = desktop_api
    knowledge_base = catalog.create_knowledge_base("旧名称", "blue")
    source = tmp_path / "私人目录" / "合同.txt"
    source.parent.mkdir()
    source.write_text("合同", encoding="utf-8")
    stat = source.stat()
    document = catalog.upsert_document(
        knowledge_base.id,
        SourceDocument(
            id="document-1",
            path=source,
            content_hash="abc",
            size_bytes=stat.st_size,
            modified_ns=stat.st_mtime_ns,
            media_type="text/plain",
        ),
    )

    renamed = client.patch(
        f"/v1/knowledge-bases/{knowledge_base.id}",
        headers=auth(),
        json={"name": "合同资料"},
    )
    listed = client.get(
        f"/v1/knowledge-bases/{knowledge_base.id}/documents?page=1&page_size=20",
        headers=auth(),
    )

    assert renamed.status_code == 200
    assert renamed.json()["data"]["name"] == "合同资料"
    assert listed.json()["data"]["items"][0]["filename"] == "合同.txt"
    assert listed.json()["data"]["items"][0]["id"] == document.id
    assert str(tmp_path) not in listed.text

    deleted = client.delete(f"/v1/knowledge-bases/{knowledge_base.id}", headers=auth())
    assert deleted.status_code == 204
    assert catalog.list_knowledge_bases() == []


def test_jobs_can_be_listed_and_pending_job_cancelled_without_leaking_paths(
    desktop_api: tuple[
        TestClient,
        ApplicationDatabase,
        Catalog,
        JobService,
        ConversationService,
        Path,
    ],
) -> None:
    client, _, catalog, jobs, _, tmp_path = desktop_api
    knowledge_base = catalog.create_knowledge_base("工作", "blue")
    job = jobs.enqueue_import(
        ImportRequest(
            knowledge_base_id=knowledge_base.id,
            paths=(tmp_path / "private.txt",),
        )
    )

    listed = client.get("/v1/jobs?page=1&page_size=20", headers=auth())
    cancelled = client.post(f"/v1/jobs/{job.id}/cancel", headers=auth())

    assert listed.json()["data"]["items"][0]["id"] == job.id
    assert str(tmp_path) not in listed.text
    assert cancelled.json()["data"]["status"] == "CANCELLED"
    assert jobs.get(job.id).status == "CANCELLED"


def test_conversations_are_listed_by_recent_activity(
    desktop_api: tuple[
        TestClient,
        ApplicationDatabase,
        Catalog,
        JobService,
        ConversationService,
        Path,
    ],
) -> None:
    client, _, _, _, conversations, _ = desktop_api
    older = conversations.create(("kb-1",), "旧会话")
    newer = conversations.create(("kb-1",), "新会话")
    conversations.add_message(newer.id, "user", "问题", "COMPLETED")

    response = client.get("/v1/conversations?page=1&page_size=20", headers=auth())

    assert [item["id"] for item in response.json()["data"]["items"]] == [
        newer.id,
        older.id,
    ]


def test_reveal_path_is_authenticated_and_separate_from_document_payloads(
    desktop_api: tuple[
        TestClient,
        ApplicationDatabase,
        Catalog,
        JobService,
        ConversationService,
        Path,
    ],
) -> None:
    client, _, catalog, _, _, tmp_path = desktop_api
    knowledge_base = catalog.create_knowledge_base("工作", "blue")
    source = tmp_path / "合同.txt"
    source.write_text("合同", encoding="utf-8")
    stat = source.stat()
    catalog.upsert_document(
        knowledge_base.id,
        SourceDocument(
            id="document-1",
            path=source,
            content_hash="abc",
            size_bytes=stat.st_size,
            modified_ns=stat.st_mtime_ns,
            media_type="text/plain",
        ),
    )

    denied = client.get("/v1/sources/document-1/path")
    revealed = client.get("/v1/sources/document-1/path", headers=auth())

    assert denied.status_code == 401
    assert revealed.json()["data"]["path"] == str(source.resolve())
