"""Excel DSL 白名单校验与纯函数解释器单测（零 IO，不经过 LLM）。"""

from typing import Any

import pytest
from pydantic import ValidationError

from mkb_core.service.excel_dsl import (
    AGG_FUNCS,
    FILTER_OPS,
    MAX_FILTER_ROWS,
    DslValidationError,
    ExcelDsl,
    execute_dsl,
)

# (Excel 行号, 单元格)：行号故意用 2/4/6…（模拟表头占第 1 行）。
ROWS: list[tuple[int, dict[str, Any]]] = [
    (2, {"产品": "打印机", "数量": 2, "金额": 5000, "状态": "已完成"}),
    (4, {"产品": "显示器", "数量": 5, "金额": 6000, "状态": "待发货"}),
    (6, {"产品": "键盘", "数量": 20, "金额": "3000", "状态": "已完成"}),
    (8, {"产品": "办公椅", "数量": 1, "金额": 480, "状态": "已取消"}),
    (10, {"产品": "打印机", "数量": 8, "金额": None, "状态": "已完成"}),  # 公式无缓存
]
COLUMNS = ["产品", "数量", "金额", "状态"]


def dsl(**kwargs: Any) -> ExcelDsl:
    return ExcelDsl.model_validate(kwargs)


def run(kind: str, **kwargs: Any) -> Any:
    return execute_dsl(dsl(kind=kind, **kwargs), ROWS, COLUMNS)


# ---------------------------------------------------------------------- 筛选


def test_filter_row_numbers_for_every_op() -> None:
    cases = {
        "eq": ({"column": "状态", "op": "eq", "value": "已完成"}, [2, 6, 10]),
        "ne": ({"column": "状态", "op": "ne", "value": "已完成"}, [4, 8]),
        "gt": ({"column": "数量", "op": "gt", "value": 2}, [4, 6, 10]),
        "ge": ({"column": "数量", "op": "ge", "value": 2}, [2, 4, 6, 10]),
        "lt": ({"column": "数量", "op": "lt", "value": 2}, [8]),
        "le": ({"column": "数量", "op": "le", "value": 2}, [2, 8]),
        "contains": ({"column": "产品", "op": "contains", "value": "打印"}, [2, 10]),
        "starts_with": ({"column": "产品", "op": "starts_with", "value": "显示"}, [4]),
        "ends_with": ({"column": "产品", "op": "ends_with", "value": "椅"}, [8]),
    }
    for op, (kwargs, expected) in cases.items():
        outcome = run("filter", **kwargs)
        assert [row.row for row in outcome.rows] == expected, op
        assert outcome.matched_count == len(expected)
        assert not outcome.truncated


def test_filter_numeric_matches_text_number_and_skips_none() -> None:
    # "3000"（文本数字）参与数值比较；None（公式无缓存）不命中也不报错。
    assert [row.row for row in run("filter", column="金额", op="ge", value=3000).rows] == [2, 4, 6]
    assert [row.row for row in run("filter", column="金额", op="lt", value=999999).rows] == [
        2, 4, 6, 8,
    ]


def test_filter_summary_is_templated_and_reports_original_row_numbers() -> None:
    outcome = run("filter", column="状态", op="eq", value="已完成")
    assert "3 行" in outcome.summary
    assert "「状态 等于" in outcome.summary
    assert "Excel 原表行号" in outcome.summary
    assert outcome.rows[0].cells["产品"] == "打印机"


def test_filter_truncates_display_but_reports_full_count() -> None:
    big_rows = [(index + 2, {"数量": 1}) for index in range(MAX_FILTER_ROWS + 3)]
    outcome = execute_dsl(dsl(kind="filter", column="数量", op="eq", value=1), big_rows, ["数量"])
    assert outcome.matched_count == MAX_FILTER_ROWS + 3
    assert len(outcome.rows) == MAX_FILTER_ROWS
    assert outcome.truncated
    assert f"前 {MAX_FILTER_ROWS} 行" in outcome.summary


# ---------------------------------------------------------------------- 聚合


