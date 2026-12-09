from pathlib import Path

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.parsing.base import DocumentParser
from mkb_core.parsing.docx import DocxDocumentParser
from mkb_core.parsing.pdf import PdfDocumentParser
from mkb_core.parsing.pptx import PptxDocumentParser
from mkb_core.parsing.text import TextDocumentParser
from mkb_core.parsing.xlsx import XlsxDocumentParser


class ParserRegistry:
    def __init__(self, parsers: dict[str, DocumentParser]) -> None:
        self._parsers = {extension.lower(): parser for extension, parser in parsers.items()}

    @classmethod
    def default(cls) -> "ParserRegistry":
        text_parser = TextDocumentParser()
        return cls(
            {
                ".txt": text_parser,
                ".md": text_parser,
                ".pdf": PdfDocumentParser(),
                ".docx": DocxDocumentParser(),
                ".pptx": PptxDocumentParser(),
                ".xlsx": XlsxDocumentParser(),
            }
        )

    def parser_for(self, path: Path) -> DocumentParser:
        try:
            return self._parsers[path.suffix.lower()]
        except KeyError as error:
            raise MkbError(
                ErrorCode.UNSUPPORTED_FORMAT,
                f"Unsupported document format: {path.suffix or '<none>'}",
            ) from error

