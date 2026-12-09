"""批量重命名：先预览、再确认、可撤销，绝不覆盖已有文件。

安全约定：

- 只改文件名，不移动目录、不改扩展名、不改文件内容；
- 预览阶段就检查非法字符、Windows 保留名、同批次重名、目标已存在；
- 执行时再次校验，冲突项跳过并说明原因，绝不覆盖任何文件；
- 每次成功执行都会写入 ``rename_operations``，可一键撤销。

命名规则按「查找替换 -> 大小写 -> 日期 -> 序号 -> 前后缀」顺序应用，
序号按选择顺序递增；扩展名始终保留。
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.ocr_correction import validate_windows_filename

RenameStatus = Literal["ready", "unchanged", "conflict", "invalid"]
AppliedStatus = Literal["renamed", "skipped", "failed"]

_DATE_TOKEN = re.compile(r"%[Yymd]")
_ALLOWED_DATE_CHARS = re.compile(r"^[0-9%Yymd._\-年月日/]+$")
_DATE_SOURCE = Literal["modified", "today"]


class RenameRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    find: str = Field(default="", max_length=80)
    replace: str = Field(default="", max_length=80)
    prefix: str = Field(default="", max_length=80)
    suffix: str = Field(default="", max_length=80)
    numbering: bool = False
    number_start: int = Field(default=1, ge=1, le=99_999)
    number_step: int = Field(default=1, ge=1, le=9_999)
    number_digits: int = Field(default=2, ge=1, le=6)
    number_position: Literal["prefix", "suffix"] = "suffix"
    number_separator: str = Field(default="_", max_length=8)
    date_prefix: bool = False
    date_format: str = Field(default="%Y%m%d", max_length=20)
    date_source: _DATE_SOURCE = "modified"
    case: Literal["keep", "lower", "upper"] = "keep"
    collapse_spaces: bool = True

    @field_validator("date_format")
    @classmethod
    def _validate_date_format(cls, value: str) -> str:
        if not value:
            return "%Y%m%d"
        if not _ALLOWED_DATE_CHARS.match(value):
            raise ValueError("日期格式只支持 %Y %y %m %d 和 - _ . 等分隔符")
        return value


class RenamePreviewItem(BaseModel):
    model_config = ConfigDict(frozen=True)
    source_path: str
    original_name: str
    new_name: str
    status: RenameStatus
    reason: str = ""


class RenamePreview(BaseModel):
    model_config = ConfigDict(frozen=True)
    items: tuple[RenamePreviewItem, ...]
    ready_count: int = Field(ge=0)
    unchanged_count: int = Field(ge=0)
    conflict_count: int = Field(ge=0)
    invalid_count: int = Field(ge=0)
    can_apply: bool


class RenameAppliedItem(BaseModel):
    model_config = ConfigDict(frozen=True)
    source_path: str
    original_name: str
    new_name: str
    status: AppliedStatus
    reason: str = ""


class RenameApplyResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    rename_id: str
    renamed_count: int = Field(ge=0)
    skipped_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    items: tuple[RenameAppliedItem, ...]
    message: str


class RenameUndoResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    rename_id: str
    restored_count: int = Field(ge=0)
    skipped_count: int = Field(ge=0)
    items: tuple[RenameAppliedItem, ...]
    message: str


class RenameOperationSummary(BaseModel):
    """一次已执行的重命名，用于撤销入口的历史列表。"""

    model_config = ConfigDict(frozen=True)
    id: str
    created_at: datetime
    undone: bool
    file_count: int = Field(ge=0)
    folder: str
    names: tuple[str, ...]


class BatchRenameService:
    def __init__(self, database: ApplicationDatabase) -> None:
        self._database = database

    # ------------------------------------------------------------------ 预览

    def preview(self, paths: list[str], rule: RenameRule) -> RenamePreview:
        items = _build_items(paths, rule)
        ready = sum(1 for item in items if item.status == "ready")
        return RenamePreview(
            items=tuple(items),
            ready_count=ready,
            unchanged_count=sum(1 for item in items if item.status == "unchanged"),
            conflict_count=sum(1 for item in items if item.status == "conflict"),
            invalid_count=sum(1 for item in items if item.status == "invalid"),
            can_apply=ready > 0,
        )

    # ------------------------------------------------------------------ 执行

    def apply(self, paths: list[str], rule: RenameRule) -> RenameApplyResult:
        preview = self.preview(paths, rule)
        if preview.ready_count == 0:
            raise MkbError(
                ErrorCode.FILE_TOOL_INVALID_INPUT,
                "没有可重命名的文件。请调整规则，或先解决预览里的冲突与非法名称。",
            )

        applied: list[RenameAppliedItem] = []
        operations: list[dict[str, str]] = []
        for item in preview.items:
            if item.status != "ready":
                applied.append(
                    RenameAppliedItem(
                        source_path=item.source_path,
                        original_name=item.original_name,
                        new_name=item.new_name,
                        status="skipped",
                        reason=item.reason
                        or (
                            "新名称与原名称相同"
                            if item.status == "unchanged"
                            else "未通过预览检查"
                        ),
                    )
                )
                continue

            source = Path(item.source_path)
            target = source.with_name(item.new_name)
            conflict = _execution_conflict(source, target)
            if conflict is not None:
                applied.append(
                    RenameAppliedItem(
                        source_path=item.source_path,
                        original_name=item.original_name,
                        new_name=item.new_name,
                        status="failed",
                        reason=conflict,
                    )
                )
                continue
            try:
                _safe_rename(source, target)
            except OSError as error:
                applied.append(
                    RenameAppliedItem(
                        source_path=item.source_path,
                        original_name=item.original_name,
                        new_name=item.new_name,
                        status="failed",
                        reason=f"系统拒绝重命名：{error}",
                    )
                )
                continue
            applied.append(
                RenameAppliedItem(
                    source_path=item.source_path,
                    original_name=item.original_name,
                    new_name=item.new_name,
                    status="renamed",
                )
            )
            operations.append(
                {"source": str(source), "target": str(target)}
            )

        rename_id = str(uuid4())
        if operations:
            self._database.execute(
                """
                INSERT INTO rename_operations(id, items_json, created_at, undone)
                VALUES (?, ?, ?, 0)
                """,
                (
                    rename_id,
                    json.dumps(operations, ensure_ascii=False),
                    datetime.now().astimezone().isoformat(),
                ),
            )
            # 历史只用于撤销，保留最近 500 条足够，避免表无限增长。
            self._database.execute(
                """
                DELETE FROM rename_operations
                WHERE id NOT IN (
                    SELECT id FROM rename_operations ORDER BY created_at DESC LIMIT 500
                )
                """
            )

        renamed = sum(1 for item in applied if item.status == "renamed")
        skipped = sum(1 for item in applied if item.status == "skipped")
        failed = sum(1 for item in applied if item.status == "failed")
        parts = [f"已重命名 {renamed} 个文件"]
        if skipped:
            parts.append(f"跳过 {skipped} 个")
        if failed:
            parts.append(f"失败 {failed} 个")
        if renamed:
            parts.append("可在下方撤销本次重命名")
        return RenameApplyResult(
            rename_id=rename_id,
            renamed_count=renamed,
            skipped_count=skipped,
            failed_count=failed,
            items=tuple(applied),
            message="，".join(parts) + "。",
        )

    # ------------------------------------------------------------------ 撤销

    def undo(self, rename_id: str) -> RenameUndoResult:
        row = self._database.execute(
            "SELECT * FROM rename_operations WHERE id = ?", (rename_id,)
        ).fetchone()
        if row is None:
            raise MkbError(ErrorCode.FILE_TOOL_INVALID_INPUT, "找不到这次重命名记录。")
        if int(row["undone"]) == 1:
            raise MkbError(ErrorCode.FILE_TOOL_INVALID_INPUT, "这次重命名已经撤销过了。")
        try:
            operations = json.loads(str(row["items_json"]))
        except json.JSONDecodeError as error:
            raise MkbError(
                ErrorCode.FILE_TOOL_FAILED, "重命名记录已损坏，无法撤销。"
            ) from error

        restored = 0
        skipped = 0
        items: list[RenameAppliedItem] = []
        for operation in reversed(operations):
            target = Path(str(operation.get("target", "")))
            source = Path(str(operation.get("source", "")))
            if not source.name or not target.name:
                skipped += 1
                continue
            if not target.is_file():
                skipped += 1
                items.append(
                    RenameAppliedItem(
                        source_path=str(target),
                        original_name=target.name,
                        new_name=source.name,
                        status="skipped",
                        reason="文件已不在重命名后的位置",
                    )
                )
                continue
            if source.exists() and not _same_file_name(source, target):
                skipped += 1
                items.append(
                    RenameAppliedItem(
                        source_path=str(target),
                        original_name=target.name,
                        new_name=source.name,
                        status="skipped",
                        reason="原文件名已被其他文件占用",
                    )
                )
                continue
            try:
                _safe_rename(target, source)
            except OSError as error:
                skipped += 1
                items.append(
                    RenameAppliedItem(
                        source_path=str(target),
                        original_name=target.name,
                        new_name=source.name,
                        status="failed",
                        reason=f"系统拒绝恢复：{error}",
                    )
                )
                continue
            restored += 1
            items.append(
                RenameAppliedItem(
                    source_path=str(target),
                    original_name=target.name,
                    new_name=source.name,
                    status="renamed",
                )
            )

        self._database.execute(
            "UPDATE rename_operations SET undone = 1 WHERE id = ?", (rename_id,)
        )
        parts = [f"已恢复 {restored} 个文件名"]
        if skipped:
            parts.append(f"跳过 {skipped} 个")
        return RenameUndoResult(
            rename_id=rename_id,
            restored_count=restored,
            skipped_count=skipped,
            items=tuple(items),
            message="，".join(parts) + "。",
        )

    # ------------------------------------------------------------------ 历史

    def list_operations(self, limit: int = 10) -> list[RenameOperationSummary]:
        """列出最近的重命名记录，供页面上的“撤销”入口使用。"""
        safe_limit = max(1, min(limit, 50))
        rows = self._database.execute(
            """
            SELECT id, items_json, created_at, undone
            FROM rename_operations
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (safe_limit,),
        ).fetchall()
        summaries: list[RenameOperationSummary] = []
        for row in rows:
            try:
                operations = json.loads(str(row["items_json"]))
            except json.JSONDecodeError:
                continue
            targets = [
                str(operation.get("target", ""))
                for operation in operations
                if operation.get("target")
            ]
            if not targets:
                continue
            names = [Path(target).name for target in targets]
            summaries.append(
                RenameOperationSummary(
                    id=str(row["id"]),
                    created_at=datetime.fromisoformat(str(row["created_at"])),
                    undone=bool(int(row["undone"])),
                    file_count=len(names),
                    folder=str(Path(targets[0]).parent),
                    names=tuple(names[:3]),
                )
            )
        return summaries


