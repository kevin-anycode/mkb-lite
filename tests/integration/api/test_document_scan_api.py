"""本机文档后台扫描 API：202 启动 → 轮询完成 → 409/取消/503/401。"""

import threading
import time
from pathlib import Path

from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, create_app
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.document_scan import DocumentScanService
from mkb_core.service.jobs import JobService
from mkb_core.service.scan import ScanResult
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService

HEADERS = {"Authorization": "Bearer local-secret"}


def _build(tmp_path: Path, service: DocumentScanService | None):
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    services = ApiServices(
        catalog=Catalog(database),
        jobs=JobService(database),
        search=SearchService(tmp_path / "indexes", HashEmbeddingProvider()),
        ask=None,  # type: ignore[arg-type]
        conversations=None,  # type: ignore[arg-type]
        sources=SourceService(Catalog(database), tmp_path / "indexes"),
        document_scan=service,
    )
    return database, TestClient(create_app(services, install_token="local-secret"))


def _wait(client: TestClient, state: str, *, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    payload: dict = {}
    while time.monotonic() < deadline:
        payload = client.get("/v1/system/document-scan", headers=HEADERS).json()["data"]
        if payload["state"] == state:
            return payload
        time.sleep(0.02)
    raise AssertionError(f"未在 {timeout}s 内到达 {state}，当前 {payload.get('state')}")


def test_background_scan_full_flow(tmp_path: Path) -> None:
    root = tmp_path / "资料"
    root.mkdir()
    (root / "合同.pdf").write_bytes(b"pdf")
    (root / "周报.docx").write_bytes(b"docx")
    (root / "~$合同.pdf").write_bytes(b"lock")

    database, client = _build(tmp_path, DocumentScanService())
    try:
        assert client.get("/v1/system/document-scan").status_code == 401
        assert (
            client.post("/v1/system/document-scan/start", json={"roots": []}).status_code
            == 401
        )

        initial = client.get("/v1/system/document-scan", headers=HEADERS).json()["data"]
        assert initial["state"] == "IDLE"

        started = client.post(
            "/v1/system/document-scan/start",
            json={"roots": [str(root)]},
            headers=HEADERS,
        )
        assert started.status_code == 202
        assert started.json()["data"]["state"] in {"SCANNING", "COMPLETED"}

        done = _wait(client, "COMPLETED")
        assert done["run_id"]
        names = {Path(item["path"]).name for item in done["result"]["items"]}
        assert "合同.pdf" in names
        assert "周报.docx" in names
        assert "~$合同.pdf" not in names
        assert done["result"]["skipped_files"] >= 1
        assert done["kept_files"] == len(done["result"]["items"])
        assert done["finished_at"]
    finally:
        database.close()


def test_scan_conflict_and_cancel(tmp_path: Path) -> None:
    gate = threading.Event()

    def scanner(roots, *, max_results, on_progress, should_stop):
        on_progress(42, 0)
        gate.wait(10)
        return ScanResult(roots=(), items=())

    service = DocumentScanService(scanner)
    database, client = _build(tmp_path, service)
    try:
        first = client.post(
            "/v1/system/document-scan/start", json={"roots": []}, headers=HEADERS
        )
        assert first.status_code == 202

        conflict = client.post(
            "/v1/system/document-scan/start", json={"roots": []}, headers=HEADERS
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "DOCUMENT_SCAN_ALREADY_RUNNING"

        progress = _wait_progress(client, scanned=42)
        assert progress["scanned_files"] == 42
        assert progress["state"] == "SCANNING"

        cancelled = client.post(
            "/v1/system/document-scan/cancel", headers=HEADERS
        )
        assert cancelled.status_code == 200
        gate.set()
        done = _wait(client, "CANCELLED")
        assert done["result"] is None
    finally:
        gate.set()
        database.close()


def test_scan_unavailable_returns_503(tmp_path: Path) -> None:
    database, client = _build(tmp_path, None)
    try:
        assert (
            client.get("/v1/system/document-scan", headers=HEADERS).status_code == 503
        )
        assert (
            client.post(
                "/v1/system/document-scan/start", json={"roots": []}, headers=HEADERS
            ).status_code
            == 503
        )
    finally:
        database.close()


def _wait_progress(client: TestClient, *, scanned: int, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    payload: dict = {}
    while time.monotonic() < deadline:
        payload = client.get("/v1/system/document-scan", headers=HEADERS).json()["data"]
        if payload["scanned_files"] >= scanned:
            return payload
        time.sleep(0.02)
    raise AssertionError(f"未在 {timeout}s 内看到进度 {scanned}")
