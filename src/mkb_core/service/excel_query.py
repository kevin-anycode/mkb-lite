"""Excel 自然语言查数服务：NL → 受限 DSL → 本地解释器 → 行号/数值 + 模板摘要。

链路（设计文档 §功能4）：LLM 只做 NL→DSL 翻译（temperature=0 + json_object
由生成通道强制），数值计算全部在 :mod:`mkb_core.service.excel_dsl` 的本地
解释器完成，摘要模板化——行号与数值天然不可编造。

四态一律返回结果对象（HTTP 200，前端单一渲染路径）：

- ``filter``     筛选命中行，带 Excel 原表行号；
- ``aggregate``  分组聚合，数值与 Excel 条件汇总一致；
- ``unknown``    无法理解（LLM 明确说不懂 / 两次输出都过不了白名单校验），
                 给出可用列名建议，绝不编造数字；
- ``unavailable`` 生成通道不可用（未注入 / 模型未装 / 调用失败），友好文案。

Excel 全程 ``read_only=True, data_only=True`` 只读，绝不写回用户文件。
"""

from __future__ import annotations

import json
import logging
import math
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from openpyxl import load_workbook
from pydantic import BaseModel, ConfigDict, ValidationError

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.generation.answer import _extract_json_object
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.excel_dsl import DslValidationError, ExcelDsl, execute_dsl

_LOGGER = logging.getLogger(__name__)

_ALLOWED_EXTENSION = ".xlsx"
_MAX_FILE_BYTES = 20 * 1024 * 1024
# 大表保护：只物化前 N 行数据参与计算（万行表远在限内），超出即截断并提示。
_MAX_DATA_ROWS = 50_000
# 只送"表头 + 每列 2 个示例值 + 行数 + sheet 名"进 prompt，几十 tokens。
_SAMPLE_VALUES_PER_COLUMN = 2
_SAMPLE_ROWS = 3
_MAX_QUESTION_LENGTH = 2_000

_UNKNOWN_SUMMARY = "无法理解这个问题。为了不给编造的数字，本次不作答。"
_UNKNOWN_HINT = "可以换成更明确的问法，例如「筛选金额大于 5000 的行」或「按地区汇总金额」。"
_UNAVAILABLE_SUMMARY = "本机问答模型暂不可用，无法理解表格问题。"
_UNAVAILABLE_NOTICE = "可在「设置 → 本机 AI」安装本地模型，或配置云端模型后重试。"
_CHANNEL_NOTICE = "模型通道暂时无法访问，请稍后重试。"

_SYSTEM_PROMPT = """你是 Excel 表格查数助手。只把用户的自然语言问题翻译成受限 JSON 查询，
绝不计算任何数值，也不回答表格之外的问题。
可用列名（column / group_by / agg_column 必须逐字取自这里）：{columns}
只能输出一个 JSON 对象，三选一：
{{"kind":"filter","column":"列名","op":"eq|ne|gt|ge|lt|le|contains|starts_with|ends_with",
 "value":数值或文本}}
{{"kind":"aggregate","group_by":"列名","agg":"sum|avg|count|min|max",
 "agg_column":"数值列名或 null"}}
{{"kind":"unknown"}}
判断规则：
- 等于/是/为 → eq；不等于/不是 → ne；大于/超过 → gt；不低于 → ge；小于/低于 → lt；
  不超过 → le；包含/含有 → contains；以…开头 → starts_with；以…结尾 → ends_with。
- 汇总/总计/一共 → sum；平均 → avg；有多少行/几笔 → count；最高/最大 → max；最低/最小 → min。
- 问题与这张表无关、所需列不存在、或含义不明确时，只返回 {{"kind":"unknown"}}。
- 除 JSON 外不要输出任何文字；宁可 unknown 也不要猜测。"""

_RETRY_SUFFIX = """
上次输出未通过校验（{error}）。请严格按系统规则重新输出一个合法 JSON，不要输出任何其他文字。"""