# ---------------------------------------------------------------------- 规则实现


def _build_items(paths: list[str], rule: RenameRule) -> list[RenamePreviewItem]:
    items: list[RenamePreviewItem] = []
    used: dict[tuple[str, str], int] = {}
    sequence = 0
    for raw in paths:
        source = Path(raw).expanduser()
        if not source.is_file():
            items.append(
                RenamePreviewItem(
                    source_path=raw,
                    original_name=source.name,
                    new_name="",
                    status="invalid",
                    reason="文件不存在，可能已被移动",
                )
            )
            continue

        sequence += 1
        proposed = _apply_rule(source, sequence, rule)
        reason = validate_windows_filename(proposed)
        if reason is not None:
            items.append(
                RenamePreviewItem(
                    source_path=str(source),
                    original_name=source.name,
                    new_name=proposed,
                    status="invalid",
                    reason=reason,
                )
            )
            continue

        target = source.with_name(proposed)
        if source.name == proposed:
            items.append(
                RenamePreviewItem(
                    source_path=str(source),
                    original_name=source.name,
                    new_name=proposed,
                    status="unchanged",
                    reason="新名称与原名称相同",
                )
            )
            continue

        if target.exists() and not _same_file_name(source, target):
            items.append(
                RenamePreviewItem(
                    source_path=str(source),
                    original_name=source.name,
                    new_name=proposed,
                    status="conflict",
                    reason="目标文件已存在，不会覆盖",
                )
            )
            continue

        key = (str(source.parent).casefold(), proposed.casefold())
        used[key] = used.get(key, 0) + 1
        items.append(
            RenamePreviewItem(
                source_path=str(source),
                original_name=source.name,
                new_name=proposed,
                status="ready",
            )
        )

    # 同批次重名：所有重复项都标记为冲突，避免“先到先得”的意外。
    for index, item in enumerate(items):
        if item.status != "ready":
            continue
        key = (str(Path(item.source_path).parent).casefold(), item.new_name.casefold())
        if used.get(key, 0) <= 1:
            continue
        items[index] = item.model_copy(
            update={
                "status": "conflict",
                "reason": "与同批次里的其他文件重名",
            }
        )
    return items


