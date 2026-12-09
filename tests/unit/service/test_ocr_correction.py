from __future__ import annotations

from mkb_core.service.ocr_correction import (
    correct_ocr_pages,
    correct_ocr_text,
    validate_windows_filename,
)


def test_corrects_cjk_spacing_and_punctuation() -> None:
    result = correct_ocr_text("这 是 一份 合同,金额为1,000元.")

    assert result.corrected_text == "这是一份合同，金额为1,000元。"
    assert result.stats.changed_lines == 1
    assert "whitespace" in result.stats.kinds
    assert "punctuation" in result.stats.kinds


def test_converts_fullwidth_alnum_but_keeps_codes() -> None:
    result = correct_ocr_text("编号 \uff21\uff22\uff23\uff11\uff12\uff13，版本 v\uff11.\uff12")

    assert "ABC123" in result.corrected_text
    assert "v1.2" in result.corrected_text
    assert result.stats.kinds["fullwidth"] == 1


def test_fixes_common_ocr_errors() -> None:
    result = correct_ocr_text("己经签定合问，末来三天完成。")

    assert result.corrected_text == "已经签订合同，未来三天完成。"
    assert result.stats.kinds["common_error"] == 1


def test_applies_extra_rules_in_order() -> None:
    result = correct_ocr_text(
        "甲方：星空 科技",
        extra_rules=[("星空 科技", "星空科技有限公司")],
    )

    assert "星空科技有限公司" in result.corrected_text
    assert result.stats.kinds["extra_rule"] == 1


def test_removes_repeated_page_headers() -> None:
    pages = [
        "某某公司内部资料\n第一页正文\n第一页专用说明",
        "某某公司内部资料\n第二页正文\n第二页专用说明",
        "某某公司内部资料\n第三页正文\n第三页专用说明",
    ]

    result = correct_ocr_pages(pages)

    assert "某某公司内部资料" not in result.corrected_text
    assert result.stats.kinds["repeated_header"] == 3
    assert "第一页正文" in result.corrected_text
    assert "第三页专用说明" in result.corrected_text


def test_keeps_text_when_nothing_to_correct() -> None:
    result = correct_ocr_text("这是一段完全正常的文字。\nhttps://example.com/a?b=1")

    assert result.corrected_text == result.original_text
    assert result.stats.changed_lines == 0
    assert result.changes == ()


def test_validate_windows_filename() -> None:
    assert validate_windows_filename("合同 2026.pdf") is None
    assert validate_windows_filename("a/b.pdf") is not None
    assert validate_windows_filename("CON.pdf") is not None
    assert validate_windows_filename("报告.") is not None
