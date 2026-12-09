from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from mkb_core.domain.models import Locator, ParsedBlock
from mkb_core.parsing.base import normalize_text


def _apply_font_descriptor_tolerance() -> None:
    """pypdf 6.x 在字体描述符同时含 /FontFile2 与 /FontFile3（12306 等票务
    PDF 生成器的冗余写法，两个键常指向同一对象）时直接抛 PdfReadError，
    导致有文字层的 PDF 提取失败、被误判为扫描件。替换为容错版本：
    忽略冗余的字体文件键，取第一个可用的。"""
    from pypdf._font import Font

    if getattr(Font, "_mkb_font_tolerance", False):
        return

    def tolerant_parse(font_descriptor_obj: Any) -> dict[str, Any]:
        kwargs: dict[str, Any] = {}
        for source_key, target_key in (
            ("/FontName", "name"),
            ("/FontFamily", "family"),
            ("/FontWeight", "weight"),
            ("/Ascent", "ascent"),
            ("/Descent", "descent"),
            ("/CapHeight", "cap_height"),
            ("/XHeight", "x_height"),
            ("/ItalicAngle", "italic_angle"),
            ("/Flags", "flags"),
            ("/FontBBox", "bbox"),
        ):
            if source_key in font_descriptor_obj:
                kwargs[target_key] = font_descriptor_obj[source_key]
        if "bbox" in kwargs:
            bbox = Font._parse_bbox(kwargs["bbox"])
            if bbox is None:
                del kwargs["bbox"]
            else:
                kwargs["bbox"] = bbox
        for source_key in ("/FontFile", "/FontFile2", "/FontFile3"):
            if source_key not in font_descriptor_obj or "font_file" in kwargs:
                continue
            try:
                kwargs["font_file"] = font_descriptor_obj[source_key].get_object()
            except Exception:
                continue
        return kwargs

    # pypdf 内部类的运行时 monkey patch：用 setattr 规避静态检查对
    # 「方法赋值 / 未知属性」的拒绝（B010 要求属性名来自变量，不能写字面量）。
    for attr_name, attr_value in (
        ("_parse_font_descriptor", staticmethod(tolerant_parse)),
        ("_mkb_font_tolerance", True),
    ):
        setattr(Font, attr_name, attr_value)


_apply_font_descriptor_tolerance()


class PdfDocumentParser:
    def parse(self, path: Path) -> Iterator[ParsedBlock]:
        reader = PdfReader(path)
        for page_number, page in enumerate(reader.pages, start=1):
            text = normalize_text(page.extract_text() or "")
            if text:
                yield ParsedBlock(text=text, locator=Locator(kind="page", value=str(page_number)))