def _apply_rule(source: Path, sequence: int, rule: RenameRule) -> str:
    stem = source.stem
    extension = source.suffix
    name = stem

    if rule.find:
        name = name.replace(rule.find, rule.replace)
    if rule.collapse_spaces:
        name = re.sub(r"\s+", " ", name).strip()
    if rule.case == "lower":
        name = name.lower()
    elif rule.case == "upper":
        name = name.upper()

    if rule.date_prefix:
        stamp = datetime.fromtimestamp(
            source.stat().st_mtime if rule.date_source == "modified" else datetime.now().timestamp()
        ).strftime(rule.date_format)
        name = f"{stamp}_{name}" if name else stamp

    if rule.numbering:
        number = rule.number_start + (sequence - 1) * rule.number_step
        label = f"{number:0{rule.number_digits}d}"
        separator = rule.number_separator
        if rule.number_position == "prefix":
            name = f"{label}{separator}{name}" if name else label
        else:
            name = f"{name}{separator}{label}" if name else label

    name = f"{rule.prefix}{name}{rule.suffix}"
    return f"{name}{extension}"


def _same_file_name(left: Path, right: Path) -> bool:
    return str(left).casefold() == str(right).casefold()


def _execution_conflict(source: Path, target: Path) -> str | None:
    if not source.is_file():
        return "源文件已不存在"
    if target.exists() and not _same_file_name(source, target):
        return "目标文件已存在，不会覆盖"
    return None


def _safe_rename(source: Path, target: Path) -> None:
    """大小写改名需要经过临时名，否则 Windows 会认为目标已存在。"""
    if source.name != target.name and _same_file_name(source, target):
        temporary = source.with_name(f"{source.name}.mkb-rename-tmp")
        counter = 1
        while temporary.exists():
            temporary = source.with_name(f"{source.name}.mkb-rename-tmp{counter}")
            counter += 1
        os.rename(source, temporary)
        os.rename(temporary, target)
        return
    os.rename(source, target)
