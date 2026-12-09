from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from mkb_core.domain.models import Chunk, Locator, SourceDocument
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.retrieval.hybrid import HybridRetriever
from mkb_core.storage.sqlite_store import SqliteStore
from mkb_core.vector.numpy_index import NumpyVectorIndex


def test_hybrid_search_uses_real_sqlite_and_vector_index(tmp_path: Path) -> None:
    store = SqliteStore.open(tmp_path / "knowledge.db")
    chunks = [
        Chunk(
            id="exact",
            document_id="doc-1",
            ordinal=0,
            text="供应方延期交付超过十个工作日",
            locators=(Locator(kind="page", value="8"),),
            metadata={"knowledge_base_id": "work"},
        ),
        Chunk(
            id="semantic",
            document_id="doc-1",
            ordinal=1,
            text="货物未能在约定日期送达",
            locators=(Locator(kind="page", value="9"),),
            metadata={"knowledge_base_id": "work"},
        ),
    ]
    document = SourceDocument(
        id="doc-1",
        path=Path("C:/资料/合同.pdf"),
        content_hash="a" * 64,
        size_bytes=100,
        modified_ns=1000,
        media_type="application/pdf",
    )
    store.replace_document(document, chunks)
    embedding = HashEmbeddingProvider(dimension=64)
    index = NumpyVectorIndex.build(
        [chunk.id for chunk in chunks], embedding.embed([chunk.text for chunk in chunks])
    )

    try:
        results = HybridRetriever(store, embedding, index).search("延期交付", limit=2)
    finally:
        store.close()

    assert results[0].chunk_id == "exact"
    assert results[0].locators == (Locator(kind="page", value="8"),)


def test_store_is_safe_for_concurrent_hybrid_searches(tmp_path: Path) -> None:
    store = SqliteStore.open(tmp_path / "knowledge.db")
    chunks = [
        Chunk(
            id=f"chunk-{index}",
            document_id="doc-1",
            ordinal=index,
            text=f"供应方延期交付第 {index} 项",
            locators=(Locator(kind="line", value=str(index + 1)),),
        )
        for index in range(20)
    ]
    store.replace_document(
        SourceDocument(
            id="doc-1",
            path=tmp_path / "合同.txt",
            content_hash="b" * 64,
            size_bytes=100,
            modified_ns=1000,
            media_type="text/plain",
        ),
        chunks,
    )
    embedding = HashEmbeddingProvider(dimension=64)
    index = NumpyVectorIndex.build(
        [chunk.id for chunk in chunks],
        embedding.embed([chunk.text for chunk in chunks]),
    )
    retriever = HybridRetriever(store, embedding, index)

    def search_repeatedly(_: int) -> None:
        for _ in range(20):
            results = retriever.search("延期交付", limit=10)
            assert len(results) == 10

    try:
        with ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(search_repeatedly, range(8)))
    finally:
        store.close()
