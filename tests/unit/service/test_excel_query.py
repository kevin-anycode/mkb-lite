"""ExcelQueryService 单测：Stub 生成客户端驱动四态 + 重试 + 读表边界。

不依赖真模型：StubGenerationClient 按脚本回放 LLM 输出，记录每次 prompt。
"""

import json
from datetime import date
from pathlib import Path

import pytest
from openpyxl import Workbook

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.generation.client import GenerationClient
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.excel_query import ExcelQueryService


class StubGenerationClient:
    """按脚本回放输出；记录 (system, user) prompt 序列供断言。"""

    def __init__(self, outputs: list[str], *, engine: str | None = None) -> None:
        self.outputs = outputs
        self.calls = 0
        self.prompts: list[tuple[str, str]] = []
        self.last_engine = engine
        self.last_cloud_error: str | None = None

    def complete(self, system: str, user: str, timeout_s: float) -> str:
        del timeout_s
        self.calls += 1
        self.prompts.append((system, user))
        if self.calls <= len(self.outputs):
            return self.outputs[self.calls - 1]
        raise AssertionError("Stub 收到了超出脚本的调用")


class RaisingClient:
    def __init__(self, error: Exception) -> None:
        self.error = error
        self.calls = 0

    def complete(self, system: str, user: str, timeout_s: float) -> str:
        del system, user, timeout_s
        self.calls += 1
        raise self.error


def filter_json(column: str = "地区", value: str = "华东") -> str:
    return json.dumps({"kind": "filter", "column": column, "op": "eq", "value": value})


def make_workbook(path: Path, *, sheets: int = 1) -> Path:
    workbook = Workbook()
    first = workbook.active
    first.title = "订单表"
    first.append(["订单编号", "地区", "金额", "下单日期"])
    rows = [
        ("A-1", "华东", 100, date(2026, 3, 1)),
        ("A-2", "华北", 200, date(2026, 3, 5)),
        ("A-3", "华东", 300, date(2026, 4, 1)),
    ]
    for row in rows:
        first.append(row)
    for index in range(1, sheets):
        extra = workbook.create_sheet(f"附表{index}")
        extra.append(["备注"])
        extra.append(["无关内容"])
    workbook.save(path)
    return path


@pytest.fixture
def workbook(tmp_path: Path) -> Path:
    return make_workbook(tmp_path / "orders.xlsx")


@pytest.fixture
def database(tmp_path: Path) -> ApplicationDatabase:
    return ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")


def service(database: ApplicationDatabase, client: object | None) -> ExcelQueryService:
    return ExcelQueryService(database, client)  # type: ignore[arg-type]


# ---------------------------------------------------------------------- 四态


def test_filter_state_returns_original_row_numbers_and_engine(
    database: ApplicationDatabase, workbook: Path
) -> None:
    client = StubGenerationClient([filter_json()], engine="local")
    result = service(database, client).query(workbook, "华东的订单有哪些")

    assert result.kind == "filter"
    assert result.understood is True
    assert result.sheet == "订单表"
    assert [row.row for row in result.rows] == [2, 4]  # Excel 行号：表头第 1 行
    assert result.matched_count == 2
    assert all(row.cells["地区"] == "华东" for row in result.rows)
    assert result.engine == "local"
    assert "2 行" in result.summary


def test_prompt_carries_schema_not_full_data(
    database: ApplicationDatabase, workbook: Path
) -> None:
    client = StubGenerationClient([filter_json()])
    service(database, client).query(workbook, "华东的订单")

    system, user = client.prompts[0]
    assert "unknown" in system and "绝不计算" in system
    payload = json.loads(user)
    assert payload["sheet"] == "订单表"
    assert payload["row_count"] == 3
    columns = {item["name"]: item["samples"] for item in payload["columns"]}
    assert columns["地区"] == ["华东", "华北"]  # 每列最多 2 个示例值
    assert columns["下单日期"] == ["2026-03-01", "2026-03-05"]  # 日期已转文本
    assert payload["question"] == "华东的订单"
    # 只送表头+示例，全量数据绝不进 prompt
    assert "A-3" not in user


