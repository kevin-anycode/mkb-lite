from pathlib import Path

from docx import Document
from openpyxl import Workbook
from pptx import Presentation
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from mkb_core.parsing.docx import DocxDocumentParser
from mkb_core.parsing.pdf import PdfDocumentParser
from mkb_core.parsing.pptx import PptxDocumentParser
from mkb_core.parsing.text import TextDocumentParser
from mkb_core.parsing.xlsx import XlsxDocumentParser


def test_text_parser_normalizes_unicode_and_tracks_lines(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("第一行\r\n\r\ne\u0301", encoding="utf-8", newline="")

    blocks = list(TextDocumentParser().parse(path))

    assert [block.text for block in blocks] == ["第一行", "é"]
    assert [block.locator.value for block in blocks] == ["1", "3"]


def test_docx_parser_tracks_paragraphs_and_table_cells(tmp_path: Path) -> None:
    path = tmp_path / "contract.docx"
    document = Document()
    document.add_paragraph("交付日期")
    table = document.add_table(rows=1, cols=1)
    table.cell(0, 0).text = "2026-10-01"
    document.save(path)

    blocks = list(DocxDocumentParser().parse(path))

    assert [(block.locator.kind, block.locator.value) for block in blocks] == [
        ("paragraph", "1"),
        ("cell", "Table1!R1C1"),
    ]


def test_pptx_parser_tracks_one_based_slides(tmp_path: Path) -> None:
    path = tmp_path / "briefing.pptx"
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "项目进度"
    presentation.save(path)

    blocks = list(PptxDocumentParser().parse(path))

    assert blocks[0].text == "项目进度"
    assert blocks[0].locator.kind == "slide"
    assert blocks[0].locator.value == "1"


def test_xlsx_parser_tracks_sheet_and_cell(tmp_path: Path) -> None:
    path = tmp_path / "deliveries.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "交付"
    sheet["B2"] = "延期"
    workbook.save(path)

    blocks = list(XlsxDocumentParser().parse(path))

    assert blocks[0].text == "延期"
    assert blocks[0].locator.kind == "cell"
    assert blocks[0].locator.value == "交付!B2"


def test_pdf_parser_tracks_one_based_pages(tmp_path: Path) -> None:
    path = tmp_path / "contract.pdf"
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 10 100 Td (Delivery delay) Tj ET")
    page[NameObject("/Contents")] = writer._add_object(stream)
    with path.open("wb") as output:
        writer.write(output)

    blocks = list(PdfDocumentParser().parse(path))

    assert blocks[0].text == "Delivery delay"
    assert blocks[0].locator.kind == "page"
    assert blocks[0].locator.value == "1"

