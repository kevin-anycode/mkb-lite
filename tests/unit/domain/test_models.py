import pytest
from pydantic import ValidationError

from mkb_core.domain.models import Chunk, Locator, ParsedBlock


def test_locator_rejects_blank_value() -> None:
    with pytest.raises(ValidationError):
        Locator(kind="page", value="  ")


def test_parsed_block_rejects_blank_text() -> None:
    with pytest.raises(ValidationError):
        ParsedBlock(text="\n\t", locator=Locator(kind="line", value="1"))


def test_chunk_is_immutable() -> None:
    chunk = Chunk(
        id="chunk-1",
        document_id="doc-1",
        ordinal=0,
        text="有效内容",
        locators=(Locator(kind="page", value="1"),),
    )

    with pytest.raises(ValidationError):
        chunk.text = "篡改内容"

