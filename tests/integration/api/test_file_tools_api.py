from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from reportlab.pdfgen import canvas

from mkb_core.api.app import ApiServices, create_app
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.conversations import ConversationService
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.file_tools import FileToolsService
from mkb_core.service.jobs import JobService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService

_HEADERS = {"Authorization": "Bearer secret"}


def _client(tmp_path: Path) -> tuple[TestClient, ApplicationDatabase]:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    indexes = tmp_path / "indexes"
    services = ApiServices(
        catalog=catalog,
        jobs=JobService(database),
        search=SearchService(indexes, HashEmbeddingProvider()),
        ask=None,  # type: ignore[arg-type]
        conversations=ConversationService(database),
        sources=SourceService(catalog, indexes),
        file_tools=FileToolsService(database, tmp_path),
    )
    return TestClient(create_app(services, install_token="secret")), database


def _text_pdf(path: Path, text: str) -> Path:
    document = canvas.Canvas(str(path))
    document.drawString(72, 720, text)
    document.save()
    return path


def test_scan_correct_reads_text_pdf_and_applies_rules(tmp_path: Path) -> None:
    client, database = _client(tmp_path)
    try:
        source = _text_pdf(tmp_path / "scan.pdf", "ACME report 2026")

        response = client.post(
            "/v1/tools/scan-correct",
            headers=_HEADERS,
            json={
                "path": str(source),
                "output_name": "纠正结果",
                "extra_rules": [{"wrong": "ACME", "right": "ACME Ltd"}],
            },
        )

        assert response.status_code == 200
        data = response.json()["data"]
        assert data["source_kind"] == "pdf"
        assert data["page_count"] == 1
        assert "ACME Ltd report" in data["correction"]["corrected_text"]
        assert data["correction"]["stats"]["changed_lines"] == 1

        output = Path(data["job"]["output_path"])
        assert output.is_file()
        assert "ACME Ltd report" in output.read_text(encoding="utf-8")
        assert source.read_text(encoding="utf-8", errors="ignore").startswith("%PDF")
    finally:
        database.close()


def test_batch_rename_preview_apply_and_undo(tmp_path: Path) -> None:
    client, database = _client(tmp_path)
    try:
        first = tmp_path / "one.txt"
        second = tmp_path / "two.txt"
        first.write_text("1", encoding="utf-8")
        second.write_text("2", encoding="utf-8")
        rule = {
            "prefix": "归档_",
            "numbering": True,
            "number_digits": 2,
        }

        unauthorized = client.post(
            "/v1/tools/batch-rename/preview",
            json={"paths": [str(first)], "rule": rule},
        )
        assert unauthorized.status_code == 401

        preview = client.post(
            "/v1/tools/batch-rename/preview",
            headers=_HEADERS,
            json={"paths": [str(first), str(second)], "rule": rule},
        )
        assert preview.status_code == 200
        names = [item["new_name"] for item in preview.json()["data"]["items"]]
        assert names == ["归档_one_01.txt", "归档_two_02.txt"]

        applied = client.post(
            "/v1/tools/batch-rename/apply",
            headers=_HEADERS,
            json={"paths": [str(first), str(second)], "rule": rule},
        )
        assert applied.status_code == 200
        result = applied.json()["data"]
        assert result["renamed_count"] == 2
        assert (tmp_path / "归档_one_01.txt").is_file()

        undo = client.post(
            f"/v1/tools/batch-rename/undo/{result['rename_id']}",
            headers=_HEADERS,
        )
        assert undo.status_code == 200
        assert undo.json()["data"]["restored_count"] == 2
        assert first.is_file()
        assert second.is_file()

        missing = client.post(
            "/v1/tools/batch-rename/undo/not-a-real-id", headers=_HEADERS
        )
        assert missing.status_code == 400
        assert missing.json()["error"]["code"] == "FILE_TOOL_INVALID_INPUT"
    finally:
        database.close()


def test_batch_rename_operations_endpoint_lists_history(tmp_path: Path) -> None:
    client, database = _client(tmp_path)
    try:
        first = tmp_path / "one.txt"
        first.write_text("1", encoding="utf-8")
        rule = {"prefix": "归档_"}

        unauthorized = client.get("/v1/tools/batch-rename/operations")
        assert unauthorized.status_code == 401

        applied = client.post(
            "/v1/tools/batch-rename/apply",
            headers=_HEADERS,
            json={"paths": [str(first)], "rule": rule},
        ).json()["data"]

        listed = client.get(
            "/v1/tools/batch-rename/operations?limit=5", headers=_HEADERS
        )
        assert listed.status_code == 200
        items = listed.json()["data"]["items"]
        assert len(items) == 1
        assert items[0]["id"] == applied["rename_id"]
        assert items[0]["file_count"] == 1
        assert items[0]["names"] == ["归档_one.txt"]
        assert items[0]["undone"] is False

        client.post(
            f"/v1/tools/batch-rename/undo/{applied['rename_id']}", headers=_HEADERS
        )
        items = client.get(
            "/v1/tools/batch-rename/operations", headers=_HEADERS
        ).json()["data"]["items"]
        assert items[0]["undone"] is True
    finally:
        database.close()
