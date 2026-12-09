from collections.abc import Iterator
from pathlib import Path

from openpyxl import load_workbook

from mkb_core.domain.models import Locator, ParsedBlock
from mkb_core.parsing.base import normalize_text


class XlsxDocumentParser:
    def parse(self, path: Path) -> Iterator[ParsedBlock]:
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet in workbook.worksheets:
                for row in sheet.iter_rows():
                    for cell in row:
                        if cell.value is None:
                            continue
                        text = normalize_text(str(cell.value))
                        if text:
                            yield ParsedBlock(
                                text=text,
                                locator=Locator(
                                    kind="cell", value=f"{sheet.title}!{cell.coordinate}"
                                ),
                            )
        finally:
            workbook.close()

