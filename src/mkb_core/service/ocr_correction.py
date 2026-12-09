"""扫描件 OCR 文字纠错（本地确定性规则，不调用大模型）。

设计目标：只做“能解释、可回退”的修正，绝不生成原文没有的内容：

1. 字符层：去零宽字符、把全角英文字母/数字转半角、统一各类空白。
2. 排版层：去掉汉字之间被 OCR 误插的空格，把中文语境里的半角标点
   改成全角，合并重复标点。
3. 词句层：用一份保守的常见 OCR 错字表纠正“己经 / 末来 / 合问”等
   高频错字；用户也可以追加自己的“错词 -> 正确词”规则。
4. 版面层：多页扫描件里跨页重复的页眉页脚会被识别并删除。

每条修正都以「行」为单位记录原句与结果，前端可以逐条核对；所有规则
都在本机执行，不上传文件，也不改写原文件。
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field

_CJK_RANGE = "\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_CJK = f"[{_CJK_RANGE}]"
_CJK_SPACE = re.compile(f"(?<={_CJK})[ \t]+(?={_CJK})")
_CJK_BEFORE_PUNCT = re.compile(f"(?<={_CJK})[ \t]+(?=[，。！？；：、）】》”’])")
_CJK_AFTER_OPEN = re.compile(f"(?<=[（【《“‘])[ \t]+(?={_CJK})")
_SPACE_BEFORE_CJK_PUNCT = re.compile("[ \t]+(?=[，。！？；：、）】》])")
_FULLWIDTH_ALNUM = re.compile(r"[\uff10-\uff19\uff21-\uff3a\uff41-\uff5a]")
_FULLWIDTH_SYMBOLS = str.maketrans(
    {
        "\uff0d": "-",
        "\uff3f": "_",
        "\uff20": "@",
        "\uff0b": "+",
        "\uff1d": "=",
        "\uff05": "%",
        "\uff03": "#",
        "\uff06": "&",
    }
)
_ZERO_WIDTH = re.compile(r"[\ufeff\u200b-\u200f\u202a-\u202e\u2060]")
_WHITESPACE = re.compile(r"[ \t\u00a0\u2000-\u200a\u202f\u205f\u3000]+")
_DUPLICATE_PUNCT = re.compile(r"([，。！？；：、])(?:[ \t]*\1)+")
_MIXED_PUNCT = (
    ("，,", "，"),
    (",，", "，"),
    ("。.", "。"),
    (".。", "。"),
    ("；;", "；"),
    (";；", "；"),
    ("：:", "："),
    (":：", "："),
    ("！!", "！"),
    ("!！", "！"),
    ("？?", "？"),
    ("?？", "？"),
)
_INVALID_NAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

# 只收“上下文足够明确”的 OCR 高频错字，避免把正确写法改坏。
_COMMON_OCR_ERRORS: tuple[tuple[str, str], ...] = (
    ("己经", "已经"),
    ("自已", "自己"),
    ("以经", "已经"),
    ("末来", "未来"),
    ("末能", "未能"),
    ("末必", "未必"),
    ("末端", "末端"),
    ("因该", "应该"),
    ("即然", "既然"),
    ("签定", "签订"),
    ("做为", "作为"),
    ("按装", "安装"),
    ("既使", "即使"),
    ("合问", "合同"),
    ("项日", "项目"),
    ("公同", "公司"),
    ("金颁", "金额"),
    ("日朋", "日期"),
    ("时问", "时间"),
    ("地扯", "地址"),
    ("要术", "要求"),
    ("需耍", "需要"),
    ("联系力式", "联系方式"),
    ("以末", "以来"),
    ("未端", "末端"),
)

_KIND_LABELS = {
    "characters": "异常字符",
    "fullwidth": "全角英文/数字",
    "whitespace": "多余空格",
    "punctuation": "标点格式",
    "common_error": "常见错字",
    "extra_rule": "自定义词表",
    "repeated_header": "重复页眉页脚",
}


class CorrectionChange(BaseModel):
    model_config = ConfigDict(frozen=True)
    # 0 表示整篇级别的改动（例如删除跨页重复页眉）。
    line: int = Field(ge=0)
    before: str
    after: str
    kinds: tuple[str, ...]


class CorrectionStats(BaseModel):
    model_config = ConfigDict(frozen=True)
    lines: int = Field(ge=0)
    changed_lines: int = Field(ge=0)
    characters_before: int = Field(ge=0)
    characters_after: int = Field(ge=0)
    kinds: dict[str, int] = Field(default_factory=dict)


class OcrCorrection(BaseModel):
    model_config = ConfigDict(frozen=True)
    original_text: str
    corrected_text: str
    changes: tuple[CorrectionChange, ...]
    stats: CorrectionStats


def correct_ocr_text(
    text: str,
    *,
    extra_rules: Sequence[tuple[str, str]] = (),
) -> OcrCorrection:
    """纠错单段 OCR 文本。"""
    return correct_ocr_pages([text], extra_rules=extra_rules)


def correct_ocr_pages(
    pages: Sequence[str],
    *,
    extra_rules: Sequence[tuple[str, str]] = (),
) -> OcrCorrection:
    """纠错多页 OCR 文本，并删除跨页重复的页眉页脚。"""
    normalized_pages = [_normalize_newlines(page) for page in pages]
    clean_pages, header_changes = _drop_repeated_edges(normalized_pages)

    original_text = "\n\n".join(normalized_pages)
    lines: list[str] = []
    for page_index, page in enumerate(clean_pages):
        if page_index:
            lines.append("")
        lines.extend(page.split("\n"))

    changes: list[CorrectionChange] = list(header_changes)
    corrected_lines: list[str] = []
    kinds: Counter[str] = Counter()
    for index, line in enumerate(lines, start=1):
        corrected, applied = _correct_line(line, extra_rules)
        corrected_lines.append(corrected)
        if applied:
            changes.append(
                CorrectionChange(
                    line=index,
                    before=line,
                    after=corrected,
                    kinds=tuple(applied),
                )
            )
            for kind in applied:
                kinds[kind] += 1

    corrected_text = "\n".join(corrected_lines)
    for _change in header_changes:
        kinds["repeated_header"] += 1
    return OcrCorrection(
        original_text=original_text,
        corrected_text=corrected_text,
        changes=tuple(changes),
        stats=CorrectionStats(
            lines=len(lines),
            changed_lines=len([c for c in changes if c.line > 0]),
            characters_before=len(original_text),
            characters_after=len(corrected_text),
            kinds=dict(kinds),
        ),
    )


def kind_label(kind: str) -> str:
    return _KIND_LABELS.get(kind, kind)


# ---------------------------------------------------------------------- 内部规则


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _normalize_chars(line: str) -> tuple[str, bool, bool]:
    value = _ZERO_WIDTH.sub("", line)
    changed_whitespace = value != line
    if _FULLWIDTH_ALNUM.search(value):
        value = _FULLWIDTH_ALNUM.sub(
            lambda match: chr(ord(match.group()) - 0xFEE0), value
        )
        changed_fullwidth = True
    else:
        changed_fullwidth = False
    translated = value.translate(_FULLWIDTH_SYMBOLS)
    if translated != value:
        value = translated
        changed_fullwidth = True
    value = _WHITESPACE.sub(" ", value)
    return value, changed_whitespace, changed_fullwidth


def _fix_cjk_spacing(line: str) -> str:
    value = _CJK_SPACE.sub("", line)
    value = _CJK_AFTER_OPEN.sub("", value)
    value = _CJK_BEFORE_PUNCT.sub("", value)
    value = _SPACE_BEFORE_CJK_PUNCT.sub("", value)
    return value


def _fix_punctuation(line: str) -> str:
    value = line
    for wrong, right in _MIXED_PUNCT:
        value = value.replace(wrong, right)
    value = _DUPLICATE_PUNCT.sub(r"\1", value)

    # 中文语境里的半角逗号/分号/冒号/问号/叹号改成全角；数字千分位、
    # URL 参数等不在汉字旁边，不会被误改。
    value = re.sub(f"(?<={_CJK}),", "，", value)
    value = re.sub(f",(?={_CJK})", "，", value)
    value = re.sub(f"(?<={_CJK});", "；", value)
    value = re.sub(f";(?={_CJK})", "；", value)
    value = re.sub(f"(?<={_CJK}):", "：", value)
    value = re.sub(f":(?={_CJK})", "：", value)
    value = re.sub(f"(?<={_CJK})\\?", "？", value)
    value = re.sub(f"(?<={_CJK})!", "！", value)
    value = re.sub(f"(?<={_CJK})\\.(?=\\s|$)", "。", value)
    value = re.sub(f"\\.(?={_CJK})", "。", value)

    # 括号：只要括号里含汉字，就成对用中文括号。
    value = re.sub(
        f"\\(([^()]*{_CJK}[^()]*)\\)",
        lambda match: f"（{match.group(1)}）",
        value,
    )
    value = re.sub(f"(?<={_CJK})\\)", "）", value)
    value = re.sub(f"\\((?={_CJK})", "（", value)
    return value


def _correct_line(
    line: str,
    extra_rules: Sequence[tuple[str, str]],
) -> tuple[str, list[str]]:
    if not line.strip():
        return line, []

    original = line
    value, changed_whitespace, changed_fullwidth = _normalize_chars(line)
    applied: list[str] = []
    if changed_whitespace:
        applied.append("characters")
    if changed_fullwidth:
        applied.append("fullwidth")

    for wrong, right in extra_rules:
        wrong = wrong.strip()
        if wrong and wrong in value:
            value = value.replace(wrong, right)
            if "extra_rule" not in applied:
                applied.append("extra_rule")

    spaced = _fix_cjk_spacing(value)
    if spaced != value:
        applied.append("whitespace")
        value = spaced

    punctuated = _fix_punctuation(value)
    if punctuated != value:
        applied.append("punctuation")
        value = punctuated

    for wrong, right in _COMMON_OCR_ERRORS:
        if wrong in value:
            value = value.replace(wrong, right)
            if "common_error" not in applied:
                applied.append("common_error")

    value = value.rstrip()
    if value != original and not applied:
        applied.append("whitespace")
    return value, applied


def _normalize_for_match(line: str) -> str:
    return re.sub(r"\s+", "", line).strip("|·.-—_")


def _drop_repeated_edges(
    pages: Sequence[str],
) -> tuple[list[str], list[CorrectionChange]]:
    """删除多页扫描件里重复出现的页眉页脚。

    只有至少 2 页、且同一行出现在 60% 页面的“页首/页尾两行”里才会删除，
    避免误删正文。纯数字行（页码）不删，保留原始信息。
    """
    if len(pages) < 2:
        return list(pages), []

    pages_lines = [page.split("\n") for page in pages]
    counts: Counter[str] = Counter()
    for lines in pages_lines:
        content = [line for line in lines if line.strip()]
        seen: set[str] = set()
        for line in content[:2] + content[-2:]:
            if not line.strip():
                continue
            normalized = _normalize_for_match(line)
            if len(normalized) < 4 or normalized.isdigit():
                continue
            if normalized in seen:
                continue
            seen.add(normalized)
            counts[normalized] += 1

    threshold = max(2, round(len(pages) * 0.6))
    repeated = {line for line, count in counts.items() if count >= threshold}
    if not repeated:
        return list(pages), []

    cleaned: list[str] = []
    changes: list[CorrectionChange] = []
    for lines in pages_lines:
        kept: list[str] = []
        for line in lines:
            normalized = _normalize_for_match(line)
            if normalized in repeated:
                changes.append(
                    CorrectionChange(
                        line=0,
                        before=line,
                        after="",
                        kinds=("repeated_header",),
                    )
                )
                continue
            kept.append(line)
        cleaned.append("\n".join(kept))
    return cleaned, changes


def validate_windows_filename(name: str) -> str | None:
    """校验文件名（不含目录）；合法返回 None，否则返回用户可读原因。"""
    if not name or not name.strip():
        return "新文件名为空"
    if name in {".", ".."}:
        return "文件名不能是 . 或 .."
    if _INVALID_NAME_CHARS.search(name):
        return "包含 Windows 不允许的字符 < > : \" / \\ | ? *"
    if name.endswith((" ", ".")):
        return "文件名不能以空格或句点结尾"
    stem = name.rsplit(".", 1)[0] if "." in name else name
    reserved = {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{index}" for index in range(1, 10)),
        *(f"LPT{index}" for index in range(1, 10)),
    }
    if stem.upper() in reserved:
        return "文件名与 Windows 保留名称冲突"
    if len(name) > 200:
        return "文件名过长（最多 200 个字符）"
    return None
