from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, create_app
from mkb_core.service.catalog import Catalog
from mkb_core.service.conversations import ConversationService
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.jobs import JobService

_INSTALL_TOKEN = "test-token-0123456789abcdef"


@pytest.fixture
def frontend(tmp_path: Path) -> Path:
    root = tmp_path / "web"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text(
        "<html><body><div id='root'></div>"
        "<script src='/assets/app.js'></script></body></html>",
        encoding="utf-8",
    )
    (root / "assets" / "app.js").write_text("console.log('mkb')", encoding="utf-8")
    return root


def _client(frontend: Path, **overrides: object) -> TestClient:
    database = ApplicationDatabase.open(
        frontend.parent / "mkb.db", frontend.parent / "backups"
    )
    services = ApiServices(
        catalog=Catalog(database),
        jobs=JobService(database),
        search=None,  # type: ignore[arg-type]
        ask=None,  # type: ignore[arg-type]
        conversations=ConversationService(database),
        sources=None,  # type: ignore[arg-type]
    )
    application = create_app(
        services,
        install_token=_INSTALL_TOKEN,
        frontend_dir=frontend,
        **overrides,  # type: ignore[arg-type]
    )
    return TestClient(application)


def test_webapp_served_without_token_requirement(frontend: Path) -> None:
    client = _client(frontend)
    index = client.get("/")
    assert index.status_code == 200
    assert "text/html" in index.headers["content-type"]
    assert "id='root'" in index.text

    asset = client.get("/assets/app.js")
    assert asset.status_code == 200
    assert "javascript" in asset.headers["content-type"]

    # API routes keep requiring the install token.
    assert client.get("/v1/knowledge-bases").status_code == 401


def test_pick_folder_returns_picker_result(frontend: Path) -> None:
    client = _client(frontend, folder_picker=lambda: "D:\\资料库")

    response = client.post(
        "/v1/system/pick-folder",
        headers={"Authorization": f"Bearer {_INSTALL_TOKEN}"},
    )
    assert response.status_code == 200
    assert response.json()["data"] == {"path": "D:\\资料库"}

    cancelled = _client(frontend, folder_picker=lambda: None)
    empty = cancelled.post(
        "/v1/system/pick-folder",
        headers={"Authorization": f"Bearer {_INSTALL_TOKEN}"},
    )
    assert empty.status_code == 200
    assert empty.json()["data"] == {"path": None}

    denied = client.post("/v1/system/pick-folder")
    assert denied.status_code == 401
