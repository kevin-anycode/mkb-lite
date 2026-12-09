from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

LocatorKind = Literal["page", "paragraph", "slide", "cell", "line"]


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True)


class Locator(FrozenModel):
    kind: LocatorKind
    value: str

    @field_validator("value")
    @classmethod
    def value_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("locator value must not be blank")
        return value


class ParsedBlock(FrozenModel):
    text: str
    locator: Locator
    metadata: dict[str, str] = Field(default_factory=dict)

    @field_validator("text")
    @classmethod
    def text_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("parsed block text must not be blank")
        return value


class Chunk(FrozenModel):
    id: str
    document_id: str
    ordinal: int = Field(ge=0)
    text: str
    locators: tuple[Locator, ...]
    metadata: dict[str, str] = Field(default_factory=dict)

    @field_validator("id", "document_id", "text")
    @classmethod
    def strings_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("chunk strings must not be blank")
        return value


class SourceDocument(FrozenModel):
    id: str
    path: Path
    content_hash: str
    size_bytes: int = Field(ge=0)
    modified_ns: int = Field(ge=0)
    media_type: str

