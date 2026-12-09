"""Excel 自然语言查数的受限 DSL：pydantic 白名单校验 + 纯函数解释器。

LLM 只负责把自然语言问题翻译成本模块定义的 JSON DSL；行筛选、分组聚合等
全部数值计算都发生在本地纯函数 :func:`execute_dsl` 中，行号与数值天然
不可编造。本模块零 IO，可全量单测（tests/unit/service/test_excel_dsl.py）。

DSL 只有两种原语（设计文档 §功能4）：

- ``filter``：单列九种比较，命中行带原表行号返回，可直接回 Excel 定位；
- ``aggregate``：单列分组 + 五种聚合（sum/avg/count/min/max），语义与
  Excel SUMIF/COUNTIF 对齐（非数值单元格不参与数值聚合）；
- ``unknown``：LLM 表示无法理解，服务层据此返回"无法理解"而非编造。

任何超出白名单的字段、列名或取值都会抛 :class:`DslValidationError`，
由服务层带错误反馈自动重试一次，再败则明确拒绝。
"""

from __future__ import annotations

import math
import operator
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

FILTER_OPS: tuple[str, ...] = (
    "eq",
    "ne",
    "gt",
    "ge",
    "lt",
    "le",
    "contains",
    "starts_with",
    "ends_with",
)
AGG_FUNCS: tuple[str, ...] = ("sum", "avg", "count", "min", "max")

OP_LABELS: dict[str, str] = {
    "eq": "等于",
    "ne": "不等于",
    "gt": "大于",
    "ge": "大于等于",
    "lt": "小于",
    "le": "小于等于",
    "contains": "包含",
    "starts_with": "以…开头",
    "ends_with": "以…结尾",
}
AGG_LABELS: dict[str, str] = {
    "sum": "总和",
    "avg": "平均值",
    "count": "计数",
    "min": "最小值",
    "max": "最大值",
}

# 筛选命中行数上限：超出部分只截断展示，摘要仍报告全部命中数。
MAX_FILTER_ROWS = 500

# 聚合结果统一保留 6 位小数，消掉浮点累加噪声（0.1+0.2 类），与 SUMIF 显示对齐。
_AGG_PRECISION = 6

CompareOp = Literal[
    "eq", "ne", "gt", "ge", "lt", "le", "contains", "starts_with", "ends_with"
]
AggFunc = Literal["sum", "avg", "count", "min", "max"]

_COMPARE = {
    "gt": operator.gt,
    "ge": operator.ge,
    "lt": operator.lt,
    "le": operator.le,
}


class DslValidationError(ValueError):
    """DSL 未通过白名单校验；message 同时用于模型重试反馈与用户提示。"""


class ExcelDsl(BaseModel):
    """受限查询 DSL。extra=forbid：LLM 输出任何多余字段都算校验失败。"""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["filter", "aggregate", "unknown"]
    column: str | None = None
    op: CompareOp | None = None
    value: float | bool | str | None = None
    group_by: str | None = None
    agg: AggFunc | None = None
    agg_column: str | None = None

    def validate_against(self, columns: list[str] | tuple[str, ...]) -> None:
        """按本次工作簿的表头做白名单校验；不合法抛 DslValidationError。"""
        available = "、".join(columns)
        if self.kind == "unknown":
            return
        if self.kind == "filter":
            if self.column is None or self.column not in columns:
                raise DslValidationError(
                    f"筛选列「{self.column}」不在表头里；可用列：{available}"
                )
            if self.op is None:
                raise DslValidationError(f"缺少比较方式 op；可用值：{'、'.join(FILTER_OPS)}")
            if self.value is None:
                raise DslValidationError("缺少比较值 value")
            return
        if self.group_by is None or self.group_by not in columns:
            raise DslValidationError(
                f"分组列「{self.group_by}」不在表头里；可用列：{available}"
            )
        if self.agg is None:
            raise DslValidationError(f"缺少聚合方式 agg；可用值：{'、'.join(AGG_FUNCS)}")
        if self.agg == "count":
            if self.agg_column is not None and self.agg_column not in columns:
                raise DslValidationError(
                    f"计数列「{self.agg_column}」不在表头里；可用列：{available}"
                )
            return
        if self.agg_column is None:
            raise DslValidationError(f"聚合 {self.agg} 需要指定数值列 agg_column")
        if self.agg_column not in columns:
            raise DslValidationError(
                f"聚合列「{self.agg_column}」不在表头里；可用列：{available}"
            )


