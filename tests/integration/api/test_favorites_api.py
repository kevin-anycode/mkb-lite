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


def test_answer_favorite_is_deduplicated_searchable_and_keeps_snapshot(tmp_path: Path) -> None:
    from mkb_core.service.favorites import FavoriteService

    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    conversations = ConversationService(database)
    conversation = conversations.create((), "合同期限")
    answer = conversations.add_message(conversation.id, "assistant", "期限为两年。", "COMPLETED")
    catalog = Catalog(database)
    services = ApiServices(
        catalog=catalog,
        jobs=JobService(database),
        search=SearchService(tmp_path / "indexes", HashEmbeddingProvider()),
        ask=None,  # type: ignore[arg-type]
        conversations=conversations,
        sources=SourceService(catalog, tmp_path / "indexes"),
        favorites=FavoriteService(database),
    )
    client = TestClient(create_app(services, install_token="local-secret"))
    headers = {"Authorization": "Bearer local-secret"}
    try:
        assert client.get("/v1/favorites").status_code == 401
        first = client.post(
            "/v1/favorites", headers=headers,
            json={"kind": "answer", "target_id": answer.id},
        )
        second = client.post(
            "/v1/favorites", headers=headers,
            json={"kind": "answer", "target_id": answer.id},
        )
        assert first.status_code == 201
        assert first.json()["data"]["id"] == second.json()["data"]["id"]
        assert first.json()["data"]["content"] == "期限为两年。"
        lookup = client.get(
            f"/v1/favorites/lookup?kind=answer&target_id={answer.id}", headers=headers
        )
        assert lookup.json()["data"]["id"] == first.json()["data"]["id"]

        conversations.delete_conversation(conversation.id)
        listed = client.get("/v1/favorites?q=两年", headers=headers)
        assert listed.status_code == 200
        assert listed.json()["data"]["total"] == 1
        assert listed.json()["data"]["items"][0]["content"] == "期限为两年。"

        favorite_id = first.json()["data"]["id"]
        assert client.delete(f"/v1/favorites/{favorite_id}", headers=headers).status_code == 204
        assert client.get("/v1/favorites", headers=headers).json()["data"]["total"] == 0
    finally:
        database.close()
