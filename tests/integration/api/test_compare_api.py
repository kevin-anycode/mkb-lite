"""文档对比 API 集成测试：信封/鉴权/503/校验错误/multipart/历史。"""

from pathlib import Path

from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, create_app
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.document_compare import DocumentCompareService
from mkb_core.service.jobs import JobService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "compare"


def _services(tmp_path: Path, *, with_compare: bool = True) -> ApiServices:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    return ApiServices(
        catalog=catalog,
        jobs=JobService(database),
        search=SearchService(tmp_path / "indexes", HashEmbeddingProvider()),
        ask=None,  # type: ignore[arg-type]
        conversations=None,  # type: ignore[arg-type]
        sources=SourceService(catalog, tmp_path / "indexes"),
        document_compare=DocumentCompareService(database) if with_compare else None,
    )


def test_compare_api_end_to_end(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    client = TestClient(create_app(_services(tmp_path), install_token="local-secret"))
    headers = {"Authorization": "Bearer local-secret"}
    left = FIXTURES / "contract_v1.docx"
    right = FIXTURES / "contract_v2.docx"
    try:
        # 未带 token 一律 401。
        assert (
            client.post(
                "/v1/compare", json={"left_path": str(left), "right_path": str(right)}
            ).status_code
            == 401
        )

        response = client.post(
            "/v1/compare", headers=headers,
            json={"left_path": str(left), "right_path": str(right)},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["schema_version"] == 1
        data = payload["data"]
        assert data["modified_count"] == 3
        assert data["added_count"] == 1
        assert data["removed_count"] == 0
        assert data["same_count"] == 3
        assert len(data["items"]) == 7
        assert {item["kind"] for item in data["items"]} <= {
            "modified", "added", "removed", "same",
        }

        # 历史列表与详情。
        history = client.get("/v1/compare/history?page=1&page_size=10", headers=headers)
        assert history.status_code == 200
        assert history.json()["data"]["total"] == 1
        compare_id = history.json()["data"]["items"][0]["id"]
        detail = client.get(f"/v1/compare/{compare_id}", headers=headers)
        assert detail.status_code == 200
        assert detail.json()["data"]["modified_count"] == 3
        assert len(detail.json()["data"]["items"]) == 7

        # 文件不存在 → 404。
        missing = client.post(
            "/v1/compare", headers=headers,
            json={"left_path": str(tmp_path / "missing.docx"), "right_path": str(right)},
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "PATH_NOT_FOUND"

        # 同一文件 → 400 COMPARE_INVALID_INPUT。
        same = client.post(
            "/v1/compare", headers=headers,
            json={"left_path": str(left), "right_path": str(left)},
        )
        assert same.status_code == 400
        assert same.json()["error"]["code"] == "COMPARE_INVALID_INPUT"

        # multipart：恰好 2 份文件 → 200；1 或 3 份 → 400。
        with left.open("rb") as left_handle, right.open("rb") as right_handle:
            ok = client.post(
                "/v1/compare/files", headers=headers,
                files=[
                    ("files", ("contract_v1.docx", left_handle, "application/octet-stream")),
                    ("files", ("contract_v2.docx", right_handle, "application/octet-stream")),
                ],
            )
        assert ok.status_code == 200
        assert ok.json()["data"]["added_count"] == 1
        assert ok.json()["data"]["left_name"] == "contract_v1.docx"

        with left.open("rb") as left_handle:
            single = client.post(
                "/v1/compare/files", headers=headers,
                files=[("files", ("one.docx", left_handle, "application/octet-stream"))],
            )
        assert single.status_code == 400
        assert single.json()["error"]["code"] == "COMPARE_INVALID_INPUT"

        with left.open("rb") as left_handle, right.open("rb") as right_handle:
            triple = client.post(
                "/v1/compare/files", headers=headers,
                files=[
                    ("files", ("a.docx", left_handle, "application/octet-stream")),
                    ("files", ("b.docx", right_handle, "application/octet-stream")),
                    ("files", ("c.docx", left_handle, "application/octet-stream")),
                ],
            )
        assert triple.status_code == 400

        # 历史里现在有两条（路径 1 条 + 上传 1 条），且详情可回看上传结果。
        assert client.get("/v1/compare/history", headers=headers).json()["data"]["total"] == 2
        unknown = client.get("/v1/compare/not-exists", headers=headers)
        assert unknown.status_code == 404
        assert unknown.json()["error"]["code"] == "COMPARE_NOT_FOUND"
    finally:
        database.close()


def test_compare_unavailable_returns_503(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    client = TestClient(
        create_app(_services(tmp_path, with_compare=False), install_token="local-secret")
    )
    headers = {"Authorization": "Bearer local-secret"}
    try:
        # 请求体合法时路由的 503 兜底才生效（缺体是 422 校验错误，先于服务检查）。
        assert (
            client.post(
                "/v1/compare", headers=headers,
                json={"left_path": "a.txt", "right_path": "b.txt"},
            ).status_code
            == 503
        )
        for path in ("/v1/compare/history", "/v1/compare/some-id"):
            response = client.get(path, headers=headers)
            assert response.status_code == 503
            assert response.json()["error"]["code"] == "COMPARE_UNAVAILABLE"
        stub = client.post(
            "/v1/compare/files", headers=headers,
            files=[("files", ("x.txt", b"content", "text/plain"))],
        )
        assert stub.status_code == 503
        assert stub.json()["error"]["code"] == "COMPARE_UNAVAILABLE"
    finally:
        database.close()
