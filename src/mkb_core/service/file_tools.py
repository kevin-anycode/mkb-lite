"""文件工具箱：合并/拆分/压缩 PDF、PDF 转 Word、图片 OCR、基础表格提取。

所有操作都只读取输入文件，结果写到 MKB 数据目录下的 `toolbox/`，文件名带
随机目录，绝不覆盖或移动原文件。PDF 转 Word/表格提取是“文字版”转换，
复杂排版、扫描件需要先用 OCR。
"""

from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import zipfile
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.service.batch_rename import (
    BatchRenameService,
    RenameApplyResult,
    RenameOperationSummary,
    RenamePreview,
    RenameRule,
    RenameUndoResult,
)
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.ocr_correction import OcrCorrection, correct_ocr_pages

ToolName = Literal[
    "merge_pdf",
    "split_pdf",
    "compress_pdf",
    "pdf_to_word",
    "image_to_text",
    "pdf_table_to_excel",
    "scan_correct",
    "batch_rename",
]

IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".webp"})
# 扫描 PDF 的 OCR 是逐页执行的同步操作，限制页数避免一次请求卡住几分钟。
MAX_OCR_PAGES = 30
OCR_IMAGE_MAX_SIDE = 2_200
MIN_TEXT_LAYER_CHARS = 8


class ToolResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    tool: str
    output_path: str | None
    output_name: str | None
    size_bytes: int
    message: str
    created_at: datetime


class ScanCorrectionResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    job: ToolResult
    source_kind: Literal["image", "pdf"]
    page_count: int
    processed_pages: int
    correction: OcrCorrection


