import hashlib
from collections.abc import Iterable
from dataclasses import dataclass

from mkb_core.domain.models import Chunk, Locator, ParsedBlock


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    locator: Locator


def chunk_blocks(
    document_id: str,
    blocks: Iterable[ParsedBlock],
    target_chars: int = 800,
    overlap_chars: int = 120,
) -> list[Chunk]:
    if target_chars <= 0:
        raise ValueError("target_chars must be positive")
    if overlap_chars < 0:
        raise ValueError("overlap_chars must not be negative")
    if overlap_chars >= target_chars:
        raise ValueError("overlap_chars must be smaller than target_chars")

    text_parts: list[str] = []
    spans: list[_Span] = []
    cursor = 0
    for block in blocks:
        if text_parts:
            text_parts.append("\n")
            cursor += 1
        start = cursor
        text_parts.append(block.text)
        cursor += len(block.text)
        spans.append(_Span(start=start, end=cursor, locator=block.locator))

    content = "".join(text_parts)
    if not content:
        return []

    chunks: list[Chunk] = []
    step = target_chars - overlap_chars
    for ordinal, start in enumerate(range(0, len(content), step)):
        end = min(start + target_chars, len(content))
        text = content[start:end].strip()
        if not text:
            continue
        locators = tuple(
            dict.fromkeys(
                span.locator for span in spans if start < span.end and end > span.start
            )
        )
        identity = f"{document_id}\0{ordinal}\0{text}".encode()
        chunks.append(
            Chunk(
                id=hashlib.sha256(identity).hexdigest(),
                document_id=document_id,
                ordinal=ordinal,
                text=text,
                locators=locators,
            )
        )
        if end == len(content):
            break
    return chunks
