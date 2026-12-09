"""多文档对比：选两份 docx/pdf/txt/md，按段落给出 修改/新增/删除/相同 四态结果。

- 全程只读：读文件 → 内存 diff → 返回并落历史表，绝不改动用户源文件；
- diff 用标准库 difflib 两轮算法：第一轮块级四态（autojunk=False 防合同
  重复条款误判），第二轮对 replace 块先整段相等对齐、剩余段落做字符相似度
  贪心配对（阈值 0.55：≥ 判"修改"带相似度，< 拆纯增/删）；
- 历史只写服务自己的库（document_comparisons 表），大结果回看不重算。
"""

from __future__ import annotations

import difflib
import io
import json
import os
import threading
import uuid
from collections import deque
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO, Literal

from pydantic import BaseModel, ConfigDict, Field

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.parsing.base import normalize_text
from mkb_core.service.database import ApplicationDatabase

_ALLOWED_EXTENSIONS = frozenset({".docx", ".pdf", ".txt", ".md"})
_MAX_FILE_BYTES = 20 * 1024 * 1024
_SIMILARITY_THRESHOLD = 0.55
# 单个 replace 块参与 O(n²) 相似度配对的段落上限，超过则降级为顺序配对，
# 防止极端文档（如两侧整体重排）把请求拖到分钟级。
_MAX_PAIR_SEGMENTS = 200
_SENTENCE_ENDINGS = "。！？；!?;"

DiffKind = Literal["modified", "added", "removed", "same"]


def _ends_sentence(text: str) -> bool:
    return bool(text) and text[-1] in _SENTENCE_ENDINGS


def _append_line(buffer: str, line: str) -> str:
    """拼接被硬换行拆开的段落：ASCII 词尾补空格，中文直接相连。"""
    if not buffer:
        return line
    if buffer[-1].isascii() and (buffer[-1].isalnum() or buffer[-1] in "%&)]"):
        return f"{buffer} {line}"
    return buffer + line


class DiffItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: DiffKind
    left_text: str | None = None
    right_text: str | None = None
    left_index: int | None = None  # 左文档中的段落序号（1 起）
    right_index: int | None = None
    similarity: float | None = Field(default=None, ge=0, le=1)


class CompareResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    left_path: str
    right_path: str
    left_name: str
    right_name: str
    left_paragraphs: int
    right_paragraphs: int
    modified_count: int
    added_count: int
    removed_count: int
    same_count: int
    items: tuple[DiffItem, ...]
    created_at: str


