"""pypdf 字体描述符容错补丁：冗余 /FontFile 键不再导致提取崩溃。"""

from types import SimpleNamespace

import mkb_core.parsing.pdf  # noqa: F401  导入即应用补丁
from pypdf._font import Font


class _FakeIndirect:
    def get_object(self):
        return b"font-bytes"


def test_tolerant_parse_accepts_duplicate_font_files():
    descriptor = {
        "/FontName": "/DengXian",
        "/Flags": 0,
        "/FontFile2": _FakeIndirect(),
        "/FontFile3": _FakeIndirect(),
    }
    result = Font._parse_font_descriptor(descriptor)
    assert result["name"] == "/DengXian"
    assert "font_file" in result


def test_tolerant_parse_keeps_bbox_and_missing_files():
    result = Font._parse_font_descriptor({"/FontName": "/F1", "/FontBBox": [0, 0, 10, 10]})
    assert result["name"] == "/F1"
    assert "bbox" in result
    assert "font_file" not in result
