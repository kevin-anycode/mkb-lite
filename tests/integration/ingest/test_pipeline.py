from pathlib import Path

import numpy as np

from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.ingest.pipeline import IngestPipeline
from mkb_core.storage.sqlite_store import SqliteStore


class CountingEmbedding(HashEmbeddingProvider):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def embed(self, texts: list[str]) -> np.ndarray:
        self.calls += 1
        return super().embed(texts)


def test_unchanged_source_is_not_reindexed(tmp_path: Path) -> None:
    source = tmp_path / "contract.txt"
    source.write_text("合同编号 HT-2026-021", encoding="utf-8")
    store = SqliteStore.open(tmp_path / "knowledge.db")
    pipeline = IngestPipeline(store, HashEmbeddingProvider(), tmp_path / "vectors")

    first = pipeline.ingest(source, "work")
    second = pipeline.ingest(source, "work")

    store.close()
    assert first.status == "INGESTED"
    assert second.status == "UNCHANGED"
    assert second.document.id == first.document.id


def test_changed_source_removes_old_keyword_and_vector_entries(tmp_path: Path) -> None:
    source = tmp_path / "contract.txt"
    source.write_text("旧编号 HT-2025-018", encoding="utf-8")
    store = SqliteStore.open(tmp_path / "knowledge.db")
    pipeline = IngestPipeline(store, HashEmbeddingProvider(), tmp_path / "vectors")
    first = pipeline.ingest(source, "work")
    source.write_text("新编号 HT-2026-021", encoding="utf-8")

    second = pipeline.ingest(source, "work")

    from mkb_core.domain.search import SearchFilters

    assert store.keyword_search("HT-2025-018", 10, SearchFilters()) == []
    assert store.keyword_search("HT-2026-021", 10, SearchFilters())
    assert second.document.id != first.document.id
    assert pipeline.load_vector_index().search(
        HashEmbeddingProvider().embed(["HT-2026-021"])[0], 10
    )
    store.close()


def test_batch_ingest_rebuilds_vector_index_once(tmp_path: Path) -> None:
    first = tmp_path / "一.txt"
    second = tmp_path / "二.txt"
    first.write_text("第一份资料", encoding="utf-8")
    second.write_text("第二份资料", encoding="utf-8")
    store = SqliteStore.open(tmp_path / "knowledge.db")
    embedding = CountingEmbedding()
    pipeline = IngestPipeline(store, embedding, tmp_path / "vectors")

    results = pipeline.ingest_many((first, second), "work")

    assert [result.status for result in results] == ["INGESTED", "INGESTED"]
    assert embedding.calls == 1
    assert len(pipeline.load_vector_index().search(embedding.embed(["资料"])[0], 10)) == 2
    store.close()

