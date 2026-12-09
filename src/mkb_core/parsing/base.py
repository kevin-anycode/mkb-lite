import unicodedata
from collections.abc import Iterator
from pathlib import Path
from typing import Protocol

from mkb_core.domain.models import ParsedBlock


class DocumentParser(Protocol):
    def parse(self, path: Path) -> Iterator[ParsedBlock]: ...


def normalize_text(value: str) -> str:
    normalized_lines = value.replace("\r\n", "\n").replace("\r", "\n")
    return unicodedata.normalize("NFC", normalized_lines).strip()