class FilterRow(BaseModel):
    """筛选命中的一行：row 是 Excel 原表行号（表头为第 1 行，数据从第 2 行起）。"""

    model_config = ConfigDict(frozen=True)

    row: int
    cells: dict[str, Any]


class AggregateGroup(BaseModel):
    """一个分组：value 为聚合值（count 可为 None 语义见 execute_dsl），count 为组内行数。"""

    model_config = ConfigDict(frozen=True)

    key: str
    value: float | int | None
    count: int


class DslOutcome(BaseModel):
    """解释器输出：模板化中文摘要 + 行/组数据，全部由本地计算得出。"""

    model_config = ConfigDict(frozen=True)

    kind: Literal["filter", "aggregate"]
    rows: tuple[FilterRow, ...] = ()
    groups: tuple[AggregateGroup, ...] = ()
    matched_count: int = 0
    truncated: bool = False
    summary: str = ""


# ---------------------------------------------------------------------- 解释器


def execute_dsl(
    dsl: ExcelDsl,
    rows: list[tuple[int, dict[str, Any]]] | tuple[tuple[int, dict[str, Any]], ...],
    columns: list[str] | tuple[str, ...],
) -> DslOutcome:
    """在全量数据上执行 DSL。rows 为 (Excel 行号, {列名: 值}) 序列，只读不改。

    只执行 filter/aggregate 两种可计算原语；kind=unknown 是 LLM 的合法
    "回答"但不可执行，这里明确拒绝（服务层会据此走"无法理解"分支）。
    """
    dsl.validate_against(columns)
    if dsl.kind == "filter":
        return _execute_filter(dsl, rows)
    if dsl.kind == "aggregate":
        return _execute_aggregate(dsl, rows)
    raise DslValidationError("unknown 不是可执行的查询")


def _execute_filter(
    dsl: ExcelDsl, rows: list[tuple[int, dict[str, Any]]] | tuple[tuple[int, dict[str, Any]], ...]
) -> DslOutcome:
    assert dsl.op is not None  # validate_against 已保证
    matched = [(number, cells) for number, cells in rows if _matches(dsl, cells)]
    truncated = len(matched) > MAX_FILTER_ROWS
    shown = matched[:MAX_FILTER_ROWS]
    label = f"「{dsl.column} {OP_LABELS[dsl.op]} {_value_text(dsl.value)}」"
    summary = f"共筛选出 {len(matched)} 行{label}的数据"
    if truncated:
        summary += f"，行数较多，仅显示前 {MAX_FILTER_ROWS} 行"
    summary += "；行号为 Excel 原表行号，可直接回到表格定位。"
    return DslOutcome(
        kind="filter",
        rows=tuple(FilterRow(row=number, cells=cells) for number, cells in shown),
        matched_count=len(matched),
        truncated=truncated,
        summary=summary,
    )