class ExcelCellRow(BaseModel):
    """筛选命中行：row 为 Excel 原表行号（表头为第 1 行，数据从第 2 行起）。"""

    model_config = ConfigDict(frozen=True)

    row: int
    cells: dict[str, Any]


class ExcelGroupRow(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    value: float | int | None
    count: int


class ExcelQueryResult(BaseModel):
    """四态统一结果。understood=False 时 rows/groups 恒为空——绝不携带编造数字。"""

    model_config = ConfigDict(frozen=True)

    kind: Literal["filter", "aggregate", "unknown", "unavailable"]
    question: str
    file_name: str
    sheet: str | None = None
    understood: bool = False
    columns: tuple[str, ...] = ()
    rows: tuple[ExcelCellRow, ...] = ()
    groups: tuple[ExcelGroupRow, ...] = ()
    matched_count: int = 0
    summary: str = ""
    engine: str | None = None
    notice: str | None = None


@dataclass(frozen=True)
class _ExcelSchema:
    """结构化读表结果：表头列名 + 全量数据行（Excel 行号 → 单元格字典）。"""

    sheet: str
    columns: tuple[str, ...]
    samples: tuple[tuple[str, tuple[Any, ...]], ...]
    rows: tuple[tuple[int, dict[str, Any]], ...]
    row_count: int
    notices: tuple[str, ...] = ()


class ExcelQueryService:
    def __init__(
        self,
        database: ApplicationDatabase,
        generation: Any | None = None,
        *,
        timeout_seconds: float = 120.0,
    ) -> None:
        """generation 为共用问答通道（RoutingGenerationClient），None 即四态中的 unavailable。"""
        self._database = database
        self._generation = generation
        self._timeout_seconds = timeout_seconds
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ 提问

    def query(self, path: str | Path, question: str) -> ExcelQueryResult:
        """主入口：读表 → LLM 翻译 DSL（失败带反馈重试 1 次）→ 本地执行 → 落历史。"""
        normalized = self._normalize_question(question)
        file_path, file_name = self._validate_path(path)
        schema = self._read_schema(file_path)
        result = self._ask(file_path.name, normalized, schema)
        self._persist(result, file_path, file_name)
        return result

    def query_with_dsl(
        self,
        path: str | Path,
        dsl: ExcelDsl | dict[str, Any],
        *,
        question: str = "",
    ) -> ExcelQueryResult:
        """跳过 LLM 直接执行给定 DSL（黄金集确定性断言入口，见 test_excel_golden.py）。"""
        parsed = ExcelDsl.model_validate(dsl) if isinstance(dsl, dict) else dsl
        file_path, file_name = self._validate_path(path)
        schema = self._read_schema(file_path)
        result = self._from_dsl(parsed, question, file_name, schema, engine=None, cloud_error=None)
        self._persist(result, file_path, file_name)
        return result

    # ------------------------------------------------------------------ 历史

    def list_history(self, page: int = 1, page_size: int = 20) -> dict[str, object]:
        page = max(1, page)
        page_size = max(1, min(page_size, 100))
        row = self._database.execute("SELECT COUNT(*) AS total FROM excel_queries").fetchone()
        total = int(row["total"]) if row is not None else 0
        rows = self._database.execute(
            "SELECT id, file_name, question, kind, sheet, understood, summary, engine, "
            "created_at FROM excel_queries ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            (page_size, (page - 1) * page_size),
        ).fetchall()
        return {
            "items": [self._history_item(item) for item in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    @staticmethod
    def _history_item(row: Any) -> dict[str, object]:
        return {
            "id": row["id"],
            "file_name": row["file_name"],
            "question": row["question"],
            "kind": row["kind"],
            "sheet": row["sheet"],
            "understood": bool(row["understood"]),
            "summary": row["summary"],
            "engine": row["engine"],
            "created_at": row["created_at"],
        }

    # ------------------------------------------------------------------ 四态

    def _ask(self, file_name: str, question: str, schema: _ExcelSchema) -> ExcelQueryResult:
        if self._generation is None:
            return self._unavailable(file_name, question, schema, None)
        columns = list(schema.columns)
        system = _SYSTEM_PROMPT.format(columns="、".join(columns))
        user = json.dumps(
            {
                "sheet": schema.sheet,
                "row_count": schema.row_count,
                "columns": [
                    {"name": name, "samples": list(samples)} for name, samples in schema.samples
                ],
                "question": question,
            },
            ensure_ascii=False,
        )
        feedback: str | None = None
        for _ in range(2):
            payload = user if feedback is None else user + _RETRY_SUFFIX.format(error=feedback)
            try:
                raw = self._generation.complete(system, payload, self._timeout_seconds)
            except MkbError as error:
                if error.code is ErrorCode.MODEL_NOT_INSTALLED:
                    return self._unavailable(file_name, question, schema, _UNAVAILABLE_NOTICE)
                return self._unavailable(file_name, question, schema, str(error))
            except Exception:
                _LOGGER.exception("Excel 查数模型调用失败")
                return self._unavailable(file_name, question, schema, _CHANNEL_NOTICE)
            dsl, feedback = self._parse_dsl(raw, columns)
            if dsl is not None:
                engine = getattr(self._generation, "last_engine", None)
                cloud_error = getattr(self._generation, "last_cloud_error", None)
                return self._from_dsl(dsl, question, file_name, schema, engine, cloud_error)
        # 首次 + 反馈重试都没得到合法 DSL：明确"无法理解"，绝不猜。
        _LOGGER.warning("Excel 查数 DSL 两次解析失败，问题：%s", question)
        return self._unknown(file_name, question, schema)

    def _from_dsl(
        self,
        dsl: ExcelDsl,
        question: str,
        file_name: str,
        schema: _ExcelSchema,
        engine: str | None,
        cloud_error: str | None,
    ) -> ExcelQueryResult:
        if dsl.kind == "unknown":
            return self._unknown(file_name, question, schema)
        outcome = execute_dsl(dsl, list(schema.rows), list(schema.columns))
        notice = f"{cloud_error}本次由本机模型完成。" if engine == "local" and cloud_error else None
        if schema.notices:
            joined = " ".join(schema.notices)
            notice = f"{notice} {joined}".strip() if notice else joined
        shared: dict[str, Any] = {
            "question": question,
            "file_name": file_name,
            "sheet": schema.sheet,
            "understood": True,
            "columns": schema.columns,
            "matched_count": outcome.matched_count,
            "engine": engine,
            "notice": notice,
        }
        if outcome.kind == "filter":
            return ExcelQueryResult(
                kind="filter",
                rows=tuple(ExcelCellRow(row=item.row, cells=item.cells) for item in outcome.rows),
                summary=outcome.summary,
                **shared,
            )
        return ExcelQueryResult(
            kind="aggregate",
            groups=tuple(
                ExcelGroupRow(key=item.key, value=item.value, count=item.count)
                for item in outcome.groups
            ),
            summary=outcome.summary,
            **shared,
        )

    def _unknown(self, file_name: str, question: str, schema: _ExcelSchema) -> ExcelQueryResult:
        columns_hint = "、".join(schema.columns) if schema.columns else "（未识别到列）"
        notice = " ".join(schema.notices) if schema.notices else None
        return ExcelQueryResult(
            kind="unknown",
            question=question,
            file_name=file_name,
            sheet=schema.sheet,
            understood=False,
            columns=schema.columns,
            summary=f"{_UNKNOWN_SUMMARY}{_UNKNOWN_HINT}当前可用列：{columns_hint}。",
            notice=notice,
        )

    def _unavailable(
        self,
        file_name: str,
        question: str,
        schema: _ExcelSchema,
        notice: str | None,
    ) -> ExcelQueryResult:
        notices = [notice or _UNAVAILABLE_NOTICE, *schema.notices]
        return ExcelQueryResult(
            kind="unavailable",
            question=question,
            file_name=file_name,
            sheet=schema.sheet,
            understood=False,
            columns=schema.columns,
            summary=_UNAVAILABLE_SUMMARY,
            notice=" ".join(notices),
        )

    @staticmethod
    def _parse_dsl(raw: str, columns: list[str]) -> tuple[ExcelDsl | None, str | None]:
        """解析 + 白名单校验。返回 (DSL, None) 或 (None, 反馈错误文本)。"""
        try:
            data = json.loads(_extract_json_object(raw))
        except json.JSONDecodeError as error:
            return None, f"输出不是合法 JSON（{error.msg}）"
        if not isinstance(data, dict):
            return None, "输出不是 JSON 对象"
        try:
            dsl = ExcelDsl.model_validate(data)
            dsl.validate_against(columns)
        except ValidationError as error:
            return None, str(error.errors()[0].get("msg", "结构不合法"))
        except DslValidationError as error:
            return None, str(error)
        return dsl, None

    # ------------------------------------------------------------------ 输入校验

    @staticmethod
    def _normalize_question(question: str) -> str:
        normalized = (question or "").strip()
        if not normalized:
            raise MkbError(ErrorCode.EXCEL_QUERY_INVALID_INPUT, "问题不能为空。")
        if len(normalized) > _MAX_QUESTION_LENGTH:
            raise MkbError(
                ErrorCode.EXCEL_QUERY_INVALID_INPUT,
                f"问题请控制在 {_MAX_QUESTION_LENGTH} 字以内。",
            )
        return normalized

    @staticmethod
    def _validate_path(path: str | Path) -> tuple[Path, str]:
        file_path = Path(path)
        if not str(file_path).strip():
            raise MkbError(ErrorCode.EXCEL_QUERY_INVALID_INPUT, "请先选择一个 .xlsx 工作簿。")
        suffix = file_path.suffix.lower()
        if suffix == ".xls":
            raise MkbError(
                ErrorCode.EXCEL_FILE_INVALID,
                "暂不支持旧版 .xls 格式，请先在 Excel 中另存为 .xlsx 再试。",
            )
        if suffix != _ALLOWED_EXTENSION:
            raise MkbError(
                ErrorCode.EXCEL_FILE_INVALID,
                f"仅支持 .xlsx 工作簿，当前选择的是「{file_path.name}」。",
            )
        if not file_path.is_file():
            raise FileNotFoundError(f"文件不存在，可能已被移动或删除：{file_path}")
        if file_path.stat().st_size > _MAX_FILE_BYTES:
            raise MkbError(
                ErrorCode.EXCEL_QUERY_INVALID_INPUT,
                f"文件超过 {_MAX_FILE_BYTES // (1024 * 1024)} MB 上限：{file_path.name}",
            )
        return file_path, file_path.name

    # ------------------------------------------------------------------ 读表

    def _read_schema(self, path: Path) -> _ExcelSchema:
        """结构化读表（范式照抄 parsing/xlsx.py，但保留列结构与 Excel 原表行号）。"""
        try:
            workbook = load_workbook(path, read_only=True, data_only=True)
        except Exception as error:
            raise MkbError(
                ErrorCode.EXCEL_FILE_INVALID,
                f"无法读取工作簿：{path.name}，请确认是有效的 .xlsx 文件。",
            ) from error
        try:
            worksheets = workbook.worksheets
            if not worksheets:
                raise MkbError(ErrorCode.EXCEL_FILE_INVALID, "工作簿里没有任何工作表。")
            sheet = worksheets[0]
            notices: list[str] = []
            if len(worksheets) > 1:
                notices.append(
                    f"工作簿包含 {len(worksheets)} 个工作表，本次只查询第一个「{sheet.title}」。"
                )
            first_row = sheet.min_row if sheet.min_row is not None else 1
            rows_iter = sheet.iter_rows(values_only=True)
            header_offset: int | None = None
            header: tuple[Any, ...] | None = None
            for offset, values in enumerate(rows_iter):
                if any(value is not None and str(value).strip() for value in values):
                    header_offset = offset
                    header = values
                    break
            if header is None or header_offset is None:
                raise MkbError(
                    ErrorCode.EXCEL_FILE_INVALID,
                    f"没有在「{path.name}」里识别到表头行；合并单元格或多级表头暂不支持。",
                )
            header_row_number = first_row + header_offset
            columns: list[str] = []
            positions: list[int] = []
            used: set[str] = set()
            for position, cell in enumerate(header):
                if cell is None or not str(cell).strip():
                    continue
                name = str(cell).strip()
                unique, suffix_number = name, 2
                while unique in used:
                    unique = f"{name}_{suffix_number}"
                    suffix_number += 1
                used.add(unique)
                columns.append(unique)
                positions.append(position)
            if not columns:
                raise MkbError(
                    ErrorCode.EXCEL_FILE_INVALID,
                    f"「{path.name}」的表头行是空的，无法确定可用列。",
                )
            samples: list[list[Any]] = [[] for _ in columns]
            data_rows: list[tuple[int, dict[str, Any]]] = []
            truncated = False
            for offset, values in enumerate(
                rows_iter, start=header_row_number + 1 - first_row
            ):
                if len(data_rows) >= _MAX_DATA_ROWS:
                    truncated = True
                    break
                if all(
                    value is None or (isinstance(value, str) and not value.strip())
                    for value in values
                ):
                    continue  # 数据区中间的整行空行跳过，行号计数不受影响
                cells = {
                    name: _json_value(values[position])
                    for name, position in zip(columns, positions, strict=True)
                    if values[position] is not None
                }
                data_rows.append((first_row + offset, cells))
                if len(data_rows) <= _SAMPLE_ROWS:
                    for index, name in enumerate(columns):
                        if len(samples[index]) >= _SAMPLE_VALUES_PER_COLUMN:
                            continue
                        value = cells.get(name)
                        if value is not None:
                            samples[index].append(value)
            if truncated:
                notices.append(f"数据超过 {_MAX_DATA_ROWS} 行，本次只统计前 {_MAX_DATA_ROWS} 行。")
            return _ExcelSchema(
                sheet=sheet.title,
                columns=tuple(columns),
                samples=tuple(zip(columns, (tuple(item) for item in samples), strict=True)),
                rows=tuple(data_rows),
                row_count=len(data_rows),
                notices=tuple(notices),
            )
        finally:
            workbook.close()

    # ------------------------------------------------------------------ 持久化

    def _persist(self, result: ExcelQueryResult, file_path: Path, file_name: str) -> None:
        payload = json.dumps(result.model_dump(mode="json"), ensure_ascii=False)
        columns_json = json.dumps(list(result.columns), ensure_ascii=False)
        with self._lock:
            self._database.execute(
                """
                INSERT INTO excel_queries(
                    id, file_path, file_name, question, kind, sheet, understood,
                    columns_json, result_json, engine, summary, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    str(file_path),
                    file_name,
                    result.question,
                    result.kind,
                    result.sheet,
                    1 if result.understood else 0,
                    columns_json,
                    payload,
                    result.engine,
                    result.summary,
                    datetime.now(UTC).isoformat(),
                ),
            )


def _json_value(value: Any) -> Any:
    """单元格值 → JSON 安全值：日期时间转文本、去 Decimal/NaN，其余原样保留。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, Decimal):
        value = float(value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, datetime):
        if value.hour == value.minute == value.second == value.microsecond == 0:
            return value.date().isoformat()
        return value.isoformat(sep=" ")
    if hasattr(value, "isoformat"):  # date / time
        return value.isoformat()
    return value
