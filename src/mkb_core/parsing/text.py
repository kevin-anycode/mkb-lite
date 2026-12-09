from collections.abc import Iterator
from pathlib import Path

from mkb_core.domain.models import Locator, ParsedBlock
from mkb_core.parsing.base import normalize_text


class TextDocumentParser:
    def parse(self, path: Path) -> Iterator[ParsedBlock]:
        content = path.read_text(encoding="utf-8-sig")
        for line_number, line in enumerate(content.splitlines(), start=1):
            text = normalize_text(line)
            if text:
                yield ParsedBlock(text=text, locator=Locator(kind="line", value=str(line_number)))

