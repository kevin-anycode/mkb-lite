"""Excel 查数 API 集成测试：信封/鉴权/503/校验错误/四态 200/历史。"""

import json
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import Workbook

from mkb_core.api.app import ApiServices, create_app
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.excel_query import ExcelQueryService
from mkb_core.service.jobs import JobService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService

HEADERS = {"Authorization": "Bearer local-secret"}


class StubClient:
    """固定回放一个合法 filter DSL，engine 伪装本机。"""

    last_engine = "local"
    last_cloud_error: str | None = None

    def complete(self, system: str, user: str, timeout_s: float) -> str:
        del system, user, timeout_s
        return json.dumps({"kind": "filter", "column": "地区", "op": "eq", "value": "华东"})


def make_workbook(path: Path) -> Path:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "订单"
    sheet.append(["订单编号", "地区", "金额"])
    sheet.append(["A-1", "华东", 100])
    sheet.append(["A-2", "华北", 200])
    workbook.save(path)
    return path


def _services(tmp_path: Path, *, with_excel: bool = True) -> ApiServices:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    return ApiServices(
        catalog=catalog,
        jobs=JobService(database),
        search=SearchService(tmp_path / "indexes", HashEmbeddingProvider()),
        ask=None,  # type: ignore[arg-type]
        conversations=None,  # type: ignore[arg-type]
        sources=SourceService(catalog, tmp_path / "indexes"),
        excel_query=(
            ExcelQueryService(database, StubClient()) if with_excel else None
        ),
    )


def test_excel_query_api_end_to_end(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    workbook = make_workbook(tmp_path / "orders.xlsx")
    client = TestClient(create_app(_services(tmp_path), install_token="local-secret"))
    try:
        # 未带 token 一律 401。
        assert (
            client.post(
                "/v1/excel-query", json={"path": str(workbook), "question": "华东的订单"}
            ).status_code
            == 401
        )
        assert client.get("/v1/excel-query/history").status_code == 401

        # 正常查询：信封 + filter 四态之一，HTTP 200。
        response = client.post(
            "/v1/excel-query", headers=HEADERS,
            json={"path": str(workbook), "question": "华东的订单有哪些"},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["schema_version"] == 1
        data = payload["data"]
        assert data["kind"] == "filter"
        assert data["understood"] is True
        assert data["sheet"] == "订单"
        assert [row["row"] for row in data["rows"]] == [2]  # Excel 原表行号
        assert data["rows"][0]["cells"]["金额"] == 100
        assert data["engine"] == "local"
        assert data["columns"] == ["订单编号", "地区", "金额"]

        # 历史可查。
        history = client.get("/v1/excel-query/history", headers=HEADERS)
        assert history.status_code == 200
        assert history.json()["data"]["total"] == 1
        assert history.json()["data"]["items"][0]["question"] == "华东的订单有哪些"

        # 文件不存在 → 404。
        missing = client.post(
            "/v1/excel-query", headers=HEADERS,
            json={"path": str(tmp_path / "missing.xlsx"), "question": "问题"},
        )
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "PATH_NOT_FOUND"

        # .xls → 400 EXCEL_FILE_INVALID。
        legacy = tmp_path / "legacy.xls"
        legacy.write_bytes(b"x")
        rejected = client.post(
            "/v1/excel-query", headers=HEADERS, json={"path": str(legacy), "question": "问题"}
        )
        assert rejected.status_code == 400
        assert rejected.json()["error"]["code"] == "EXCEL_FILE_INVALID"

        # 空 question → 422（pydantic min_length）。
        assert (
            client.post(
                "/v1/excel-query", headers=HEADERS,
                json={"path": str(workbook), "question": ""},
            ).status_code
            == 422
        )
        # 白名单外字段 → 422。
        assert (
            client.post(
                "/v1/excel-query", headers=HEADERS,
                json={"path": str(workbook), "question": "问题", "extra": 1},
            ).status_code
            == 422
        )
    finally:
        database.close()


def test_excel_query_unavailable_returns_503(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    workbook = make_workbook(tmp_path / "orders.xlsx")
    client = TestClient(
        create_app(_services(tmp_path, with_excel=False), install_token="local-secret")
    )
    try:
        response = client.post(
            "/v1/excel-query", headers=HEADERS,
            json={"path": str(workbook), "question": "华东的订单"},
        )
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "EXCEL_QUERY_UNAVAILABLE"
        history = client.get("/v1/excel-query/history", headers=HEADERS)
        assert history.status_code == 503
        assert history.json()["error"]["code"] == "EXCEL_QUERY_UNAVAILABLE"
    finally:
        database.close()


def test_excel_query_unavailable_state_is_http_200(tmp_path: Path) -> None:
    """generation 未注入时，服务态是四态中的 unavailable（HTTP 200），不是 5xx。"""
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    workbook = make_workbook(tmp_path / "orders.xlsx")
    services = ApiServices(
        catalog=catalog,
        jobs=JobService(database),
        search=SearchService(tmp_path / "indexes", HashEmbeddingProvider()),
        ask=None,  # type: ignore[arg-type]
        conversations=None,  # type: ignore[arg-type]
        sources=SourceService(catalog, tmp_path / "indexes"),
        excel_query=ExcelQueryService(database, None),
    )
    client = TestClient(create_app(services, install_token="local-secret"))
    try:
        response = client.post(
            "/v1/excel-query", headers=HEADERS,
            json={"path": str(workbook), "question": "华东的订单"},
        )
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["kind"] == "unavailable"
        assert data["understood"] is False
        assert data["rows"] == [] and data["groups"] == []
        assert "安装" in data["notice"]
    finally:
        database.close()
