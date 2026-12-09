import numpy as np

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.domain.models import Chunk, Locator
from mkb_core.domain.search import SearchFilters, SearchHit
from mkb_core.retrieval.hybrid import HybridRetriever
from mkb_core.vector.numpy_index import VectorHit


def hit(chunk_id: str, text: str) -> SearchHit:
    return SearchHit(
        chunk_id=chunk_id,
        document_id=f"doc-{chunk_id}",
        text=text,
        locators=(Locator(kind="page", value="1"),),
        score=1.0,
        match_kind="exact" if "延期交付" in text else "related",
    )


class FakeStore:
    def __init__(self) -> None:
        self.hits = [hit("c1", "延期交付"), hit("c2", "交付计划"), hit("c3", "供应延期")]
        self.chunks = {
            chunk_id: Chunk(
                id=chunk_id,
                document_id=f"doc-{chunk_id}",
                ordinal=index,
                text={"c1": "延期交付", "c3": "供应延期", "c4": "晚于交付日"}[chunk_id],
                locators=(Locator(kind="page", value="1"),),
                metadata={"knowledge_base_id": "work"},
            )
            for index, chunk_id in enumerate(("c1", "c3", "c4"))
        }

    def keyword_search(
        self, query: str, limit: int, filters: SearchFilters
    ) -> list[SearchHit]:
        return self.hits[:limit]

    def eligible_chunk_ids(self, ids: list[str], filters: SearchFilters) -> set[str]:
        if filters.knowledge_base_ids and "work" not in filters.knowledge_base_ids:
            return set()
        return set(ids)

    def get_chunks(self, ids: list[str]) -> list[Chunk]:
        return [self.chunks[chunk_id] for chunk_id in ids if chunk_id in self.chunks]


class FakeEmbedding:
    dimension = 2

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.array([[1.0, 0.0]], dtype=np.float32)


class MissingEmbedding(FakeEmbedding):
    def embed(self, texts: list[str]) -> np.ndarray:
        raise MkbError(ErrorCode.MODEL_NOT_INSTALLED, "missing")


class FakeVectorIndex:
    def search(self, vector: np.ndarray, limit: int) -> list[VectorHit]:
        return [VectorHit("c3", 0.9), VectorHit("c4", 0.8), VectorHit("c1", 0.7)][:limit]


def test_rrf_fuses_and_deduplicates_keyword_and_vector_results() -> None:
    retriever = HybridRetriever(FakeStore(), FakeEmbedding(), FakeVectorIndex())

    results = retriever.search("延期交付", limit=4)

    assert [result.chunk_id for result in results] == ["c1", "c3", "c2", "c4"]
    assert len({result.chunk_id for result in results}) == len(results)
    assert results[0].match_kind == "exact"
    assert results[0].semantic_score == 0.7
    assert results[2].semantic_score is None


def test_filters_are_applied_to_vector_candidates() -> None:
    retriever = HybridRetriever(FakeStore(), FakeEmbedding(), FakeVectorIndex())

    results = retriever.search(
        "延期交付", limit=4, filters=SearchFilters(knowledge_base_ids=("personal",))
    )

    assert [result.chunk_id for result in results] == ["c1", "c2", "c3"]


def test_missing_embedding_falls_back_to_keyword_results() -> None:
    retriever = HybridRetriever(FakeStore(), MissingEmbedding(), FakeVectorIndex())

    results = retriever.search("延期交付", limit=3)

    assert [result.chunk_id for result in results] == ["c1", "c2", "c3"]

