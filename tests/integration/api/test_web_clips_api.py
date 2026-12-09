"""网页收藏 API：401/503、201/200 判重、422/502 语义、分页过滤、搜索闭环。"""

from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, create_app
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.importer import ImportWorker
from mkb_core.service.jobs import JobService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService
from mkb_core.service.web_clips import WebClipsService

_ARTICLE_HTML = """
<html><head><title>页面标题</title></head><body>
<article><h1>接口契约说明</h1>
<p>版本化信封里永远带 schema_version 字段，客户端按它判断兼容性。</p>
<p>错误响应统一是 error 对象，包含 code、message 与 retryable。</p>
</article></body></html>
"""

_EMPTY_HTML = "<html><body><div></div></body></html>"


class _Harness:
    def __init__(self, tmp_path: Path, *, fetch_html=None, with_web_clips: bool = True) -> None:
        self.database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
        self.tmp_path = tmp_path
        catalog = Catalog(self.database)
        self.catalog = catalog
        jobs = JobService(self.database)
        self.jobs = jobs
        uploads_root = tmp_path / "uploads"
        sources = SourceService(catalog, tmp_path / "indexes", uploads_root)
        self.sources = sources
        web_clips = (
            WebClipsService(
                self.database, catalog, sources, jobs, uploads_root, fetch_html=fetch_html
            )
            if with_web_clips
            else None
        )
        services = ApiServices(
            catalog=catalog,
            jobs=jobs,
            search=SearchService(tmp_path / "indexes", HashEmbeddingProvider()),
            ask=None,  # type: ignore[arg-type]
            conversations=None,  # type: ignore[arg-type]
            sources=sources,
            web_clips=web_clips,
        )
        self.client = TestClient(create_app(services, install_token="local-secret"))
        self.headers = {"Authorization": "Bearer local-secret"}

    def run_imports(self) -> None:
        worker = ImportWorker(
            self.jobs,
            self.catalog,
            self.tmp_path / "indexes",
            HashEmbeddingProvider(),
            self.tmp_path / "uploads",
        )
        while worker.run_next() is not None:
            pass

    def search(self, query: str, knowledge_base_id: str):
        return self.client.post(
            "/v1/search",
            headers=self.headers,
            json={
                "query": query,
                "knowledge_base_ids": [knowledge_base_id],
            },
        )

    def close(self) -> None:
        self.database.close()