class DocumentCompareService:
    def __init__(self, database: ApplicationDatabase) -> None:
        self._database = database
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ 对比

    def compare_paths(self, left_path: str | Path, right_path: str | Path) -> CompareResult:
        """Tauri 主入口：按本地路径只读对比，文件不存在抛 FileNotFoundError。"""
        left_file = Path(left_path)
        right_file = Path(right_path)
        if not left_file.is_file():
            raise FileNotFoundError(f"文件不存在，可能已被移动或删除：{left_file}")
        if not right_file.is_file():
            raise FileNotFoundError(f"文件不存在，可能已被移动或删除：{right_file}")
        same_key = os.path.normcase
        if same_key(os.path.normpath(str(left_file))) == same_key(
            os.path.normpath(str(right_file))
        ):
            raise MkbError(ErrorCode.COMPARE_INVALID_INPUT, "两份文件是同一个文件，无需对比。")
        left = self._load_paragraphs(left_file)
        right = self._load_paragraphs(right_file)
        return self._finalize(left_file, str(left_file), left, str(right_file), right)

    def compare_uploads(self, files: Sequence[tuple[str, bytes]]) -> CompareResult:
        """浏览器联调入口：multipart 上传的恰好两份文件（文件名, 字节）。"""
        if len(files) != 2:
            raise MkbError(ErrorCode.COMPARE_INVALID_INPUT, "请恰好选择两份文件进行对比。")
        (left_name, left_bytes), (right_name, right_bytes) = files
        if not left_name.strip() or not right_name.strip():
            raise MkbError(ErrorCode.COMPARE_INVALID_INPUT, "文件名不能为空。")
        if left_bytes == right_bytes:
            raise MkbError(ErrorCode.COMPARE_INVALID_INPUT, "两份文件内容完全相同，无需对比。")
        left = self._load_paragraphs(Path(left_name), content=left_bytes)
        right = self._load_paragraphs(Path(right_name), content=right_bytes)
        return self._finalize(Path(left_name), left_name, left, right_name, right)

    def _finalize(
        self,
        display: Path,
        left_path: str,
        left: list[str],
        right_path: str,
        right: list[str],
    ) -> CompareResult:
        items = self._diff_paragraphs(left, right)
        result = CompareResult(
            id=str(uuid.uuid4()),
            left_path=left_path,
            right_path=right_path,
            left_name=display.name if display else left_path,
            right_name=Path(right_path).name,
            left_paragraphs=len(left),
            right_paragraphs=len(right),
            modified_count=sum(1 for item in items if item.kind == "modified"),
            added_count=sum(1 for item in items if item.kind == "added"),
            removed_count=sum(1 for item in items if item.kind == "removed"),
            same_count=sum(1 for item in items if item.kind == "same"),
            items=items,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._persist(result)
        return result

    # ------------------------------------------------------------------ 历史

    def list_history(self, page: int = 1, page_size: int = 20) -> dict[str, object]:
        page = max(1, page)
        page_size = max(1, min(page_size, 100))
        row = self._database.execute(
            "SELECT COUNT(*) AS total FROM document_comparisons"
        ).fetchone()
        total = int(row["total"]) if row is not None else 0
        rows = self._database.execute(
            "SELECT id, left_path, right_path, left_name, right_name, left_paragraphs, "
            "right_paragraphs, modified_count, added_count, removed_count, same_count, "
            "created_at FROM document_comparisons "
            "ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            (page_size, (page - 1) * page_size),
        ).fetchall()
        return {
            "items": [dict(row) for row in rows],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    def get(self, compare_id: str) -> dict[str, object] | None:
        row = self._database.execute(
            "SELECT * FROM document_comparisons WHERE id = ?", (compare_id,)
        ).fetchone()
        if row is None:
            return None
        payload = dict(row)
        payload["items"] = json.loads(str(payload.pop("result_json")))
        return payload

    def _persist(self, result: CompareResult) -> None:
        payload = json.dumps(
            [item.model_dump(mode="json") for item in result.items], ensure_ascii=False
        )
        with self._lock:
            self._database.execute(
                """
                INSERT INTO document_comparisons(
                    id, left_path, right_path, left_name, right_name,
                    left_paragraphs, right_paragraphs,
                    modified_count, added_count, removed_count, same_count,
                    result_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result.id,
                    result.left_path,
                    result.right_path,
                    result.left_name,
                    result.right_name,
                    result.left_paragraphs,
                    result.right_paragraphs,
                    result.modified_count,
                    result.added_count,
                    result.removed_count,
                    result.same_count,
                    payload,
                    result.created_at,
                ),
            )

    # ------------------------------------------------------------------ 提取

    def _load_paragraphs(self, path: Path, *, content: bytes | None = None) -> list[str]:
        suffix = path.suffix.lower()
        if suffix not in _ALLOWED_EXTENSIONS:
            raise MkbError(
                ErrorCode.UNSUPPORTED_FORMAT,
                f"暂不支持对比 “{suffix or path.name}” 类型文件，请选择 docx / pdf / txt / md。",
            )
        size = len(content) if content is not None else path.stat().st_size
        if size > _MAX_FILE_BYTES:
            raise MkbError(
                ErrorCode.COMPARE_INVALID_INPUT,
                f"文件超过 {_MAX_FILE_BYTES // (1024 * 1024)} MB 上限：{path.name}",
            )
        if suffix in {".txt", ".md"}:
            if content is None:
                try:
                    content = path.read_bytes()
                except OSError as error:
                    raise MkbError(
                        ErrorCode.SOURCE_UNREADABLE, f"无法读取文件：{path.name}"
                    ) from error
            return self._extract_text_bytes(path.name, content)
        if suffix == ".docx":
            source: str | BinaryIO = (
                io.BytesIO(content) if content is not None else str(path)
            )
            return self._extract_docx(source, path.name)
        return self._extract_pdf(
            io.BytesIO(content) if content is not None else path, path.name
        )

    def _extract_text_bytes(self, name: str, raw: bytes) -> list[str]:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                # 中文 Windows 记事本默认 ANSI（GBK/cp936，标准库内置编解码）回退一次。
                text = raw.decode("gbk")
            except UnicodeDecodeError as error:
                raise MkbError(
                    ErrorCode.SOURCE_UNREADABLE,
                    f"无法读取 {name}：既不是 UTF-8 也不是 GBK 编码的文本。",
                ) from error
        # txt/md 按空行分段：空行之间视为一个段落，段内硬换行按语言拼接。
        paragraphs: list[str] = []
        buffer = ""
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                if buffer:
                    paragraphs.append(buffer)
                    buffer = ""
                continue
            buffer = _append_line(buffer, stripped)
        if buffer:
            paragraphs.append(buffer)
        return [normalize_text(p) for p in paragraphs if normalize_text(p)]

    @staticmethod
    def _extract_docx(source: str | BinaryIO, name: str) -> list[str]:
        try:
            from docx import Document as DocxDocument

            document = DocxDocument(source)
        except Exception as error:
            raise MkbError(
                ErrorCode.SOURCE_UNREADABLE, f"无法读取 Word 文档：{name}"
            ) from error
        # 已知边界：页眉页脚与表格不参与对比，只取正文段落。
        return [
            normalized
            for paragraph in document.paragraphs
            if (normalized := normalize_text(paragraph.text))
        ]

    @staticmethod
    def _extract_pdf(source: Path | BinaryIO, name: str) -> list[str]:
        try:
            from pypdf import PdfReader

            reader = PdfReader(source)
        except Exception as error:
            raise MkbError(
                ErrorCode.SOURCE_UNREADABLE, f"无法读取 PDF：{name}"
            ) from error
        paragraphs: list[str] = []
        buffer = ""
        parse_errors = 0
        first_error = ""
        for page in reader.pages:
            try:
                text = page.extract_text() or ""
            except Exception as error:
                parse_errors += 1
                first_error = first_error or str(error)[:120]
                continue  # 单页提取失败不致命，其余页照常参与对比
            for line in text.splitlines():
                stripped = line.strip()
                if not stripped:
                    continue  # PDF 提取文本的空行不可靠，不作为分段依据
                if buffer and _ends_sentence(buffer) and len(buffer) >= 20:
                    paragraphs.append(buffer)
                    buffer = ""
                buffer = _append_line(buffer, stripped)
        if buffer:
            paragraphs.append(buffer)
        if not paragraphs:
            if parse_errors and parse_errors == len(reader.pages):
                raise MkbError(
                    ErrorCode.SOURCE_UNREADABLE,
                    f"未能解析 {name} 的内容（{first_error}）；文件可能已损坏或格式特殊。",
                )
            raise MkbError(
                ErrorCode.SOURCE_UNREADABLE,
                f"未能从 {name} 提取到文本，它可能是扫描件；请先完成文字识别（OCR）再对比。",
            )
        return [normalize_text(p) for p in paragraphs]

    # ------------------------------------------------------------------ diff

    @staticmethod
    def _diff_paragraphs(
        left: Sequence[str],
        right: Sequence[str],
        *,
        threshold: float = _SIMILARITY_THRESHOLD,
        max_pair_segments: int = _MAX_PAIR_SEGMENTS,
    ) -> tuple[DiffItem, ...]:
        """两轮 diff：块级四态 + replace 块内精细配对，输出保持阅读序单调。"""
        matcher = difflib.SequenceMatcher(a=list(left), b=list(right), autojunk=False)
        items: list[DiffItem] = []
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                items.extend(
                    DiffItem(
                        kind="same",
                        left_text=left[i],
                        right_text=right[j],
                        left_index=i + 1,
                        right_index=j + 1,
                        similarity=1.0,
                    )
                    for i, j in zip(range(i1, i2), range(j1, j2), strict=False)
                )
            elif tag == "delete":
                items.extend(
                    DiffItem(kind="removed", left_text=left[i], left_index=i + 1)
                    for i in range(i1, i2)
                )
            elif tag == "insert":
                items.extend(
                    DiffItem(kind="added", right_text=right[j], right_index=j + 1)
                    for j in range(j1, j2)
                )
            else:
                items.extend(
                    DocumentCompareService._resolve_replace(
                        left, right, i1, i2, j1, j2, threshold, max_pair_segments
                    )
                )
        return tuple(items)

    @staticmethod
    def _resolve_replace(
        left: Sequence[str],
        right: Sequence[str],
        i1: int,
        i2: int,
        j1: int,
        j2: int,
        threshold: float,
        max_pair_segments: int,
    ) -> list[DiffItem]:
        left_block = list(left[i1:i2])
        right_block = list(right[j1:j2])

        # 第一轮：整段完全相等的段落按出现顺序保序对齐。
        pending_right: dict[str, deque[int]] = {}
        for offset, text in enumerate(right_block):
            pending_right.setdefault(text, deque()).append(offset)
        equal_pairs: dict[int, int] = {}
        taken_right: set[int] = set()
        for li, text in enumerate(left_block):
            candidates = pending_right.get(text)
            while candidates:
                rj = candidates.popleft()
                if rj not in taken_right:
                    equal_pairs[li] = rj
                    taken_right.add(rj)
                    break

        remaining_left = [i for i in range(len(left_block)) if i not in equal_pairs]
        remaining_right = [j for j in range(len(right_block)) if j not in taken_right]

        # 第二轮：剩余段落按字符相似度贪心配对；超大块降级为顺序配对保护。
        similar_pairs: dict[int, tuple[int, float]] = {}
        if remaining_left and remaining_right:
            if (
                len(remaining_left) > max_pair_segments
                or len(remaining_right) > max_pair_segments
            ):
                for li, rj in zip(remaining_left, remaining_right, strict=False):
                    score = difflib.SequenceMatcher(
                        None, left_block[li], right_block[rj]
                    ).ratio()
                    if score >= threshold:
                        similar_pairs[li] = (rj, score)
            else:
                scored = sorted(
                    (
                        (
                            difflib.SequenceMatcher(
                                None, left_block[li], right_block[rj]
                            ).ratio(),
                            li,
                            rj,
                        )
                        for li in remaining_left
                        for rj in remaining_right
                    ),
                    key=lambda entry: (-entry[0], entry[1], entry[2]),
                )
                used_left: set[int] = set()
                used_right: set[int] = set()
                for score, li, rj in scored:
                    if score < threshold:
                        break
                    if li in used_left or rj in used_right:
                        continue
                    similar_pairs[li] = (rj, score)
                    used_left.add(li)
                    used_right.add(rj)

        paired_by_right = {rj: li for li, rj in equal_pairs.items()}
        paired_by_right.update({rj: li for li, (rj, _) in similar_pairs.items()})
        # 新增段落插入的位置：右侧顺序中下一个“已配对段落”所对应的左侧序号。
        rights_sorted = sorted(paired_by_right)
        entries: list[tuple[float, float, DiffItem]] = []
        for li, rj in equal_pairs.items():
            entries.append(
                (
                    float(li),
                    float(rj),
                    DiffItem(
                        kind="same",
                        left_text=left_block[li],
                        right_text=right_block[rj],
                        left_index=i1 + li + 1,
                        right_index=j1 + rj + 1,
                        similarity=1.0,
                    ),
                )
            )
        for li, (rj, score) in similar_pairs.items():
            entries.append(
                (
                    float(li),
                    float(rj),
                    DiffItem(
                        kind="modified",
                        left_text=left_block[li],
                        right_text=right_block[rj],
                        left_index=i1 + li + 1,
                        right_index=j1 + rj + 1,
                        similarity=round(score, 3),
                    ),
                )
            )
        for li in remaining_left:
            if li in similar_pairs:
                continue
            entries.append(
                (
                    float(li),
                    -1.0,
                    DiffItem(
                        kind="removed",
                        left_text=left_block[li],
                        left_index=i1 + li + 1,
                    ),
                )
            )
        for rj in remaining_right:
            if rj in paired_by_right:
                continue
            anchor = next(
                (paired_by_right[value] for value in rights_sorted if value > rj),
                len(left_block) + 0.5,
            )
            entries.append(
                (
                    anchor - 0.25,
                    float(rj),
                    DiffItem(
                        kind="added",
                        right_text=right_block[rj],
                        right_index=j1 + rj + 1,
                    ),
                )
            )
        entries.sort(key=lambda entry: (entry[0], entry[1]))
        return [entry[2] for entry in entries]
