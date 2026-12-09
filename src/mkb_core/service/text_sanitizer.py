"""文本净化：修复 Windows 文件名中的孤立代理项、控制字符等异常字符。

背景：Windows 文件名内部是 UTF-16。emoji 等 BMP 外字符由「代理对」表示，
某些枚举/拼接路径会产生**孤立的半个代理项**（如 \\ud83c），这样的字符串
在 UTF-8 编码（写库/JSON/网络）时会抛
``UnicodeEncodeError: surrogates not allowed``，炸掉整个扫描/导入流程。

净化策略：
- 合法的代理对（完整 emoji）→ 通过 UTF-16 往返合并回真实字符；
- 孤立代理项 → 替换为 U+FFFD（占位符）；
- 控制字符（除 \t\n）→ 替换为空格。
"""

from __future__ import annotations

import re

_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_text(text: str) -> str:
    """返回可安全 UTF-8 编码的等价文本；已干净的原文原样返回（零开销快路径）。"""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        # UTF-16 往返：合法代理对合并回真实字符，孤立代理项变 U+FFFD
        text = text.encode("utf-16", "surrogatepass").decode(
            "utf-16", errors="replace"
        )
    return _CONTROL_CHARS.sub(" ", text)
