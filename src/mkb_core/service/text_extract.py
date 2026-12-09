"""文本提取服务：图片 OCR + 音频/视频 ASR 转写 + Word/PDF 导出。

后台线程串行处理队列（OCR 毫秒级排队、ASR 每文件单独处理），
进度通过 DB 轮询暴露（1s 前端轮询，不依赖 SSE/WS）。
"""

from __future__ import annotations

import json
import logging
import queue
import sqlite3
import threading
import uuid
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import cast

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.service.asr_engine import AsrEngine
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.ocr_engine import ocr_image

_LOGGER = logging.getLogger(__name__)

_KEEP_DAYS = 30

STATUS_TRANSITIONS = {
    "pending": ("running", "cancelled"),
    "running": ("done", "failed", "cancelled"),
}


class TextExtractService:
    def __init__(
        self, database: ApplicationDatabase, data_dir: Path, generation: object | None = None
    ) -> None:
        self._database = database
        self._data_dir = data_dir
        self._generation = generation
        self._asr = AsrEngine(data_dir)
        self._queue: queue.Queue[str] = queue.Queue()
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None

    # ------------------------------------------------------------------ 生命周期

    def start(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._stop_event.clear()
        self._recover_running()
        self._worker = threading.Thread(target=self._run, name="mkb-text-extract", daemon=True)
        self._worker.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._worker is not None:
            self._worker.join(timeout=5.0)

    def _recover_running(self) -> None:
        rows = self._database.execute(
            "SELECT id FROM text_extracts WHERE status = 'running'"
        ).fetchall()
        for row in rows:
            self._database.execute(
                "UPDATE text_extracts SET status = 'failed', error = '服务重启，任务中断。'"
                " WHERE id = ?",
                (row["id"],),
            )

    # ------------------------------------------------------------------ 提交

    def submit(self, paths: list[str]) -> list[dict[str, object]]:
        now = datetime.now(UTC).isoformat()
        jobs: list[dict[str, object]] = []
        for path in paths:
            path = path.strip()
            if not path:
                continue
            file_path = Path(path)
            ext = file_path.suffix.lower()
            if ext in (".png", ".jpg", ".jpeg", ".bmp", ".webp"):
                kind = "image"
            elif ext in (".mp3", ".wav", ".m4a", ".ogg", ".flac"):
                kind = "audio"
            elif ext in (".mp4", ".mkv", ".avi", ".mov", ".flv", ".webm"):
                kind = "video"
            else:
                raise MkbError(
                    ErrorCode.TEXT_EXTRACT_FAILED,
                    f"{file_path.name}：不支持的格式（支持 图片/音频/视频 常见格式）。",
                )
            if not file_path.exists():
                raise MkbError(ErrorCode.TEXT_EXTRACT_FAILED, f"文件不存在：{path}")
            job_id = str(uuid.uuid4())
            self._database.execute(
                """
                INSERT INTO text_extracts(
                    id, kind, source_path, engine, status, progress,
                    text_json, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, 'pending', 0, '[]', ?, ?)
                """,
                (job_id, kind, str(file_path.resolve()), "", now, now),
            )
            self._queue.put(job_id)
            jobs.append(self.get(job_id))
        return jobs

    # ------------------------------------------------------------------ 查询

    def list_jobs(self) -> list[dict[str, object]]:
        rows = self._database.execute(
            "SELECT * FROM text_extracts ORDER BY created_at DESC"
        ).fetchall()
        return [self._job_payload(row) for row in rows]

    def get(self, job_id: str) -> dict[str, object]:
        row = self._database.execute(
            "SELECT * FROM text_extracts WHERE id = ?", (job_id,)
        ).fetchone()
        return self._job_payload(row) if row else {}

    @staticmethod
    def _job_payload(row: sqlite3.Row) -> dict[str, object]:
        values = dict(row)
        values["segments"] = json.loads(str(values.pop("text_json") or "[]"))
        return values

    # ------------------------------------------------------------------ 控制

    def cancel(self, job_id: str) -> dict[str, object]:
        job = self._database.execute(
            "SELECT status FROM text_extracts WHERE id = ?", (job_id,)
        ).fetchone()
        if not job:
            raise MkbError(ErrorCode.TEXT_EXTRACT_FAILED, "任务不存在。")
        if job["status"] in ("pending", "running"):
            self._database.execute(
                "UPDATE text_extracts SET status = 'cancelled', updated_at = ? WHERE id = ?",
                (datetime.now(UTC).isoformat(), job_id),
            )
        return self.get(job_id)

    def delete(self, job_id: str) -> None:
        self._database.execute("DELETE FROM text_extracts WHERE id = ?", (job_id,))

    # ------------------------------------------------------------------ 导出

    def export_docx(self, job_ids: list[str]) -> bytes:
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Pt

        doc = Document()
        style = doc.styles["Normal"]
        font = style.font
        font.name = "微软雅黑"
        font.size = Pt(10.5)
        for job_id in job_ids:
            job = self.get(job_id)
            if not job:
                continue
            kind_text = {
                "image": "图片识别", "audio": "音频转写", "video": "视频转写"
            }.get(str(job["kind"]), "")
            name = Path(str(job["source_path"])).name
            # 标题
            heading = doc.add_heading(f"{name} · {kind_text}", level=1)
            heading.alignment = WD_ALIGN_PARAGRAPH.LEFT
            doc.add_paragraph(f"来源：{job['source_path']}\n提取时间：{job['updated_at']}")
            doc.add_paragraph()
            segments = cast("list[dict[str, str]]", job.get("segments", []))
            if segments:
                for seg in segments:
                    start = seg.get("start", "")
                    end = seg.get("end", "")
                    text = seg.get("text", "")
                    if start and end:
                        doc.add_paragraph(f"[{start} - {end}] {text}")
                    else:
                        # 无时间戳 → 图片 OCR 或纯文本行
                        doc.add_paragraph(text)
            else:
                doc.add_paragraph("（本次未提取到文字内容）")
            doc.add_paragraph()
        buffer = BytesIO()
        doc.save(buffer)
        return buffer.getvalue()

    def export_pdf(self, job_ids: list[str]) -> bytes:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

        for font_path in (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"):
            if Path(font_path).exists():
                pdfmetrics.registerFont(TTFont("CJK", font_path))
                break
        else:
            raise MkbError(ErrorCode.TEXT_EXTRACT_FAILED, "未找到中文字体，无法生成 PDF。")

        buffer = BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, topMargin=36, bottomMargin=36)
        style = ParagraphStyle("body", fontName="CJK", fontSize=10, leading=16)
        story = []
        for job_id in job_ids:
            job = self.get(job_id)
            if not job:
                continue
            segments = cast("list[dict[str, str]]", job.get("segments", []))
            text_block = "\n\n".join(
                (
                    f"[{seg.get('start', '')} - {seg.get('end', '')}] {seg.get('text', '')}"
                    if seg.get("start")
                    else seg.get("text", "")
                )
                for seg in segments
            ) or "（本次未提取到文字内容）"
            story.append(Paragraph(f"<b>{Path(str(job['source_path'])).name}</b>", style))
            story.append(
                Paragraph(
                    f"来源：{job['source_path']}",
                    ParagraphStyle("meta", fontName="CJK", fontSize=8, textColor=colors.grey),
                )
            )
            story.append(Spacer(1, 10))
            story.append(Paragraph(text_block.replace("\n", "<br/>"), style))
            story.append(Spacer(1, 18))
        doc.build(story)
        return buffer.getvalue()

    # ------------------------------------------------------------------ worker

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                job_id = self._queue.get(timeout=1.0)
            except queue.Empty:
                continue
            try:
                self._process(job_id)
            except Exception as error:
                _LOGGER.exception("文本提取失败: %s", job_id)
                self._database.execute(
                    "UPDATE text_extracts SET status='failed', error=? WHERE id=?",
                    (str(error)[:500], job_id),
                )

    def _process(self, job_id: str) -> None:
        now = datetime.now(UTC).isoformat()
        row = self._database.execute(
            "SELECT kind, source_path FROM text_extracts WHERE id = ? AND status = 'pending'",
            (job_id,),
        ).fetchone()
        if row is None:
            return
        kind = str(row["kind"])
        path = Path(str(row["source_path"]))
        self._database.execute(
            "UPDATE text_extracts SET status='running', progress=10, updated_at=? WHERE id=?",
            (now, job_id),
        )
        segments: list[dict[str, str]] = []
        engine = ""
        if kind == "image":
            engine = "RapidOCR"
            text = ocr_image(path)
            if text:
                segments = [{"text": line} for line in text.splitlines()]
            else:
                segments = [{"text": "（OCR 未识别到文字内容）"}]
        else:
            if not self._asr.is_ready():
                self._database.execute(
                    "UPDATE text_extracts SET status='running', progress=15, updated_at=?"
                    " WHERE id=?",
                    (datetime.now(UTC).isoformat(), job_id),
                )
                try:
                    self._asr.ensure_model()
                except Exception as error:
                    self._database.execute(
                        "UPDATE text_extracts SET status='failed', error=? WHERE id=?",
                        (str(error)[:500], job_id),
                    )
                    return
            engine = "Whisper-small"
            segments = self._asr.transcribe(path)
            if not segments:
                segments = [{"text": "（未识别到语音内容）"}]
        self._database.execute(
            "UPDATE text_extracts SET status='done', progress=100, engine=?, text_json=?,"
            " updated_at=? WHERE id=?",
            (
                engine,
                json.dumps(segments, ensure_ascii=False),
                datetime.now(UTC).isoformat(),
                job_id,
            ),
        )
        self._cleanup_old()
        return None

    def _cleanup_old(self) -> None:
        cutoff = (date.today() - timedelta(days=_KEEP_DAYS)).isoformat()
        self._database.execute(
            "DELETE FROM text_extracts WHERE created_at < ? AND status != 'running'",
            (cutoff,),
        )