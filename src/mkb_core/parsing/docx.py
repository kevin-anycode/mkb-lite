from collections.abc import Iterator
from pathlib import Path

from docx import Document

from mkb_core.domain.models import Locator, ParsedBlock
from mkb_core.parsing.base import normalize_text


class DocxDocumentParser:
    def parse(self, path: Path) -> Iterator[ParsedBlock]:
        document = Document(str(path))
        for paragraph_number, paragraph in enumerate(document.paragraphs, start=1):
            text = normalize_text(paragraph.text)
            if text:
                yield ParsedBlock(
                    text=text,
                    locator=Locator(kind="paragraph", value=str(paragraph_number)),
                )

        for table_number, table in enumerate(document.tables, start=1):
            for row_number, row in enumerate(table.rows, start=1):
                for column_number, cell in enumerate(row.cells, start=1):
                    text = normalize_text(cell.text)
                    if text:
                        yield ParsedBlock(
                            text=text,
                            locator=Locator(
                                kind="cell",
                                value=f"Table{table_number}!R{row_number}C{column_number}",
                            ),
                        )

