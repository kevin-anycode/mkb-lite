import sqlite3
from pathlib import Path

import pytest

from mkb_core.domain.models import Chunk, Locator, SourceDocument
from mkb_core.domain.search import SearchFilters
from mkb_core.storage.sqlite_store import SqliteStore


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    database = SqliteStore.open(tmp_path / "knowledge.db")
    yield database
    database.close()


def source(document_id: str = "doc-1", media_type: str = "text/plain") -> SourceDocument:
    return SourceDocument(
        id=document_id,
        path=Path(f"C:/资料/{document_id}.txt"),
        content_hash="a" * 64,
        size_bytes=100,
        modified_ns=1000,
        media_type=media_type,
    )


def chunk(text: str, chunk_id: str = "c1", knowledge_base_id: str = "work") -> Chunk:
    return Chunk(
        id=chunk_id,
        document_id="doc-1",
        ordinal=0,
        text=text,
        locators=(Locator(kind="page", value="8"),),
        metadata={"knowledge_base_id": knowledge_base_id},
    )


def test_replacement_is_atomic_and_old_terms_disappear(store: SqliteStore) -> None:
    store.replace_document(source(), [chunk("旧合同编号 HT-2025-018")])
    store.replace_document(source(), [chunk("新合同编号 HT-2026-021")])

    assert store.keyword_search("HT-2025-018", 10, SearchFilters()) == []
    results = store.keyword_search("HT-2026-021", 10, SearchFilters())
    assert results[0].chunk_id == "c1"
    assert results[0].locators == (Locator(kind="page", value="8"),)


def test_chinese_substring_search(store: SqliteStore) -> None:
    store.replace_document(source(), [chunk("供应方延期交付超过十个工作日")])

    results = store.keyword_search("延期交付", 10, SearchFilters())

    assert results[0].text == "供应方延期交付超过十个工作日"
    assert results[0].match_kind == "exact"


def test_filters_apply_to_media_type_and_knowledge_base(store: SqliteStore) -> None:
    store.replace_document(source(media_type="application/pdf"), [chunk("项目风险")])

    assert store.keyword_search(
        "项目风险", 10, SearchFilters(media_types=("text/plain",))
    ) == []
    assert store.keyword_search(
        "项目风险", 10, SearchFilters(knowledge_base_ids=("personal",))
    ) == []
    assert store.keyword_search(
        "项目风险",
        10,
        SearchFilters(media_types=("application/pdf",), knowledge_base_ids=("work",)),
    )


def test_failed_replacement_rolls_back_to_previous_document(store: SqliteStore) -> None:
    store.replace_document(source(), [chunk("保留的旧内容")])
    duplicate_chunks = [chunk("无法提交的新内容"), chunk("重复主键", chunk_id="c1")]

    with pytest.raises(sqlite3.IntegrityError):
        store.replace_document(source(), duplicate_chunks)

    assert store.keyword_search("保留的旧内容", 10, SearchFilters())
    assert store.keyword_search("无法提交的新内容", 10, SearchFilters()) == []


def test_delete_document_removes_search_results(store: SqliteStore) -> None:
    store.replace_document(source(), [chunk("即将删除")])

    store.delete_document("doc-1")

    assert store.keyword_search("即将删除", 10, SearchFilters()) == []


def test_blank_query_returns_no_results(store: SqliteStore) -> None:
    store.replace_document(source(), [chunk("普通内容")])

    assert store.keyword_search("  ", 10, SearchFilters()) == []
