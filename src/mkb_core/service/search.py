from __future__ import annotations

import html
import re
from pathlib import Path

import numpy as np
from pydantic import BaseModel, ConfigDict

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.domain.models import Locator
from mkb_core.domain.search import SearchFilters, SearchHit
from mkb_core.embedding.base import EmbeddingProvider
from mkb_core.retrieval.hybrid import HybridRetriever
from mkb_core.storage.sqlite_store import SqliteStore
from mkb_core.vector.numpy_index import NumpyVectorIndex, VectorHit


class _UnavailableVectorIndex:
    def search(self, vector: np.ndarray, limit: int) -> list[VectorHit]:
        del vector, limit
        raise MkbError(ErrorCode.MODEL_NOT_INSTALLED, "Vector index is unavailable.")


class ProductSearchHit(BaseModel):
    model_config = ConfigDict(frozen=True)
    chunk_id: str
    document_id: str
    knowledge_base_id: str
    filename: str
    highlighted_snippet: str
    locators: tuple[Locator, ...]
    score: float
    match_kind: str


class SearchPage(BaseModel):
    model_config = ConfigDict(frozen=True)
    items: tuple[ProductSearchHit, ...]
    total: int
    page: int
    page_size: int
    semantic_available: bool


class SearchService:
    def __init__(self, indexes_root: Path, embedding: EmbeddingProvider) -> None:
        self._indexes_root = indexes_root
        self._embedding = embedding

    def search(
        self,
        query: str,
        knowledge_base_ids: tuple[str, ...],
        filters: SearchFilters,
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> SearchPage:
        if page < 1:
            raise ValueError("page must be at least 1")
        if not 1 <= page_size <= 100:
            raise ValueError("page_size must be between 1 and 100")
        if not query.strip():
            return SearchPage(
                items=(),
                total=0,
                page=page,
                page_size=page_size,
                semantic_available=False,
            )
        candidate_limit = min(max(page * page_size, 50), 500)
        collected: list[ProductSearchHit] = []
        semantic_available = True
        try:
            self._embedding.embed([query])
        except MkbError as error:
            if error.code is not ErrorCode.MODEL_NOT_INSTALLED:
                raise
            semantic_available = False
        for knowledge_base_id in knowledge_base_ids:
            root = self._indexes_root / knowledge_base_id
            database_path = root / "knowledge.db"
            if not database_path.exists():
                continue
            vector_directory = root / "vectors"
            store = SqliteStore.open(database_path)
            try:
                index: NumpyVectorIndex | _UnavailableVectorIndex
                if vector_directory.exists():
                    index = NumpyVectorIndex.load(vector_directory)
                else:
                    semantic_available = False
                    index = _UnavailableVectorIndex()
                retriever = HybridRetriever(store, self._embedding, index)
                scoped_filters = filters.model_copy(
                    update={"knowledge_base_ids": (knowledge_base_id,)}
                )
                hits = retriever.search(query, limit=candidate_limit, filters=scoped_filters)
                for hit in hits:
                    source_path = store.document_path(hit.document_id)
                    if source_path is None:
                        continue
                    collected.append(
                        ProductSearchHit(
                            chunk_id=hit.chunk_id,
                            document_id=hit.document_id,
                            knowledge_base_id=knowledge_base_id,
                            filename=source_path.name,
                            highlighted_snippet=self._highlight(hit.text, query),
                            locators=hit.locators,
                            score=hit.score,
                            match_kind=hit.match_kind,
                        )
                    )
            finally:
                store.close()

        collected.sort(key=lambda hit: (-hit.score, hit.document_id, hit.chunk_id))
        total = len(collected)
        start = (page - 1) * page_size
        return SearchPage(
            items=tuple(collected[start : start + page_size]),
            total=total,
            page=page,
            page_size=page_size,
            semantic_available=semantic_available,
        )

    def retrieve_evidence(
        self,
        question: str,
        knowledge_base_ids: tuple[str, ...],
        *,
        limit: int,
    ) -> tuple[SearchHit, ...]:
        if limit <= 0 or not question.strip():
            return ()
        collected: list[SearchHit] = []
        for knowledge_base_id in knowledge_base_ids:
            root = self._indexes_root / knowledge_base_id
            database_path = root / "knowledge.db"
            if not database_path.exists():
                continue
            vector_directory = root / "vectors"
            store = SqliteStore.open(database_path)
            try:
                index: NumpyVectorIndex | _UnavailableVectorIndex
                if vector_directory.exists():
                    index = NumpyVectorIndex.load(vector_directory)
                else:
                    index = _UnavailableVectorIndex()
                retriever = HybridRetriever(store, self._embedding, index)
                collected.extend(
                    retriever.search(
                        question,
                        limit=limit,
                        filters=SearchFilters(knowledge_base_ids=(knowledge_base_id,)),
                    )
                )
            finally:
                store.close()
        collected.sort(key=lambda hit: (-hit.score, hit.document_id, hit.chunk_id))
        return tuple(collected[:limit])

    @staticmethod
    def _highlight(text: str, query: str) -> str:
        escaped_text = html.escape(text)
        escaped_query = html.escape(query.strip())
        if not escaped_query:
            return escaped_text
        return re.sub(
            re.escape(escaped_query),
            lambda match: f"<mark>{match.group(0)}</mark>",
            escaped_text,
            flags=re.IGNORECASE,
        )
