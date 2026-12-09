from mkb_core.chunking.window import chunk_blocks
from mkb_core.domain.models import Locator, ParsedBlock


def test_chunks_keep_all_contributing_locators() -> None:
    blocks = [
        ParsedBlock(text="A" * 500, locator=Locator(kind="page", value="1")),
        ParsedBlock(text="B" * 500, locator=Locator(kind="page", value="2")),
    ]

    chunks = chunk_blocks("doc-1", blocks, target_chars=800, overlap_chars=120)

    assert chunks[0].locators == (
        Locator(kind="page", value="1"),
        Locator(kind="page", value="2"),
    )
    assert chunks[1].text.startswith("B")
    assert chunks[1].locators == (Locator(kind="page", value="2"),)


def test_chunk_ids_are_stable_for_identical_input() -> None:
    blocks = [ParsedBlock(text="稳定内容", locator=Locator(kind="line", value="1"))]

    first = chunk_blocks("doc-1", blocks)
    second = chunk_blocks("doc-1", blocks)

    assert first == second


def test_overlap_must_be_smaller_than_target() -> None:
    blocks = [ParsedBlock(text="内容", locator=Locator(kind="line", value="1"))]

    try:
        chunk_blocks("doc-1", blocks, target_chars=100, overlap_chars=100)
    except ValueError as error:
        assert str(error) == "overlap_chars must be smaller than target_chars"
    else:
        raise AssertionError("invalid overlap was accepted")
