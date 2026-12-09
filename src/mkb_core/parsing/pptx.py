from collections.abc import Iterator
from pathlib import Path

from pptx import Presentation

from mkb_core.domain.models import Locator, ParsedBlock
from mkb_core.parsing.base import normalize_text


class PptxDocumentParser:
    def parse(self, path: Path) -> Iterator[ParsedBlock]:
        presentation = Presentation(str(path))
        for slide_number, slide in enumerate(presentation.slides, start=1):
            for shape_number, shape in enumerate(slide.shapes, start=1):
                text = normalize_text(getattr(shape, "text", ""))
                if text:
                    yield ParsedBlock(
                        text=text,
                        locator=Locator(kind="slide", value=str(slide_number)),
                        metadata={"shape": str(shape_number)},
                    )