def test_aggregate_state(database: ApplicationDatabase, workbook: Path) -> None:
    client = StubGenerationClient(
        [json.dumps({"kind": "aggregate", "group_by": "地区", "agg": "sum", "agg_column": "金额"})]
    )
    result = service(database, client).query(workbook, "按地区汇总金额")

    assert result.kind == "aggregate"
    assert [(g.key, g.value, g.count) for g in result.groups] == [
        ("华东", 400, 2),
        ("华北", 200, 1),
    ]


def test_unknown_state_lists_columns_and_refuses_numbers(
    database: ApplicationDatabase, workbook: Path
) -> None:
    client = StubGenerationClient([json.dumps({"kind": "unknown"})])
    result = service(database, client).query(workbook, "今天天气怎么样")

    assert result.kind == "unknown"
    assert result.understood is False
    assert result.rows == () and result.groups == ()
    assert "无法理解" in result.summary
    assert "订单编号" in result.summary and "金额" in result.summary  # 可用列建议


def test_invalid_dsl_retries_once_with_feedback_then_succeeds(
    database: ApplicationDatabase, workbook: Path
) -> None:
    client = StubGenerationClient(
        ["我觉得答案大概是 42", filter_json()],
    )
    result = service(database, client).query(workbook, "华东的订单")

    assert client.calls == 2  # 首次 + 反馈重试 1 次
    assert result.kind == "filter"
    retry_payload = client.prompts[1][1]
    assert "未通过校验" in retry_payload


def test_garbage_twice_is_rejected_as_unknown_never_fabricated(
    database: ApplicationDatabase, workbook: Path
) -> None:
    client = StubGenerationClient(["完全不是 JSON", "还是不是 JSON"])
    result = service(database, client).query(workbook, "随便说说")

    assert client.calls == 2
    assert result.kind == "unknown"
    assert result.understood is False
    assert result.rows == () and result.groups == ()


def test_column_outside_whitelist_triggers_retry_then_unknown(
    database: ApplicationDatabase, workbook: Path
) -> None:
    client = StubGenerationClient(
        [
            json.dumps({"kind": "filter", "column": "利润", "op": "gt", "value": 1}),
            json.dumps({"kind": "filter", "column": "金额", "op": "gt", "value": 150}),
        ]
    )
    result = service(database, client).query(workbook, "金额大于 150")

    assert client.calls == 2
    assert result.kind == "filter"
    assert [row.row for row in result.rows] == [3, 4]


def test_cloud_fallback_notice_is_surfaced(database: ApplicationDatabase, workbook: Path) -> None:
    client = StubGenerationClient([filter_json()], engine="local")
    client.last_cloud_error = "云端模型连接超时。"
    result = service(database, client).query(workbook, "华东的订单")

    assert result.engine == "local"
    assert result.notice is not None
    assert "云端模型连接超时" in result.notice
    assert "本机模型" in result.notice


# ---------------------------------------------------------------------- unavailable


def test_no_generation_returns_unavailable_without_any_call(
    database: ApplicationDatabase, workbook: Path
) -> None:
    result = service(database, None).query(workbook, "华东的订单")

    assert result.kind == "unavailable"
    assert result.understood is False
    assert result.rows == () and result.groups == ()
    assert result.notice is not None
    assert "安装" in result.notice


def test_model_not_installed_maps_to_friendly_unavailable(
    database: ApplicationDatabase, workbook: Path
) -> None:
    client = RaisingClient(MkbError(ErrorCode.MODEL_NOT_INSTALLED, "私有路径细节不外泄"))
    result = service(database, client).query(workbook, "华东的订单")

    assert client.calls == 1  # 不重试：模型没装，重试无意义
    assert result.kind == "unavailable"
    assert "私有路径" not in json.dumps(result.model_dump(mode="json"))
    assert result.notice is not None and "安装" in result.notice


def test_channel_failure_maps_to_unavailable_with_retryable_notice(
    database: ApplicationDatabase, workbook: Path
) -> None:
    client = RaisingClient(RuntimeError("connection reset"))
    result = service(database, client).query(workbook, "华东的订单")

    assert result.kind == "unavailable"
    assert result.notice is not None and "稍后重试" in result.notice


# ---------------------------------------------------------------------- 输入与文件校验


def test_xls_is_rejected_with_save_as_hint(database: ApplicationDatabase, tmp_path: Path) -> None:
    legacy = tmp_path / "legacy.xls"
    legacy.write_bytes(b"legacy")
    with pytest.raises(MkbError) as info:
        service(database, None).query(legacy, "华东的订单")
    assert info.value.code is ErrorCode.EXCEL_FILE_INVALID
    assert "另存为" in str(info.value)


