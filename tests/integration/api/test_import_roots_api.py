from pathlib import Path

from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, create_app
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.conversations import ConversationService
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.jobs import JobService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService
from mkb_core.service.watcher import DirectoryWatcher


def test_directory_import_registers_persistent_root_and_can_stop_watching(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    kb = catalog.create_knowledge_base("资料", "blue")
    jobs = JobService(database)
    indexes = tmp_path / "indexes"
    sources = SourceService(catalog, indexes)
    watcher = DirectoryWatcher(database, jobs, catalog, sources)
    services = ApiServices(
        catalog=catalog, jobs=jobs,
        search=SearchService(indexes, HashEmbeddingProvider()),
        ask=None,  # type: ignore[arg-type]
        conversations=ConversationService(database), sources=sources, watcher=watcher,
    )
    client = TestClient(create_app(services, install_token="secret"))
    headers = {"Authorization": "Bearer secret"}
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "note.txt").write_text("hello", encoding="utf-8")
    try:
        created = client.post(
            "/v1/imports", headers=headers,
            json={"knowledge_base_id": kb.id, "paths": [str(folder)], "recursive": True},
        )
        assert created.status_code == 202
        assert created.json()["data"]["total_items"] == 0
        roots = client.get(f"/v1/import-roots?knowledge_base_id={kb.id}", headers=headers)
        assert roots.status_code == 200
        assert len(roots.json()["data"]) == 1
        root = roots.json()["data"][0]
        assert root["path"] == str(folder.resolve())
        assert client.delete(f"/v1/import-roots/{root['id']}", headers=headers).status_code == 204
        stopped = client.get(f"/v1/import-roots?knowledge_base_id={kb.id}", headers=headers)
        assert stopped.json()["data"] == []
    finally:
        database.close()
