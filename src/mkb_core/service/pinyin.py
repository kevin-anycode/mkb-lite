"""文件名拼音检索键：中文转全拼与首字母，ASCII 原样保留。

"合同2024" → ("hetong2024", "ht2024")。只看文件名主干，不读文件内容。
"""

from __future__ import annotations

from functools import lru_cache

from pypinyin import lazy_pinyin


@lru_cache(maxsize=65_536)
def _syllable(char: str) -> str:
    parts = lazy_pinyin(char, errors="ignore")
    return parts[0].lower() if parts else ""


def pinyin_keys(stem: str) -> tuple[str, str]:
    """返回 (全拼键, 首字母键)。无法转音的字符两侧都丢弃。"""
    full: list[str] = []
    initials: list[str] = []
    for char in stem:
        if char.isascii():
            if char.isalnum():
                lowered = char.lower()
                full.append(lowered)
                initials.append(lowered)
            continue
        syllable = _syllable(char)
        if syllable:
            full.append(syllable)
            initials.append(syllable[0])
    return "".join(full), "".join(initials)
