import json
import time
from pathlib import Path

from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, create_app
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.generation.answer import AnswerService
from mkb_core.runtime.service_host import ImportWorkerLoop
from mkb_core.service.ask import AskService
from mkb_core.service.catalog import Catalog
from mkb_core.service.conversations import ConversationService
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.importer import ImportWorker
from mkb_core.service.jobs import JobService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService


class GroundedClient:
    def complete(self, system: str, user: str, timeout_s: float) -> str:
        del system, timeout_s
        evidence = json.loads(user)["evidence"]
        return json.dumps(
            {
                "answer": "合同编号是 HT-2026-099，延期交付违约金为 5%。",
                "citations": [evidence[0]["chunk_id"]],
            },
            ensure_ascii=False,
        )


def test_complete_local_knowledge_journey_survives_restart(tmp_path: Path) -> None:
    database_path = tmp_path / "database" / "mkb.db"
    backups = tmp_path / "backups"
    indexes = tmp_path / "indexes"
    database = ApplicationDatabase.open(database_path, backups)
    catalog = Catalog(database)
    jobs = JobService(database)
    embedding = HashEmbeddingProvider()
    conversations = ConversationService(database)
    search = SearchService(indexes, embedding)
    services = ApiServices(
        catalog=catalog,
        jobs=jobs,
        search=search,
        ask=AskService(conversations, search, AnswerService(GroundedClient())),
        conversations=conversations,
        sources=SourceService(catalog, indexes),
    )
    client = TestClient(create_app(services, install_token="e2e-token"))
    headers = {"Authorization": "Bearer e2e-token"}
    worker = ImportWorkerLoop(
        ImportWorker(jobs, catalog, indexes, embedding),
        poll_seconds=0.01,
    )
    source_directory = tmp_path / "资料"
    source_directory.mkdir()
    (source_directory / "合同.txt").write_text(
        "合同编号 HT-2026-099，延期交付违约金为 5%。",
        encoding="utf-8",
    )
    try:
        created = client.post(
            "/v1/knowledge-bases",
            headers=headers,
            json={"name": "合同资料", "color": "blue"},
        ).json()["data"]
        worker.start()
        job = client.post(
            "/v1/imports",
            headers=headers,
            json={
                "knowledge_base_id": created["id"],
                "paths": [str(source_directory)],
                "recursive": True,
            },
        ).json()["data"]
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            current = client.get(f"/v1/jobs/{job['id']}", headers=headers).json()["data"]
            if current["status"] == "COMPLETED":
                break
            time.sleep(0.02)
        assert current["status"] == "COMPLETED"

        results = client.post(
            "/v1/search",
            headers=headers,
            json={"query": "HT-2026-099", "knowledge_base_ids": [created["id"]]},
        ).json()["data"]
        assert results["items"][0]["filename"] == "合同.txt"

        answer = client.post(
            "/v1/ask",
            headers=headers,
            json={"question": "HT-2026-099", "knowledge_base_ids": [created["id"]]},
        ).json()["data"]
        assert answer["status"] == "COMPLETED"
        assert answer["citations"]

        citation = answer["citations"][0]
        source = client.get(
            f"/v1/sources/{citation['document_id']}/{citation['chunk_id']}",
            headers=headers,
        ).json()["data"]
        assert "违约金为 5%" in source["text"]
    finally:
        worker.stop()
        database.close()

    reopened = ApplicationDatabase.open(database_path, backups)
    try:
        assert Catalog(reopened).list_knowledge_bases()[0].name == "合同资料"
        assert ConversationService(reopened).list_messages(answer["conversation_id"])[-1].citations
    finally:
        reopened.close()
