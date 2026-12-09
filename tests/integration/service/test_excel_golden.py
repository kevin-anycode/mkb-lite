"""黄金问答对集成测试：DSL 由 fixture 直接注入绕过 LLM，确定性断言行号与数值。

- golden_orders.xlsx / golden_qa.json 由 scripts/make_golden_workbook.py 生成，
  期望值用与解释器零共享代码的朴素 Python 计算并回读工作簿复核；
- 20 对 = 10 筛选（期望行号精确相等）+ 6 聚合（期望分组值精确相等）+ 4 应拒绝；
- 另设 external_model 用例接真模型测准确率（pyproject 默认 -m 排除，需设
  MKB_EXCEL_MODEL_BASE_URL 才实际运行，验收线 85%）。
"""

import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from openpyxl import load_workbook

from mkb_core.generation.client import LlamaServerClient
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.excel_query import ExcelQueryService

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "excel"
ACCURACY_LINE = 0.85


@pytest.fixture(scope="module")
def golden(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[ExcelQueryService, dict]]:
    data = json.loads((FIXTURES / "golden_qa.json").read_text(encoding="utf-8"))
    root = tmp_path_factory.mktemp("golden")
    database = ApplicationDatabase.open(root / "app.db", root / "backups")
    yield ExcelQueryService(database), data
    database.close()


@pytest.fixture(scope="module")
def workbook_path(golden: tuple[ExcelQueryService, dict]) -> Path:
    return FIXTURES / str(golden[1]["workbook"])


def _groups(groups: object) -> list[tuple[str, float | int | None, int]]:
    """统一比较视图：解释器输出（pydantic 模型）与 fixture 期望（dict）都转三元组。"""
    return [
        (item["key"], item["value"], item["count"])
        if isinstance(item, dict)
        else (item.key, item.value, item.count)
        for item in list(groups)  # type: ignore[arg-type]
    ]


def test_golden_filter_row_numbers_are_exact(
    golden: tuple[ExcelQueryService, dict], workbook_path: Path
) -> None:
    service, data = golden
    filters = [case for case in data["cases"] if case["expect"]["kind"] == "filter"]
    assert len(filters) == 10
    for case in filters:
        result = service.query_with_dsl(workbook_path, case["dsl"], question=case["question"])
        expect = case["expect"]
        assert result.kind == "filter", case["id"]
        assert result.understood is True, case["id"]
        assert [row.row for row in result.rows] == expect["row_numbers"], case["id"]
        assert result.matched_count == expect["matched_count"], case["id"]
        assert result.rows == () or result.rows[0].cells, case["id"]


def test_golden_filter_row_numbers_point_to_real_excel_cells(
    golden: tuple[ExcelQueryService, dict], workbook_path: Path
) -> None:
    """行号必须可直接回 Excel 定位：非 read_only 按坐标回读原表核对。"""
    _, data = golden
    workbook = load_workbook(workbook_path)
    try:
        sheet = workbook.worksheets[0]
        headers = {str(cell.value): cell.column for cell in sheet[1]}
        for case in (c for c in data["cases"] if c["expect"]["kind"] == "filter"):
            dsl = case["dsl"]
            column = headers[dsl["column"]]
            for number in case["expect"]["row_numbers"]:
                value = sheet.cell(row=number, column=column).value
                assert value is not None, f"{case['id']} 行号 {number} 未指向真实单元格"
        # 抽查 F01：期望行号上的金额确实大于 5000。
        f01 = next(case for case in data["cases"] if case["id"] == "F01")
        column = headers["金额"]
        for number in f01["expect"]["row_numbers"]:
            assert float(sheet.cell(row=number, column=column).value) > 5000
    finally:
        workbook.close()


def test_golden_aggregate_values_are_exact(
    golden: tuple[ExcelQueryService, dict], workbook_path: Path
) -> None:
    service, data = golden
    aggregates = [case for case in data["cases"] if case["expect"]["kind"] == "aggregate"]
    assert len(aggregates) == 6
    for case in aggregates:
        result = service.query_with_dsl(workbook_path, case["dsl"], question=case["question"])
        assert result.kind == "aggregate", case["id"]
        assert result.understood is True, case["id"]
        assert _groups(result.groups) == _groups(case["expect"]["groups"]), case["id"]


def test_golden_refusal_cases_understand_nothing(
    golden: tuple[ExcelQueryService, dict], workbook_path: Path
) -> None:
    service, data = golden
    refusals = [case for case in data["cases"] if case["expect"]["kind"] == "unknown"]
    assert len(refusals) == 4
    for case in refusals:
        result = service.query_with_dsl(workbook_path, case["dsl"], question=case["question"])
        assert result.kind == "unknown", case["id"]
        assert result.understood is False, case["id"]
        assert result.rows == () and result.groups == (), case["id"]  # 绝不给编造数字
        assert "无法理解" in result.summary, case["id"]
        assert "订单编号" in result.summary  # 带可用列建议


def test_golden_run_leaves_complete_history(
    golden: tuple[ExcelQueryService, dict], workbook_path: Path
) -> None:
    service, data = golden
    history = service.list_history()
    assert history["total"] == len(data["cases"]) == 20
    kinds = {str(item["kind"]) for item in history["items"]}
    assert kinds <= {"filter", "aggregate", "unknown", "unavailable"}


@pytest.mark.external_model
def test_golden_accuracy_with_real_local_model(
    golden: tuple[ExcelQueryService, dict], tmp_path_factory: pytest.TempPathFactory
) -> None:
    """真模型准确率验收线：external_model 用例 ≥ 85%（决策点 ⑬⑭）。"""
    base_url = os.environ.get("MKB_EXCEL_MODEL_BASE_URL")
    if not base_url:
        pytest.skip("未设置 MKB_EXCEL_MODEL_BASE_URL，跳过真模型准确率实测")
    _, data = golden
    root = tmp_path_factory.mktemp("external")
    database = ApplicationDatabase.open(root / "app.db", root / "backups")
    try:
        service = ExcelQueryService(
            database, LlamaServerClient(base_url, os.environ.get("MKB_EXCEL_MODEL", "qwen3-4b-instruct-2507"))
        )
        workbook = FIXTURES / str(data["workbook"])
        cases = [
            case
            for case in data["cases"]
            if case["id"] in data["external_model"]
        ]
        correct = 0
        for case in cases:
            result = service.query(workbook, str(case["question"]))
            expected_kind = case["expect"]["kind"]
            if result.kind != expected_kind:
                continue
            if expected_kind == "filter" and [
                row.row for row in result.rows
            ] != case["expect"]["row_numbers"]:
                continue
            if expected_kind == "aggregate" and _groups(result.groups) != _groups(
                case["expect"]["groups"]
            ):
                continue
            correct += 1
        accuracy = correct / len(cases)
        print(f"真模型准确率：{correct}/{len(cases)} = {accuracy:.0%}")
        assert accuracy >= ACCURACY_LINE, f"准确率 {accuracy:.0%} 低于验收线 {ACCURACY_LINE:.0%}"
    finally:
        database.close()