def _execute_aggregate(
    dsl: ExcelDsl, rows: list[tuple[int, dict[str, Any]]] | tuple[tuple[int, dict[str, Any]], ...]
) -> DslOutcome:
    assert dsl.group_by is not None and dsl.agg is not None
    grouped: dict[str, list[dict[str, Any]]] = {}
    for _, cells in rows:
        grouped.setdefault(_group_key(cells.get(dsl.group_by)), []).append(cells)
    groups = tuple(
        AggregateGroup(key=key, value=_aggregate_value(dsl, members), count=len(members))
        for key, members in grouped.items()
    )
    target = f"「{dsl.agg_column}」的" if dsl.agg_column else ""
    summary = (
        f"已按「{dsl.group_by}」分组统计{target}{AGG_LABELS[dsl.agg]}，"
        f"共 {len(groups)} 组，与在 Excel 中使用条件汇总的结果一致。"
    )
    return DslOutcome(kind="aggregate", groups=groups, matched_count=len(rows), summary=summary)


def _aggregate_value(dsl: ExcelDsl, members: list[dict[str, Any]]) -> float | int | None:
    """组内聚合。count 统计组内全部行；其余聚合只吃可转数值的单元格（对齐 SUMIF）。"""
    assert dsl.agg is not None
    if dsl.agg == "count":
        if dsl.agg_column is None:
            return len(members)
        return sum(1 for cells in members if cells.get(dsl.agg_column) not in (None, ""))
    column = dsl.agg_column
    assert column is not None  # validate_against 已保证数值聚合必须带列
    numbers = [
        number
        for cells in members
        if (number := _to_number(cells.get(column))) is not None
    ]
    if not numbers:
        return None
    if dsl.agg == "sum":
        return _clean_number(math.fsum(numbers))
    if dsl.agg == "avg":
        return _clean_number(math.fsum(numbers) / len(numbers))
    if dsl.agg == "min":
        return _clean_number(min(numbers))
    return _clean_number(max(numbers))


def _matches(dsl: ExcelDsl, cells: dict[str, Any]) -> bool:
    cell = cells.get(dsl.column) if dsl.column is not None else None
    op = dsl.op
    value = dsl.value
    if op in _COMPARE:
        assert value is not None
        target_number = _to_number(value)
        if target_number is not None:
            actual_number = _to_number(cell)
            # 无法转数值的单元格不参与数值比较（与 SUMIF 忽略文本一致）。
            return actual_number is not None and _COMPARE[op](actual_number, target_number)
        return _COMPARE[op](_to_text(cell), _to_text(value)) is True
    if op in ("eq", "ne"):
        equal = _loosely_equal(cell, value)
        return equal if op == "eq" else not equal
    text = _to_text(cell)
    needle = _to_text(value)
    if op == "contains":
        return needle in text
    if op == "starts_with":
        return text.startswith(needle)
    if op == "ends_with":
        return text.endswith(needle)
    raise DslValidationError(f"未知的比较方式：{op}")


def _loosely_equal(cell: Any, value: Any) -> bool:
    """eq/ne 判等：数值优先按数值比（"5" 与 5 相等），否则按去空格文本比。"""
    if isinstance(cell, bool) or isinstance(value, bool):
        return isinstance(cell, bool) and isinstance(value, bool) and cell is value
    target = _to_number(value)
    if target is not None:
        actual = _to_number(cell)
        return actual is not None and actual == target
    return _to_text(cell) == _to_text(value)


def _to_number(value: Any) -> float | None:
    """把单元格/DSL 值安全转成 float；不可转（含 bool/日期/非数文本）返回 None。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, str):
        try:
            number = float(value.strip().replace(",", ""))
        except ValueError:
            return None
        return number if math.isfinite(number) else None
    return None


def _to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(_clean_number(float(value)))
    return str(value).strip()


def _value_text(value: Any) -> str:
    if value is None:
        return "（空）"
    if isinstance(value, str):
        return f"“{value.strip()}”"
    return _to_text(value)


def _group_key(value: Any) -> str:
    if value is None or (isinstance(value, str) and not value.strip()):
        return "（空）"
    return _to_text(value)


def _clean_number(number: float) -> float | int:
    rounded = round(number, _AGG_PRECISION)
    if float(rounded).is_integer():
        return int(rounded)
    return rounded
