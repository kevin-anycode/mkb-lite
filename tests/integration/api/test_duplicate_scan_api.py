"""重复文档扫描 API 集成测试：401/503/start→轮询 COMPLETED→groups/409/状态流。"""

import time
from pathlib import Path

from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, create_app
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.duplicate_scan import DuplicateScanService
from mkb_core.service.file_index import FileIndexService
from mkb_core.service.jobs import JobService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "duplicates"
HEADERS = {"Authorization": "Bearer local-secret"}


def _build(tmp_path: Path, *, with_scan: bool = True):
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    file_index = FileIndexService(database)
    file_index.add_root(FIXTURES)
    file_index.refresh()
    service = DuplicateScanService(database) if with_scan else None
    services = ApiServices(
        catalog=catalog,
        jobs=JobService(database),
        search=SearchService(tmp_path / "indexes", HashEmbeddingProvider()),
        ask=None,  # type: ignore[arg-type]
        conversations=None,  # type: ignore[arg-type]
        sources=SourceService(catalog, tmp_path / "indexes"),
        file_index=file_index,
        duplicate_scan=service,
    )
    client = TestClient(create_app(services, install_token="local-secret"))
    return database, client, service


def _wait_state(client: TestClient, state: str, *, timeout: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        payload = client.get("/v1/duplicate-scan", headers=HEADERS).json()["data"]
        if payload["state"] == state:
            return payload
        time.sleep(0.02)
    raise AssertionError(f"未在 {timeout}s 内到达 {state}，当前 {payload['state']}")


def test_duplicate_scan_api_full_flow(tmp_path: Path) -> None:
    database, client, _service = _build(tmp_path)
    try:
        # 未带 token 一律 401。
        assert client.get("/v1/duplicate-scan").status_code == 401
        assert (
            client.post("/v1/duplicate-scan/start", json={}).status_code == 401
        )
        assert client.get("/v1/duplicate-scan/groups").status_code == 401

        # 初始状态：IDLE，尚未有 run。
        initial = client.get("/v1/duplicate-scan", headers=HEADERS)
        assert initial.status_code == 200
        assert initial.json()["schema_version"] == 1
        assert initial.json()["data"]["state"] == "IDLE"

        # 尚未扫描过 → groups 404。
        empty = client.get("/v1/duplicate-scan/groups", headers=HEADERS)
        assert empty.status_code == 404
        assert empty.json()["error"]["code"] == "DUPLICATE_SCAN_NOT_FOUND"

        # roots 不在索引范围内 → 400。
        outside = tmp_path / "外部"
        outside.mkdir()
        invalid = client.post(
            "/v1/duplicate-scan/start", headers=HEADERS, json={"roots": [str(outside)]}
        )
        assert invalid.status_code == 400
        assert invalid.json()["error"]["code"] == "DUPLICATE_SCAN_INVALID_ROOT"

        # 启动扫描（默认全部索引范围）→ 202。
        started = client.post("/v1/duplicate-scan/start", headers=HEADERS, json={})
        assert started.status_code == 202
        assert started.json()["data"]["state"] == "SCANNING"

        finished = _wait_state(client, "COMPLETED")
        assert finished["phase"] == "done"
        assert finished["processed_files"] == finished["total_files"]

        # 结果：四类组齐全；kind 过滤与分页。
        page = client.get("/v1/duplicate-scan/groups", headers=HEADERS)
        assert page.status_code == 200
        data = page.json()["data"]
        assert data["run_state"] == "COMPLETED"
        assert data["total"] == 5
        kinds = {group["kind"] for group in data["items"]}
        assert kinds == {"NAME", "EXACT", "TEXT_SAME", "SIMILAR"}
        similar = next(group for group in data["items"] if group["kind"] == "SIMILAR")
        assert similar["similarity"] is not None and similar["similarity"] >= 0.85
        assert len(similar["members"]) == 2
        member = similar["members"][0]
        assert set(member) == {
            "path", "name", "parent_path", "extension", "size_bytes", "modified_ns",
        }

        filtered = client.get(
            "/v1/duplicate-scan/groups?kind=EXACT", headers=HEADERS
        )
        assert filtered.json()["data"]["total"] == 2

        paged = client.get(
            "/v1/duplicate-scan/groups?page=2&page_size=3", headers=HEADERS
        )
        assert paged.json()["data"]["page"] == 2
        assert len(paged.json()["data"]["items"]) == 2

        # 指定索引范围内的子目录：可正常扫描，单文件无重复组。
        subtree = client.post(
            "/v1/duplicate-scan/start",
            headers=HEADERS,
            json={"roots": [str(FIXTURES / "backup")]},
        )
        assert subtree.status_code == 202
        _wait_state(client, "COMPLETED")
        subtree_groups = client.get("/v1/duplicate-scan/groups", headers=HEADERS)
        assert subtree_groups.json()["data"]["total"] == 0
    finally:
        database.close()


def test_duplicate_scan_api_conflict_and_state_flow(tmp_path: Path) -> None:
    database, client, service = _build(tmp_path)
    try:
        assert service is not None
        paused = [False]

        def hook(phase: str, processed: int) -> None:
            if not paused[0]:
                paused[0] = True
                service.pause()

        service.progress_hook = hook
        started = client.post("/v1/duplicate-scan/start", headers=HEADERS, json={})
        assert started.status_code == 202
        paused_payload = _wait_state(client, "PAUSED")

        # 扫描进行中重复 start → 409。
        conflict = client.post("/v1/duplicate-scan/start", headers=HEADERS, json={})
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "DUPLICATE_SCAN_ALREADY_RUNNING"

        # resume 端点恢复 → 跑完。
        resumed = client.post("/v1/duplicate-scan/resume", headers=HEADERS)
        assert resumed.status_code == 200
        assert resumed.json()["data"]["state"] == "SCANNING"
        assert paused_payload["processed_files"] < paused_payload["total_files"]
        _wait_state(client, "COMPLETED")

        # 终态后 pause/resume → 400 INVALID_STATE。
        for action in ("pause", "resume"):
            response = client.post(f"/v1/duplicate-scan/{action}", headers=HEADERS)
            assert response.status_code == 400
            assert response.json()["error"]["code"] == "DUPLICATE_SCAN_INVALID_STATE"
    finally:
        service.progress_hook = None
        service._cancel_event.set()
        service._pause_event.clear()
        database.close()


def test_duplicate_scan_api_cancel_flow(tmp_path: Path) -> None:
    database, client, service = _build(tmp_path)
    try:
        assert service is not None
        cancelled = [False]

        def hook(phase: str, processed: int) -> None:
            if not cancelled[0]:
                cancelled[0] = True
                service.cancel()

        service.progress_hook = hook
        client.post("/v1/duplicate-scan/start", headers=HEADERS, json={})
        payload = _wait_state(client, "CANCELLED")
        assert payload["finished_at"] is not None
        # 取消保留部分结果：groups 可查且 run_state=CANCELLED。
        page = client.get("/v1/duplicate-scan/groups", headers=HEADERS)
        assert page.json()["data"]["run_state"] == "CANCELLED"
        # 终态后 cancel → 400。
        again = client.post("/v1/duplicate-scan/cancel", headers=HEADERS)
        assert again.status_code == 400
        assert again.json()["error"]["code"] == "DUPLICATE_SCAN_INVALID_STATE"
    finally:
        service.progress_hook = None
        service._cancel_event.set()
        service._pause_event.clear()
        database.close()


def test_duplicate_scan_unavailable_returns_503(tmp_path: Path) -> None:
    database, client, _service = _build(tmp_path, with_scan=False)
    try:
        assert (
            client.get("/v1/duplicate-scan", headers=HEADERS).status_code == 503
        )
        assert (
            client.post("/v1/duplicate-scan/start", headers=HEADERS, json={}).status_code
            == 503
        )
        for action in ("pause", "resume", "cancel"):
            response = client.post(f"/v1/duplicate-scan/{action}", headers=HEADERS)
            assert response.status_code == 503
            assert response.json()["error"]["code"] == "DUPLICATE_SCAN_UNAVAILABLE"
        groups = client.get("/v1/duplicate-scan/groups", headers=HEADERS)
        assert groups.status_code == 503
        assert groups.json()["error"]["code"] == "DUPLICATE_SCAN_UNAVAILABLE"
    finally:
        database.close()
