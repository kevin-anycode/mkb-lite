from pathlib import Path

import pytest

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.parsing.pdf import PdfDocumentParser
from mkb_core.parsing.registry import ParserRegistry
from mkb_core.parsing.text import TextDocumentParser


@pytest.mark.parametrize("suffix", [".txt", ".md"])
def test_text_extensions_use_text_parser(suffix: str) -> None:
    parser = ParserRegistry.default().parser_for(Path(f"资料{suffix}"))

    assert isinstance(parser, TextDocumentParser)


def test_extension_matching_is_case_insensitive() -> None:
    parser = ParserRegistry.default().parser_for(Path("资料.PDF"))

    assert isinstance(parser, PdfDocumentParser)


def test_unsupported_extension_has_stable_error_code() -> None:
    with pytest.raises(MkbError) as error:
        ParserRegistry.default().parser_for(Path("program.exe"))

    assert error.value.code is ErrorCode.UNSUPPORTED_FORMAT

