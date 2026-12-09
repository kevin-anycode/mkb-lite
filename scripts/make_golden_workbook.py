"""生成 Excel 自然语言查数的黄金测试集（工作簿 + 问答对），并自校验。

产物（相对 mkb/）：
- tests/fixtures/excel/golden_orders.xlsx  24 行订单表（表头第 1 行，数据第 2-25 行）；
- tests/fixtures/excel/golden_qa.json      20 对黄金问答：10 筛选（期望行号）、
  6 聚合（期望分组值）、4 应拒绝（unknown）。

关键设计：期望行号/数值由本脚本用**朴素 Python 循环**独立计算（与
mkb_core.service.excel_dsl 解释器零共享代码），写入 JSON 前回读工作簿复核，
因此 tests/integration/service/test_excel_golden.py 注入 DSL 后能以
"期望精确相等"的方式交叉验证解释器，全程不依赖 LLM。

用法：cd mkb && .venv/Scripts/python.exe scripts/make_golden_workbook.py
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from openpyxl import Workbook, load_workbook

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "excel"
WORKBOOK_NAME = "golden_orders.xlsx"
QA_NAME = "golden_qa.json"

HEADERS = ["订单编号", "客户", "地区", "产品", "数量", "单价", "金额", "状态", "下单日期"]

# (订单编号, 客户, 地区, 产品, 数量, 单价, 状态, 下单日期)；金额 = 数量 乘以 单价，均为精确数。
ORDERS: list[tuple[str, str, str, str, int, int, str, date]] = [
    ("SO-2026-001", "华润万家", "华东", "显示器", 5, 1200, "已完成", date(2026, 1, 5)),
    ("SO-2026-002", "蓝鲸科技", "华北", "键盘", 20, 150, "已完成", date(2026, 1, 8)),
    ("SO-2026-003", "恒信贸易", "华南", "打印机", 2, 2500, "待发货", date(2026, 1, 12)),
    ("SO-2026-004", "天启物流", "华东", "办公椅", 10, 480, "已完成", date(2026, 1, 15)),
    ("SO-2026-005", "华润万家", "华东", "键盘", 30, 150, "已取消", date(2026, 1, 20)),
    ("SO-2026-006", "北方证券", "华北", "显示器", 3, 1200, "已完成", date(2026, 1, 25)),
    ("SO-2026-007", "蓝鲸科技", "华北", "办公椅", 6, 480, "待发货", date(2026, 2, 1)),
    ("SO-2026-008", "恒信贸易", "华南", "显示器", 8, 1200, "已完成", date(2026, 2, 5)),
    ("SO-2026-009", "赤兔出行", "西南", "键盘", 15, 150, "已完成", date(2026, 2, 10)),
    ("SO-2026-010", "天启物流", "华东", "打印机", 1, 2500, "已完成", date(2026, 2, 14)),
    ("SO-2026-011", "赤兔出行", "西南", "办公椅", 12, 480, "已取消", date(2026, 2, 18)),
    ("SO-2026-012", "北方证券", "华北", "显示器", 10, 1200, "已完成", date(2026, 2, 22)),
    ("SO-2026-013", "华润万家", "华东", "键盘", 8, 150, "待发货", date(2026, 3, 1)),
    ("SO-2026-014", "恒信贸易", "华南", "办公椅", 4, 480, "已完成", date(2026, 3, 5)),
    ("SO-2026-015", "蓝鲸科技", "华北", "打印机", 3, 2500, "已完成", date(2026, 3, 9)),
    ("SO-2026-016", "赤兔出行", "西南", "显示器", 6, 1200, "待发货", date(2026, 3, 13)),
    ("SO-2026-017", "天启物流", "华东", "显示器", 2, 1200, "已完成", date(2026, 3, 17)),
    ("SO-2026-018", "北方证券", "华北", "键盘", 25, 150, "已完成", date(2026, 3, 21)),
    ("SO-2026-019", "恒信贸易", "华南", "键盘", 40, 150, "已取消", date(2026, 3, 25)),
    ("SO-2026-020", "华润万家", "华东", "打印机", 2, 2500, "已完成", date(2026, 4, 1)),
    ("SO-2026-021", "蓝鲸科技", "华北", "办公椅", 9, 480, "待发货", date(2026, 4, 5)),
    ("SO-2026-022", "赤兔出行", "西南", "打印机", 4, 2500, "已完成", date(2026, 4, 9)),
    ("SO-2026-023", "天启物流", "华东", "键盘", 18, 150, "已完成", date(2026, 4, 13)),
    ("SO-2026-024", "恒信贸易", "华南", "显示器", 7, 1200, "待发货", date(2026, 4, 17)),
]

# 与解释器无关的朴素实现，用于独立计算期望值。


def _rows() -> list[tuple[int, dict[str, object]]]:
    """(Excel 行号, 单元格字典)；金额列由数量乘以单价得出，日期转 ISO 文本。"""
    result = []
    for index, order in enumerate(ORDERS):
        number, customer, region, product, quantity, price, status, ordered = order
        cells: dict[str, object] = {
            "订单编号": number,
            "客户": customer,
            "地区": region,
            "产品": product,
            "数量": quantity,
            "单价": price,
            "金额": quantity * price,
            "状态": status,
            "下单日期": ordered.isoformat(),
        }
        result.append((index + 2, cells))
    return result


def _filter_row_numbers(column: str, predicate) -> list[int]:
    return [number for number, cells in _rows() if predicate(cells[column])]


def _aggregate(group_by: str, agg: str, agg_column: str | None) -> list[dict[str, object]]:
    groups: dict[str, list[dict[str, object]]] = {}
    for _, cells in _rows():
        key = cells[group_by] if cells[group_by] != "" else "（空）"
        groups.setdefault(str(key), []).append(cells)
    output = []
    for key, members in groups.items():
        if agg == "count" and agg_column is None:
            value: int | None = len(members)
        elif agg == "count":
            value = sum(1 for cells in members if cells.get(agg_column) not in (None, ""))
        else:
            numbers = [float(cells[agg_column]) for cells in members]  # type: ignore[arg-type]
            value: float | None = None
            if numbers:
                if agg == "sum":
                    value = sum(numbers)
                elif agg == "avg":
                    value = sum(numbers) / len(numbers)
                elif agg == "min":
                    value = min(numbers)
                else:
                    value = max(numbers)
            if value is not None:
                value = round(value, 6)
                if float(value).is_integer():
                    value = int(value)
        output.append({"key": key, "value": value, "count": len(members)})
    return output


def build_cases() -> list[dict[str, object]]:
    """20 对黄金问答。期望值全部来自上面的朴素实现。"""
    cases: list[dict[str, object]] = []

    def add_filter(
        case_id: str, question: str, dsl: dict[str, object], rows: list[int]
    ) -> None:
        cases.append(
            {
                "id": case_id,
                "question": question,
                "dsl": dsl,
                "expect": {"kind": "filter", "row_numbers": rows, "matched_count": len(rows)},
            }
        )

    add_filter(
        "F01", "筛选金额大于 5000 的订单",
        {"kind": "filter", "column": "金额", "op": "gt", "value": 5000},
        _filter_row_numbers("金额", lambda v: float(v) > 5000),
    )
    add_filter(
        "F02", "状态是已完成的订单有哪些",
        {"kind": "filter", "column": "状态", "op": "eq", "value": "已完成"},
        _filter_row_numbers("状态", lambda v: str(v) == "已完成"),
    )
    add_filter(
        "F03", "数量不少于 10 的行",
        {"kind": "filter", "column": "数量", "op": "ge", "value": 10},
        _filter_row_numbers("数量", lambda v: float(v) >= 10),
    )
    add_filter(
        "F04", "客户名称包含华润的订单",
        {"kind": "filter", "column": "客户", "op": "contains", "value": "华润"},
        _filter_row_numbers("客户", lambda v: "华润" in str(v)),
    )
    add_filter(
        "F05", "产品以打印开头的订单",
        {"kind": "filter", "column": "产品", "op": "starts_with", "value": "打印"},
        _filter_row_numbers("产品", lambda v: str(v).startswith("打印")),
    )
    add_filter(
        "F06", "金额低于 3000 的订单",
        {"kind": "filter", "column": "金额", "op": "lt", "value": 3000},
        _filter_row_numbers("金额", lambda v: float(v) < 3000),
    )
    add_filter(
        "F07", "地区为西南的订单",
        {"kind": "filter", "column": "地区", "op": "eq", "value": "西南"},
        _filter_row_numbers("地区", lambda v: str(v) == "西南"),
    )
    add_filter(
        "F08", "订单编号以 SO-2026-01 开头的订单",
        {"kind": "filter", "column": "订单编号", "op": "starts_with", "value": "SO-2026-01"},
        _filter_row_numbers("订单编号", lambda v: str(v).startswith("SO-2026-01")),
    )
    add_filter(
        "F09", "状态不是已取消的订单",
        {"kind": "filter", "column": "状态", "op": "ne", "value": "已取消"},
        _filter_row_numbers("状态", lambda v: str(v) != "已取消"),
    )
    add_filter(
        "F10", "下单日期在 2026-03 开头的订单",
        {"kind": "filter", "column": "下单日期", "op": "starts_with", "value": "2026-03"},
        _filter_row_numbers("下单日期", lambda v: str(v).startswith("2026-03")),
    )

    def add_aggregate(
        case_id: str, question: str, group_by: str, agg: str, agg_column: str | None
    ) -> None:
        cases.append(
            {
                "id": case_id,
                "question": question,
                "dsl": {
                    "kind": "aggregate",
                    "group_by": group_by,
                    "agg": agg,
                    "agg_column": agg_column,
                },
                "expect": {"kind": "aggregate", "groups": _aggregate(group_by, agg, agg_column)},
            }
        )

    add_aggregate("A01", "按地区汇总金额", "地区", "sum", "金额")
    add_aggregate("A02", "按状态统计各有多少笔订单", "状态", "count", None)
    add_aggregate("A03", "按产品算平均单价", "产品", "avg", "单价")
    add_aggregate("A04", "按客户汇总数量", "客户", "sum", "数量")
    add_aggregate("A05", "按状态看金额最大多少", "状态", "max", "金额")
    add_aggregate("A06", "按地区看最少数量", "地区", "min", "数量")

    for case_id, question in [
        ("R01", "今天天气怎么样？"),
        ("R02", "帮我写一段年会开场白。"),
        ("R03", "哪个订单最赚钱？"),
        ("R04", "老板怎么看这份表？"),
    ]:
        cases.append(
            {
                "id": case_id,
                "question": question,
                "dsl": {"kind": "unknown"},
                "expect": {"kind": "unknown"},
            }
        )
    return cases


def verify_workbook(path: Path) -> None:
    """回读工作簿：复核表头、行数、金额列与日期列，确保黄金集自洽。"""
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook.worksheets[0]
        rows = list(sheet.iter_rows(values_only=True))
        assert [str(cell) for cell in rows[0]] == HEADERS, "表头与设计不一致"
        assert len(rows) == len(ORDERS) + 1, "数据行数与设计不一致"
        for index, order in enumerate(ORDERS):
            row = rows[index + 1]
            assert row[0] == order[0], f"第 {index + 2} 行订单编号不符"
            assert row[6] == order[4] * order[5], f"第 {index + 2} 行金额应为 数量乘以单价"
            assert row[8].date().isoformat() == order[7].isoformat(), f"第 {index + 2} 行日期不符"
    finally:
        workbook.close()


def main() -> None:
    FIXTURES.mkdir(parents=True, exist_ok=True)
    workbook_path = FIXTURES / WORKBOOK_NAME
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "订单表"
    sheet.append(HEADERS)
    for order in ORDERS:
        number, customer, region, product, quantity, price, status, ordered = order
        sheet.append(
            [number, customer, region, product, quantity, price, quantity * price, status, ordered]
        )
    workbook.save(workbook_path)
    verify_workbook(workbook_path)

    cases = build_cases()
    qa_path = FIXTURES / QA_NAME
    qa_path.write_text(
        json.dumps(
            {
                "workbook": WORKBOOK_NAME,
                "description": (
                    "黄金问答对：dsl 由测试直接注入绕过 LLM，确定性断言行号与数值；"
                    "external_model 列出接入真模型测准确率的用例 id。"
                ),
                "external_model": ["F01", "F02", "F04", "A01", "A02", "R01", "R03"],
                "cases": cases,
            },
            ensure_ascii=False,
            indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    kinds = [str(case["expect"]["kind"]) for case in cases]
    print(f"工作簿：{workbook_path}（{len(ORDERS)} 行数据）")
    print(f"问答对：{qa_path}（共 {len(cases)} 对：filter {kinds.count('filter')} / "
          f"aggregate {kinds.count('aggregate')} / unknown {kinds.count('unknown')}）")
    print("自校验通过：表头、行数、金额、日期回读一致。")


if __name__ == "__main__":
    main()
