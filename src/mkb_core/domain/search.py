from typing import Literal

from pydantic import Field

from mkb_core.domain.models import FrozenModel, Locator


class SearchFilters(FrozenModel):
    knowledge_base_ids: tuple[str, ...] = ()
    media_types: tuple[str, ...] = ()
    modified_after_ns: int | None = Field(default=None, ge=0, le=9_223_372_036_854_775_807)
    document_ids: tuple[str, ...] = ()


class SearchHit(FrozenModel):
    chunk_id: str
    document_id: str
    text: str
    locators: tuple[Locator, ...]
    score: float
    match_kind: Literal["exact", "related", "possible"]
    semantic_score: float | None = None