class FileToolsService:
    def __init__(self, database: ApplicationDatabase, root: Path) -> None:
        self._database = database
        self._root = root / "toolbox"
        self._root.mkdir(parents=True, exist_ok=True)
        self._renames = BatchRenameService(database)

    # ------------------------------------------------------------------ 查询

    def list_recent(self, limit: int = 12) -> list[ToolResult]:
        rows = self._database.execute(
            "SELECT * FROM tool_jobs ORDER BY created_at DESC LIMIT ?",
            (max(1, min(limit, 50)),),
        )
        return [self._from_row(row) for row in rows]

    def get(self, job_id: str) -> ToolResult:
        row = self._database.execute(
            "SELECT * FROM tool_jobs WHERE id = ?", (job_id,)
        ).fetchone()
        if row is None:
            raise KeyError(job_id)
        return self._from_row(row)

    # ------------------------------------------------------------------ 操作

    def merge_pdfs(self, paths: list[str], output_name: str | None = None) -> ToolResult:
        from pypdf import PdfReader, PdfWriter

        sources = self._pdf_sources(paths, minimum=2)
        writer = PdfWriter()
        for source in sources:
            try:
                reader = PdfReader(str(source))
                for page in reader.pages:
                    writer.add_page(page)
            except Exception as error:
                raise MkbError(
                    ErrorCode.FILE_TOOL_FAILED, f"{source.name} 无法读取：{error}"
                ) from error
        output = self._output_path(output_name or "合并结果", ".pdf")
        with output.open("wb") as stream:
            writer.write(stream)
        return self._record(
            "merge_pdf",
            [str(path) for path in sources],
            output,
            f"已合并 {len(sources)} 个 PDF。原文件未改动。",
        )

    def split_pdf(self, path: str, output_name: str | None = None) -> ToolResult:
        from pypdf import PdfReader, PdfWriter

        source = self._pdf_sources([path], minimum=1)[0]
        reader = PdfReader(str(source))
        if not reader.pages:
            raise MkbError(ErrorCode.FILE_TOOL_INVALID_INPUT, "这个 PDF 没有页面。")
        output = self._output_path(output_name or f"{source.stem}-拆分", ".zip")
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for index, page in enumerate(reader.pages, start=1):
                writer = PdfWriter()
                writer.add_page(page)
                payload = BytesIO()
                writer.write(payload)
                archive.writestr(f"{source.stem}-{index:03d}.pdf", payload.getvalue())
        return self._record(
            "split_pdf",
            [str(source)],
            output,
            f"已按页拆成 {len(reader.pages)} 个 PDF，打包为 ZIP。原文件未改动。",
        )

    def compress_pdf(self, path: str, output_name: str | None = None) -> ToolResult:
        from pypdf import PdfReader, PdfWriter

        source = self._pdf_sources([path], minimum=1)[0]
        output = self._output_path(output_name or f"{source.stem}-压缩", ".pdf")
        reader = PdfReader(str(source))
        writer = PdfWriter()
        for page in reader.pages:
            with contextlib.suppress(Exception):
                page.compress_content_streams()
            writer.add_page(page)
        with contextlib.suppress(Exception):
            writer.compress_identical_objects()
        with output.open("wb") as stream:
            writer.write(stream)
        before = source.stat().st_size
        after = output.stat().st_size
        saved = max(0, before - after)
        return self._record(
            "compress_pdf",
            [str(source)],
            output,
            f"原文件 {before / 1024:.0f} KB，结果 {after / 1024:.0f} KB，"
            f"节省 {saved / 1024:.0f} KB。原文件未改动。",
        )

    def pdf_to_word(self, path: str, output_name: str | None = None) -> ToolResult:
        from docx import Document
        from pypdf import PdfReader

        source = self._pdf_sources([path], minimum=1)[0]
        reader = PdfReader(str(source))
        document = Document()
        document.add_heading(source.stem, level=1)
        document.add_paragraph("由 MKB 文件工具箱从 PDF 提取文字生成；复杂排版可能变化。")
        for index, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            document.add_heading(f"第 {index} 页", level=2)
            document.add_paragraph(text or "（本页没有可提取的文字，可能是扫描件。）")
        output = self._output_path(output_name or source.stem, ".docx")
        document.save(str(output))
        return self._record(
            "pdf_to_word",
            [str(source)],
            output,
            "已生成可编辑的 Word 文字版；扫描件请先做 OCR。原文件未改动。",
        )

    def image_to_text(self, path: str, output_name: str | None = None) -> ToolResult:
        from mkb_core.service.ocr_engine import ocr_image

        source = self._source(path)
        if source.suffix.lower() not in {".png", ".jpg", ".jpeg", ".bmp", ".webp"}:
            raise MkbError(ErrorCode.FILE_TOOL_INVALID_INPUT, "请选择 PNG/JPG/BMP/WebP 图片。")
        try:
            text = ocr_image(source)
        except Exception as error:
            raise MkbError(ErrorCode.FILE_TOOL_FAILED, f"图片识别失败：{error}") from error
        output = self._output_path(output_name or f"{source.stem}-文字", ".txt")
        output.write_text(text or "（没有识别到文字）", encoding="utf-8")
        return self._record(
            "image_to_text",
            [str(source)],
            output,
            "已识别图片文字并保存为 TXT。原文件未改动。",
        )

    def correct_scan(
        self,
        path: str,
        output_name: str | None = None,
        extra_rules: list[tuple[str, str]] | None = None,
    ) -> ScanCorrectionResult:
        """识别扫描件文字并做本地规则纠错，结果另存为 TXT。"""
        source = self._source(path)
        suffix = source.suffix.lower()
        if suffix in IMAGE_EXTENSIONS:
            pages = [self._ocr_file(source)]
            source_kind: Literal["image", "pdf"] = "image"
            page_count = 1
        elif suffix == ".pdf":
            pages, page_count = self._read_pdf_text(source)
            source_kind = "pdf"
        else:
            raise MkbError(
                ErrorCode.FILE_TOOL_INVALID_INPUT,
                "请选择 PNG/JPG/BMP/WebP 图片或 PDF 扫描件。",
            )

        combined = "\n\n".join(page for page in pages if page.strip())
        if not combined.strip():
            raise MkbError(
                ErrorCode.FILE_TOOL_INVALID_INPUT,
                "没有识别到文字。请换一张更清晰的扫描件，或确认 PDF 没有加密。",
            )

        correction = correct_ocr_pages(pages, extra_rules=extra_rules or ())
        output = self._output_path(output_name or f"{source.stem}-纠错", ".txt")
        output.write_text(correction.corrected_text, encoding="utf-8")

        processed = len(pages)
        message = (
            f"已识别 {correction.stats.characters_before} 字，"
            f"修正 {correction.stats.changed_lines} 行；原文件未改动。"
        )
        if source_kind == "pdf" and page_count > processed:
            message += f" 共 {page_count} 页，为保证响应速度只处理了前 {processed} 页。"
        job = self._record(
            "scan_correct",
            [str(source)],
            output,
            message,
        )
        return ScanCorrectionResult(
            job=job,
            source_kind=source_kind,
            page_count=page_count,
            processed_pages=processed,
            correction=correction,
        )

    def preview_batch_rename(
        self, paths: list[str], rule: RenameRule
    ) -> RenamePreview:
        return self._renames.preview(paths, rule)

    def apply_batch_rename(
        self, paths: list[str], rule: RenameRule
    ) -> RenameApplyResult:
        result = self._renames.apply(paths, rule)
        self._record_action("batch_rename", paths, result.message)
        return result

    def undo_batch_rename(self, rename_id: str) -> RenameUndoResult:
        return self._renames.undo(rename_id)

    def list_batch_rename_operations(self, limit: int = 10) -> list[RenameOperationSummary]:
        return self._renames.list_operations(limit=limit)

    def pdf_table_to_excel(self, path: str, output_name: str | None = None) -> ToolResult:
        from openpyxl import Workbook
        from pypdf import PdfReader

        source = self._pdf_sources([path], minimum=1)[0]
        reader = PdfReader(str(source))
        workbook = Workbook()
        sheet = workbook.active
        assert sheet is not None  # Workbook() 必带一个默认工作表
        sheet.title = "提取结果"
        sheet.append(["页码", "内容"])
        found = 0
        for page_number, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            for line in text.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                # 尽量按制表符/两个以上空格切成单元格；识别不到就整行放入。
                cells = [part.strip() for part in re.split(r"\t+|\s{2,}", stripped) if part.strip()]
                sheet.append([page_number, *cells])
                found += 1
        output = self._output_path(output_name or f"{source.stem}-表格", ".xlsx")
        workbook.save(str(output))
        return self._record(
            "pdf_table_to_excel",
            [str(source)],
            output,
            f"已提取 {found} 行文字到 Excel；表格线复杂时建议人工核对。原文件未改动。",
        )

    # ------------------------------------------------------------------ 内部

    def _ocr_file(self, source: Path) -> str:
        from mkb_core.service.ocr_engine import ocr_image

        try:
            return ocr_image(source)
        except Exception as error:
            raise MkbError(
                ErrorCode.FILE_TOOL_FAILED, f"{source.name} 识别失败：{error}"
            ) from error

    def _read_pdf_text(self, source: Path) -> tuple[list[str], int]:
        """读取 PDF 每页文字；没有文字层的页尝试 OCR 内嵌图片。"""
        from pypdf import PdfReader

        try:
            reader = PdfReader(str(source))
            total = len(reader.pages)
        except Exception as error:
            raise MkbError(
                ErrorCode.FILE_TOOL_FAILED, f"{source.name} 无法读取：{error}"
            ) from error

        pages: list[str] = []
        for page in reader.pages[:MAX_OCR_PAGES]:
            try:
                text = (page.extract_text() or "").strip()
            except Exception:
                text = ""
            if len(text) < MIN_TEXT_LAYER_CHARS:
                ocr_text = self._ocr_pdf_page_images(page)
                if len(ocr_text.strip()) > len(text):
                    text = ocr_text.strip()
            pages.append(text)
        return pages, total

    def _ocr_pdf_page_images(self, page: object) -> str:
        """OCR 扫描 PDF 页面里的内嵌图片（通常整页就是一张扫描图）。"""
        import numpy as np
        from PIL import Image

        from mkb_core.service.ocr_engine import ocr_array

        try:
            images = list(page.images)  # type: ignore[attr-defined]
        except Exception:
            return ""
        texts: list[str] = []
        for image_file in images[:3]:
            payload = getattr(image_file, "data", b"")
            if not payload:
                continue
            try:
                with Image.open(BytesIO(payload)) as image:
                    converted = image.convert("RGB")
                    if max(converted.size) > OCR_IMAGE_MAX_SIDE:
                        converted.thumbnail(
                            (OCR_IMAGE_MAX_SIDE, OCR_IMAGE_MAX_SIDE)
                        )
                    array = np.ascontiguousarray(np.asarray(converted))
                texts.append(ocr_array(array))
            except Exception:
                continue
        return "\n".join(text for text in texts if text.strip())

    def _source(self, path: str) -> Path:
        source = Path(path).expanduser()
        if not source.is_file():
            raise MkbError(ErrorCode.FILE_TOOL_INVALID_INPUT, "文件不存在，可能已被移动。")
        return source.resolve()

    def _pdf_sources(self, paths: list[str], *, minimum: int) -> list[Path]:
        if len(paths) < minimum:
            raise MkbError(
                ErrorCode.FILE_TOOL_INVALID_INPUT,
                f"请至少选择 {minimum} 个文件。",
            )
        sources = [self._source(path) for path in paths]
        if any(source.suffix.lower() != ".pdf" for source in sources):
            raise MkbError(ErrorCode.FILE_TOOL_INVALID_INPUT, "这个工具只支持 PDF 文件。")
        return sources

    def _output_path(self, name: str, extension: str) -> Path:
        safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", name).strip(" .") or "结果"
        safe = safe[:80]
        day = datetime.now(UTC).strftime("%Y%m%d")
        folder = self._root / day / uuid4().hex[:12]
        folder.mkdir(parents=True, exist_ok=False)
        return folder / f"{safe}{extension}"

    def _record_action(self, tool: str, inputs: list[str], message: str) -> None:
        """记录没有输出文件的操作（例如批量重命名），供“最近处理”回看。"""
        self._database.execute(
            """
            INSERT INTO tool_jobs(
                id, tool, input_paths_json, output_path, output_name,
                size_bytes, message, created_at
            ) VALUES (?, ?, ?, NULL, NULL, 0, ?, ?)
            """,
            (
                str(uuid4()),
                tool,
                json.dumps(inputs, ensure_ascii=False),
                message,
                datetime.now(UTC).isoformat(),
            ),
        )

    def _record(
        self, tool: str, inputs: list[str], output: Path, message: str
    ) -> ToolResult:
        job_id = str(uuid4())
        now = datetime.now(UTC).isoformat()
        self._database.execute(
            """
            INSERT INTO tool_jobs(
                id, tool, input_paths_json, output_path, output_name,
                size_bytes, message, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                job_id,
                tool,
                json.dumps(inputs, ensure_ascii=False),
                str(output),
                output.name,
                output.stat().st_size,
                message,
                now,
            ),
        )
        return self.get(job_id)

    @staticmethod
    def _from_row(row: sqlite3.Row) -> ToolResult:
        return ToolResult(
            id=str(row["id"]),
            tool=str(row["tool"]),
            output_path=None if row["output_path"] is None else str(row["output_path"]),
            output_name=None if row["output_name"] is None else str(row["output_name"]),
            size_bytes=int(row["size_bytes"]),
            message=str(row["message"]),
            created_at=datetime.fromisoformat(str(row["created_at"])),
        )