def test_non_xlsx_extension_rejected(database: ApplicationDatabase, tmp_path: Path) -> None:
    table = tmp_path / "table.csv"
    table.write_text("a,b\n1,2", encoding="utf-8")
    with pytest.raises(MkbError) as info:
        service(database, None).query(table, "问题")
    assert info.value.code is ErrorCode.EXCEL_FILE_INVALID


def test_missing_file_raises_file_not_found(database: ApplicationDatabase, tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        service(database, None).query(tmp_path / "missing.xlsx", "问题")


def test_corrupt_xlsx_maps_to_file_invalid(database: ApplicationDatabase, tmp_path: Path) -> None:
    broken = tmp_path / "broken.xlsx"
    broken.write_bytes(b"this is not a zip archive")
    with pytest.raises(MkbError) as info:
        service(database, None).query(broken, "问题")
    assert info.value.code is ErrorCode.EXCEL_FILE_INVALID


def test_oversize_file_rejected(database: ApplicationDatabase, tmp_path: Path) -> None:
    big = tmp_path / "big.xlsx"
    with big.open("wb") as handle:
        handle.write(b"\0" * (20 * 1024 * 1024 + 1))
    with pytest.raises(MkbError) as info:
        service(database, None).query(big, "问题")
    assert info.value.code is ErrorCode.EXCEL_QUERY_INVALID_INPUT
    assert "20 MB" in str(info.value)


def test_blank_and_overlong_question_rejected(
    database: ApplicationDatabase, workbook: Path
) -> None:
    for question in ("", "   "):
        with pytest.raises(MkbError) as info:
            service(database, None).query(workbook, question)
        assert info.value.code is ErrorCode.EXCEL_QUERY_INVALID_INPUT
    with pytest.raises(MkbError) as info:
        service(database, None).query(workbook, "问" * 2001)
    assert info.value.code is ErrorCode.EXCEL_QUERY_INVALID_INPUT


def test_multi_sheet_workbook_queries_first_and_notices(
    database: ApplicationDatabase, tmp_path: Path
) -> None:
    multi = make_workbook(tmp_path / "multi.xlsx", sheets=2)
    client = StubGenerationClient([filter_json()])
    result = service(database, client).query(multi, "华东的订单")

    assert result.notice is not None
    assert "只查询第一个" in result.notice and "订单表" in result.notice
    assert [row.row for row in result.rows] == [2, 4]


# ---------------------------------------------------------------------- 历史


def test_history_lists_all_states_with_pagination(
    database: ApplicationDatabase, workbook: Path
) -> None:
    client = StubGenerationClient([filter_json(), json.dumps({"kind": "unknown"})])
    excel = service(database, client)
    excel.query(workbook, "华东的订单")
    excel.query(workbook, "天气怎么样")

    history = excel.list_history()
    assert history["total"] == 2
    items = history["items"]
    assert [item["kind"] for item in items] == ["unknown", "filter"]  # 最新在前
    assert [item["understood"] for item in items] == [False, True]
    assert items[1]["question"] == "华东的订单"
    assert items[1]["file_name"] == "orders.xlsx"

    paged = excel.list_history(page=1, page_size=1)
    assert len(paged["items"]) == 1 and paged["total"] == 2


def test_query_with_dsl_skips_llm_entirely(
    database: ApplicationDatabase, workbook: Path
) -> None:
    client = StubGenerationClient([])
    result = service(database, client).query_with_dsl(
        workbook,
        {"kind": "aggregate", "group_by": "地区", "agg": "avg", "agg_column": "金额"},
        question="平均金额",
    )

    assert client.calls == 0
    assert result.kind == "aggregate"
    assert [(g.key, g.value) for g in result.groups] == [("华东", 200.0), ("华北", 200.0)]
    assert database.execute("SELECT COUNT(*) AS n FROM excel_queries").fetchone()["n"] == 1


def test_generation_protocol_satisfied() -> None:
    # Stub 与真实通道共享同一 Protocol 签名，防止接口漂移。
    client: GenerationClient = StubGenerationClient(["{}"])
    assert callable(client.complete)
