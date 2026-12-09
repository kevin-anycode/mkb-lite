import time
from pathlib import Path

from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, create_app
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.conversations import ConversationService
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.file_index import FileIndexService
from mkb_core.service.importer import ImportWorker
from mkb_core.service.jobs import ImportRequest, JobService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService

_HEADERS = {"Authorization": "Bearer secret"}


def _client(tmp_path: Path, *, with_index: bool) -> tuple[TestClient, ApplicationDatabase]:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    indexes = tmp_path / "indexes"
    sources = SourceService(catalog, indexes)
    services = ApiServices(
        catalog=catalog,
        jobs=JobService(database),
        search=SearchService(indexes, HashEmbeddingProvider()),
        ask=None,  # type: ignore[arg-type]
        conversations=ConversationService(database),
        sources=sources,
        file_index=FileIndexService(database) if with_index else None,
    )
    client = TestClient(create_app(services, install_token="secret"))
    return client, database


def _wait_for_total(
    client: TestClient,
    expected: int,
    *,
    seconds: float = 5.0,
) -> dict[str, object]:
    """添加目录后刷新在后台线程执行，轮询直到索引数量到位。"""
    deadline = time.monotonic() + seconds
    payload: dict[str, object] = {}
    while time.monotonic() < deadline:
        response = client.get("/v1/file-index", headers=_HEADERS)
        payload = response.json()["data"]
        if int(payload["total_files"]) == expected and payload["scanning"] is False:
            return payload
        time.sleep(0.05)
    raise AssertionError(f"file index did not reach {expected} files: {payload}")


def test_file_index_requires_authorization(tmp_path: Path) -> None:
    client, database = _client(tmp_path, with_index=True)
    try:
        assert client.get("/v1/file-index").status_code == 401
        assert client.post("/v1/file-index/rescan").status_code == 401
        assert client.get("/v1/file-search?q=x").status_code == 401
    finally:
        database.close()


def test_file_index_unavailable_returns_503(tmp_path: Path) -> None:
    client, database = _client(tmp_path, with_index=False)
    try:
        assert client.get("/v1/file-index", headers=_HEADERS).status_code == 503
        assert client.get("/v1/file-search?q=x", headers=_HEADERS).status_code == 503
        assert (
            client.post("/v1/file-index/open", headers=_HEADERS, json={"path": "x"}).status_code
            == 503
        )
    finally:
        database.close()


def test_root_lifecycle_and_search_flow(tmp_path: Path) -> None:
    client, database = _client(tmp_path, with_index=True)
    try:
        folder = tmp_path / "docs"
        folder.mkdir()
        (folder / "合同2024.txt").write_text("hello", encoding="utf-8")

        missing = client.post(
            "/v1/file-index/roots", headers=_HEADERS, json={"path": str(tmp_path / "ghost")}
        )
        assert missing.status_code == 404

        created = client.post(
            "/v1/file-index/roots", headers=_HEADERS, json={"path": str(folder)}
        )
        assert created.status_code == 201
        root_id = created.json()["data"]["id"]
        again = client.post(
            "/v1/file-index/roots", headers=_HEADERS, json={"path": str(folder)}
        )
        assert again.status_code == 201
        assert again.json()["data"]["id"] == root_id

        payload = _wait_for_total(client, 1)
        assert len(payload["roots"]) == 1  # type: ignore[arg-type]
        assert payload["roots"][0]["id"] == root_id  # type: ignore[index]

        rescan = client.post("/v1/file-index/rescan", headers=_HEADERS)
        assert rescan.status_code == 202
        assert rescan.json()["data"]["total_files"] == 1

        hits = client.get("/v1/file-search", headers=_HEADERS, params={"q": "ht"})
        assert hits.status_code == 200
        items = hits.json()["data"]["items"]
        assert len(items) == 1
        assert items[0]["name"] == "合同2024.txt"
        assert items[0]["match_kind"] == "initials"
        assert items[0]["already_imported"] is False

        removed = client.delete(f"/v1/file-index/roots/{root_id}", headers=_HEADERS)
        assert removed.status_code == 204
        gone = client.get("/v1/file-search", headers=_HEADERS, params={"q": "ht"})
        assert gone.json()["data"]["items"] == []
        unknown = client.delete("/v1/file-index/roots/none", headers=_HEADERS)
        assert unknown.status_code == 404
    finally:
        database.close()


def test_file_search_marks_imported_documents(tmp_path: Path) -> None:
    client, database = _client(tmp_path, with_index=True)
    try:
        folder = tmp_path / "docs"
        folder.mkdir()
        source = folder / "合同.txt"
        source.write_text("合同金额一万元。", encoding="utf-8")
        client.post("/v1/file-index/roots", headers=_HEADERS, json={"path": str(folder)})
        _wait_for_total(client, 1)

        catalog = Catalog(database)
        knowledge_base = catalog.create_knowledge_base("资料", "blue")
        job = JobService(database).enqueue_import(
            ImportRequest(
                knowledge_base_id=knowledge_base.id,
                paths=(source,),
                recursive=False,
                managed_copy=False,
            )
        )
        worker = ImportWorker(
            JobService(database),
            catalog,
            tmp_path / "indexes",
            HashEmbeddingProvider(),
            tmp_path / "uploads",
        )
        while worker.run_next() is not None:
            pass
        assert job.id

        hits = client.get("/v1/file-search", headers=_HEADERS, params={"q": "合同"})
        items = hits.json()["data"]["items"]
        assert items and items[0]["already_imported"] is True
    finally:
        database.close()


def test_open_local_file_rejects_missing(tmp_path: Path) -> None:
    client, database = _client(tmp_path, with_index=True)
    try:
        missing = client.post(
            "/v1/file-index/open", headers=_HEADERS, json={"path": str(tmp_path / "ghost.txt")}
        )
        assert missing.status_code == 404
    finally:
        database.close()