def test_web_clips_require_authorization(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        assert harness.client.get("/v1/web-clips").status_code == 401
        assert (
            harness.client.post("/v1/web-clips", json={"url": "https://a.com"}).status_code
            == 401
        )
        assert harness.client.delete("/v1/web-clips/whatever").status_code == 401
    finally:
        harness.close()


def test_web_clips_unavailable_maps_to_503(tmp_path: Path) -> None:
    harness = _Harness(tmp_path, with_web_clips=False)
    try:
        listed = harness.client.get("/v1/web-clips", headers=harness.headers)
        assert listed.status_code == 503
        assert listed.json()["error"]["code"] == "WEB_CLIPS_UNAVAILABLE"
    finally:
        harness.close()


def test_create_then_duplicate_then_list_and_filter(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        first = harness.client.post(
            "/v1/web-clips",
            headers=harness.headers,
            json={"url": "https://example.com/contract", "html": _ARTICLE_HTML},
        )
        assert first.status_code == 201
        payload = first.json()["data"]
        assert payload["duplicate"] is False
        assert payload["clip"]["title"] == "接口契约说明"
        assert payload["clip"]["url"] == "https://example.com/contract"

        duplicate = harness.client.post(
            "/v1/web-clips",
            headers=harness.headers,
            json={
                "url": "https://example.com/contract?utm_source=feed",
                "html": _ARTICLE_HTML,
            },
        )
        assert duplicate.status_code == 200
        assert duplicate.json()["data"]["duplicate"] is True

        listed = harness.client.get("/v1/web-clips", headers=harness.headers).json()["data"]
        assert listed["total"] == 1
        filtered = harness.client.get(
            "/v1/web-clips?q=契约", headers=harness.headers
        ).json()["data"]
        assert filtered["total"] == 1
        none = harness.client.get(
            "/v1/web-clips?q=不存在", headers=harness.headers
        ).json()["data"]
        assert none["total"] == 0
    finally:
        harness.close()


def test_empty_content_422_and_invalid_url_422(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        empty = harness.client.post(
            "/v1/web-clips",
            headers=harness.headers,
            json={"url": "https://example.com/blank", "html": _EMPTY_HTML},
        )
        assert empty.status_code == 422
        assert empty.json()["error"]["code"] == "WEB_CLIP_NO_CONTENT"

        invalid = harness.client.post(
            "/v1/web-clips",
            headers=harness.headers,
            json={"url": "javascript:alert(1)", "html": _ARTICLE_HTML},
        )
        assert invalid.status_code == 422
        # 非 http(s) 的 scheme 在请求模型层即被拒绝（服务层还有二次防御）。
        assert invalid.json()["error"]["code"] == "INVALID_REQUEST"
    finally:
        harness.close()


def test_server_side_fetch_failure_maps_to_502(tmp_path: Path) -> None:
    def failing_fetch(url: str) -> str:
        raise httpx.ConnectTimeout("timeout", request=httpx.Request("GET", url))

    harness = _Harness(tmp_path, fetch_html=failing_fetch)
    try:
        failed = harness.client.post(
            "/v1/web-clips",
            headers=harness.headers,
            json={"url": "https://example.com/login-wall"},
        )
        assert failed.status_code == 502
        assert failed.json()["error"]["code"] == "WEB_CLIP_FETCH_FAILED"
    finally:
        harness.close()


def test_lookup_by_document_path(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        created = harness.client.post(
            "/v1/web-clips",
            headers=harness.headers,
            json={"url": "https://example.com/lookup-me", "html": _ARTICLE_HTML},
        ).json()["data"]["clip"]
        found = harness.client.get(
            "/v1/web-clips/lookup",
            headers=harness.headers,
            params={"path": created["file_path"]},
        )
        assert found.status_code == 200
        assert found.json()["data"]["id"] == created["id"]
        miss = harness.client.get(
            "/v1/web-clips/lookup",
            headers=harness.headers,
            params={"path": str(tmp_path / "other.md")},
        )
        assert miss.status_code == 200
        assert miss.json()["data"] is None
    finally:
        harness.close()


def test_search_round_trip_create_hit_then_delete_no_hit(tmp_path: Path) -> None:
    """搜索闭环守卫：收藏 → 导入完成 → 搜索命中（filename 与 snippet 含 URL）
    → DELETE → 搜索立即不再命中（chunks_fts 经 delete_document 全链路清理）。"""
    harness = _Harness(tmp_path)
    try:
        created = harness.client.post(
            "/v1/web-clips",
            headers=harness.headers,
            json={"url": "https://example.com/spec", "html": _ARTICLE_HTML},
        ).json()["data"]["clip"]
        library_id = created["knowledge_base_id"]

        harness.run_imports()
        # 任务中心可见的导入 job 已完成
        jobs = harness.client.get("/v1/jobs", headers=harness.headers).json()["data"]
        assert jobs["total"] == 1
        assert jobs["items"][0]["status"] == "COMPLETED"

        before = harness.search("schema_version", library_id)
        assert before.status_code == 200
        page = before.json()["data"]
        assert page["total"] == 1
        hit = page["items"][0]
        assert hit["filename"] == Path(created["file_path"]).name
        assert "https://example.com/spec" in hit["highlighted_snippet"]

        deleted = harness.client.delete(
            f"/v1/web-clips/{created['id']}", headers=harness.headers
        )
        assert deleted.status_code == 204
        after = harness.search("schema_version", library_id).json()["data"]
        assert after["total"] == 0
        # 托管 md 已随删除链路清理
        assert not Path(created["file_path"]).exists()
        # 再删一次 → 404 WEB_CLIP_NOT_FOUND
        again = harness.client.delete(
            f"/v1/web-clips/{created['id']}", headers=harness.headers
        )
        assert again.status_code == 404
        assert again.json()["error"]["code"] == "WEB_CLIP_NOT_FOUND"
    finally:
        harness.close()


def test_cors_preflight_from_any_origin_is_allowed(tmp_path: Path) -> None:
    harness = _Harness(tmp_path)
    try:
        preflight = harness.client.options(
            "/v1/web-clips",
            headers={
                "Origin": "https://some-public-site.example",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization, content-type",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == "*"
        assert "authorization" in preflight.headers["access-control-allow-headers"].lower()
        # Chromium Private/Local Network Access 预检也能拿到放行头
        pna = harness.client.options(
            "/v1/web-clips",
            headers={
                "Origin": "https://some-public-site.example",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Private-Network": "true",
            },
        )
        assert pna.status_code == 200
        assert pna.headers.get("access-control-allow-private-network") == "true"
    finally:
        harness.close()
