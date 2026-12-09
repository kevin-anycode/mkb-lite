from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Literal, Protocol

import numpy as np
from numpy.typing import NDArray

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.domain.models import Chunk
from mkb_core.domain.search import SearchFilters, SearchHit
from mkb_core.embedding.base import EmbeddingProvider
from mkb_core.vector.numpy_index import VectorHit

_RRF_K = 60
_LITERAL_BONUS = 0.01
_EMPTY_FILTERS = SearchFilters()


class SearchStore(Protocol):
    def keyword_search(
        self, query: str, limit: int, filters: SearchFilters
    ) -> list[SearchHit]: ...

    def eligible_chunk_ids(self, ids: Sequence[str], filters: SearchFilters) -> set[str]: ...

    def get_chunks(self, ids: Sequence[str]) -> list[Chunk]: ...


class VectorIndex(Protocol):
    def search(self, vector: NDArray[np.generic], limit: int) -> list[VectorHit]: ...


class HybridRetriever:
    def __init__(
        self,
        store: SearchStore,
        embedding: EmbeddingProvider,
        vector_index: VectorIndex,
        *,
        deadline_seconds: float = 2.0,
    ) -> None:
        self._store = store
        self._embedding = embedding
        self._vector_index = vector_index
        self._deadline_seconds = deadline_seconds

    def search(
        self,
        query: str,
        limit: int = 10,
        filters: SearchFilters = _EMPTY_FILTERS,
    ) -> list[SearchHit]:
        query = query.strip()
        if not query or limit <= 0:
            return []
        candidate_limit = max(limit * 4, 20)
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="mkb-retrieval") as executor:
            keyword_future = executor.submit(
                self._store.keyword_search, query, candidate_limit, filters
            )
            vector_future = executor.submit(self._vector_search, query, candidate_limit, filters)
            keyword_hits = keyword_future.result(timeout=self._deadline_seconds)
            try:
                vector_hits = vector_future.result(timeout=self._deadline_seconds)
            except MkbError as error:
                if error.code is not ErrorCode.MODEL_NOT_INSTALLED:
                    raise
                vector_hits = []

        by_id = {hit.chunk_id: hit for hit in keyword_hits}
        for hit in vector_hits:
            existing = by_id.get(hit.chunk_id)
            by_id[hit.chunk_id] = (
                hit
                if existing is None
                else existing.model_copy(update={"semantic_score": hit.semantic_score})
            )
        scores: dict[str, float] = {}
        for rank, hit in enumerate(keyword_hits, start=1):
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (_RRF_K + rank)
        for rank, hit in enumerate(vector_hits, start=1):
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (_RRF_K + rank)
        for chunk_id, hit in by_id.items():
            if query.casefold() in hit.text.casefold():
                scores[chunk_id] = scores.get(chunk_id, 0.0) + _LITERAL_BONUS

        ordered_ids = sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))[:limit]
        return [
            by_id[chunk_id].model_copy(update={"score": scores[chunk_id]})
            for chunk_id in ordered_ids
        ]

    def _vector_search(
        self,
        query: str,
        limit: int,
        filters: SearchFilters,
    ) -> list[SearchHit]:
        query_vector = self._embedding.embed([query])[0]
        ranked = self._vector_index.search(query_vector, limit)
        eligible = self._store.eligible_chunk_ids([hit.id for hit in ranked], filters)
        ranked = [hit for hit in ranked if hit.id in eligible]
        chunks = {chunk.id: chunk for chunk in self._store.get_chunks([hit.id for hit in ranked])}
        results: list[SearchHit] = []
        for vector_hit in ranked:
            chunk = chunks.get(vector_hit.id)
            if chunk is None:
                continue
            match_kind: Literal["exact", "related", "possible"] = (
                "exact" if query.casefold() in chunk.text.casefold() else "related"
            )
            if vector_hit.score < 0.35:
                match_kind = "possible"
            results.append(
                SearchHit(
                    chunk_id=chunk.id,
                    document_id=chunk.document_id,
                    text=chunk.text,
                    locators=chunk.locators,
                    score=vector_hit.score,
                    match_kind=match_kind,
                    semantic_score=vector_hit.score,
                )
            )
        return results