def test_aggregate_sum_avg_min_max_and_counts() -> None:
    sum_outcome = run("aggregate", group_by="状态", agg="sum", agg_column="金额")
    groups = {group.key: group.value for group in sum_outcome.groups}
    assert groups == {"已完成": 8000, "待发货": 6000, "已取消": 480}

    avg_outcome = run("aggregate", group_by="状态", agg="avg", agg_column="金额")
    assert {g.key: g.value for g in avg_outcome.groups} == {
        "已完成": 4000,  # (5000+3000)/2，None 公式单元格不参与
        "待发货": 6000,
        "已取消": 480,
    }
    assert {g.key: g.count for g in avg_outcome.groups} == {
        "已完成": 3,
        "待发货": 1,
        "已取消": 1,
    }

    min_outcome = run("aggregate", group_by="状态", agg="min", agg_column="金额")
    assert {g.key: g.value for g in min_outcome.groups} == {
        "已完成": 3000,
        "待发货": 6000,
        "已取消": 480,
    }
    max_outcome = run("aggregate", group_by="状态", agg="max", agg_column="金额")
    assert {g.key: g.value for g in max_outcome.groups} == {
        "已完成": 5000,
        "待发货": 6000,
        "已取消": 480,
    }


def test_aggregate_count_with_and_without_column() -> None:
    without_column = run("aggregate", group_by="状态", agg="count", agg_column=None)
    assert {g.key: (g.value, g.count) for g in without_column.groups} == {
        "已完成": (3, 3),
        "待发货": (1, 1),
        "已取消": (1, 1),
    }
    with_column = run("aggregate", group_by="状态", agg="count", agg_column="金额")
    # 已完成组里金额有一个 None（公式无缓存），带列计数只统计非空单元格。
    assert {g.key: g.value for g in with_column.groups} == {
        "已完成": 2,
        "待发货": 1,
        "已取消": 1,
    }


def test_aggregate_kills_float_noise_like_sumif_display() -> None:
    rows = [
        (2, {"分组": "A", "值": 0.1}),
        (3, {"分组": "A", "值": 0.2}),
        (4, {"分组": "B", "值": 0.3}),
    ]
    outcome = execute_dsl(
        dsl(kind="aggregate", group_by="分组", agg="sum", agg_column="值"), rows, ["分组", "值"]
    )
    assert {g.key: g.value for g in outcome.groups} == {"A": 0.3, "B": 0.3}


def test_aggregate_empty_group_key_and_all_empty_numeric_column() -> None:
    rows = [(2, {"分组": "", "值": "文本"}), (3, {"分组": None, "值": None})]
    outcome = execute_dsl(
        dsl(kind="aggregate", group_by="分组", agg="sum", agg_column="值"), rows, ["分组", "值"]
    )
    assert [group.key for group in outcome.groups] == ["（空）"]
    assert outcome.groups[0].value is None  # 无可聚合数值 → None，绝不编 0


# ---------------------------------------------------------------------- 白名单


def test_unknown_column_raises_clear_error() -> None:
    with pytest.raises(DslValidationError) as info:
        run("filter", column="利润", op="gt", value=1)
    assert "利润" in str(info.value)
    assert "产品" in str(info.value)  # 报错里带可用列
    with pytest.raises(DslValidationError):
        run("aggregate", group_by="利润", agg="sum", agg_column="金额")
    with pytest.raises(DslValidationError):
        run("aggregate", group_by="状态", agg="sum", agg_column="利润")


def test_missing_or_illegal_fields_raise() -> None:
    with pytest.raises(DslValidationError):  # 缺 op
        run("filter", column="状态", value="已完成")
    with pytest.raises(DslValidationError):  # 缺 value
        run("filter", column="状态", op="eq")
    with pytest.raises(DslValidationError):  # 数值聚合缺 agg_column
        run("aggregate", group_by="状态", agg="sum")
    with pytest.raises(ValidationError):  # 白名单外字段直接拒绝
        dsl(kind="filter", column="状态", op="eq", value="x", sql="DROP TABLE users")
    with pytest.raises(ValidationError):  # op 不在白名单
        dsl(kind="filter", column="状态", op="like", value="x")
    with pytest.raises(ValidationError):  # kind 不在白名单
        dsl(kind="delete")


def test_unknown_kind_is_not_executable() -> None:
    # unknown 是 LLM 的合法"回答"，但不是可执行的查询：解释器明确拒绝而非猜测。
    with pytest.raises(DslValidationError):
        execute_dsl(dsl(kind="unknown"), ROWS, COLUMNS)


def test_whitelists_are_consistent() -> None:
    assert set(FILTER_OPS) == {
        "eq", "ne", "gt", "ge", "lt", "le", "contains", "starts_with", "ends_with",
    }
    assert set(AGG_FUNCS) == {"sum", "avg", "count", "min", "max"}
