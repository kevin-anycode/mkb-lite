"""文本净化：Windows 文件名的孤立代理项 / emoji / 控制字符。

本文件的字符串里故意包含真实的孤立代理项（测试输入）。
"""

from mkb_core.service.text_sanitizer import sanitize_text


def test_clean_text_passthrough():
    assert sanitize_text("网防G01-安装部署手册.docx") == "网防G01-安装部署手册.docx"


def test_lone_surrogate_pair_in_name_is_merged_or_replaced():
    # dirty 含孤立的 \ud83c 和 \udfa8（本次扫描失败的元凶形态）
    dirty = "报告\ud83c\udfa8.txt"
    cleaned = sanitize_text(dirty)
    cleaned.encode("utf-8")  # 必须可安全 UTF-8 编码


def test_lone_high_surrogate_becomes_replacement():
    dirty = "音乐\ud83c"  # 只有高半区，无法配对
    cleaned = sanitize_text(dirty)
    cleaned.encode("utf-8")
    assert "\ud83c" not in cleaned


def test_control_chars_replaced_with_space():
    assert sanitize_text("bad\x01name.txt") == "bad name.txt"
    assert sanitize_text("nul\x7fend") == "nul end"


def test_valid_emoji_surrogate_pair_merged_to_real_char():
    # 完整的 emoji 代理对应合并保留为真实字符（\ud83c\udfb5 = 🎶）
    dirty = "发票\ud83c\udfb5封面.txt"
    cleaned = sanitize_text(dirty)
    cleaned.encode("utf-8")  # 可安全编码
    assert "\ud83c" not in cleaned and "\udfb5" not in cleaned
    assert "🎵" in cleaned
