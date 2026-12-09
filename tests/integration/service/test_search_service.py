from pathlib import Path

import numpy as np

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.domain.search import SearchFilters
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.importer import ImportWorker
from mkb_core.service.jobs import ImportRequest, JobService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService


class MissingEmbedding(HashEmbeddingProvider):
    def embed(self, texts: list[str]) -> np.ndarray:
        raise MkbError(ErrorCode.MODEL_NOT_INSTALLED, "embedding is unavailable")


def prepare_library(tmp_path: Path) -> tuple[Catalog, ApplicationDatabase, str, Path]:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    knowledge_base = catalog.create_knowledge_base("工作", "blue")
    document = tmp_path / "合同与风险.txt"
    document.write_text(
        "<script>不可执行</script> 合同编号 HT-2026-099，延期交付违约金为 5%。",
        encoding="utf-8",
    )
    jobs = JobService(database)
    jobs.enqueue_import(
        ImportRequest(
            knowledge_base_id=knowledge_base.id,
            paths=(document,),
            recursive=False,
            managed_copy=False,
        )
    )
    worker = ImportWorker(jobs, catalog, tmp_path / "indexes", HashEmbeddingProvider())
    assert worker.run_next() is not None
    return catalog, database, knowledge_base.id, document


def test_search_returns_paged_escaped_results_without_absolute_paths(tmp_path: Path) -> None:
    _, database, knowledge_base_id, document = prepare_library(tmp_path)
    service = SearchService(tmp_path / "indexes", HashEmbeddingProvider())
    try:
        page = service.search(
            "HT-2026-099",
            (knowledge_base_id,),
            SearchFilters(media_types=("text/plain",)),
            page=1,
            page_size=10,
        )

        assert page.total == 1
        assert page.semantic_available is True
        assert page.items[0].filename == document.name
        assert "<mark>HT-2026-099</mark>" in page.items[0].highlighted_snippet
        assert "&lt;script&gt;" in page.items[0].highlighted_snippet
        assert str(tmp_path) not in page.model_dump_json()
        assert page.items[0].locators[0].kind == "line"
    finally:
        database.close()


def test_search_honors_modified_time_filter(tmp_path: Path) -> None:
    catalog, database, knowledge_base_id, _ = prepare_library(tmp_path)
    del catalog
    service = SearchService(tmp_path / "indexes", HashEmbeddingProvider())
    try:
        page = service.search(
            "HT-2026-099",
            (knowledge_base_id,),
            SearchFilters(modified_after_ns=9_223_372_036_854_775_807),
            page=1,
            page_size=10,
        )
        assert page.total == 0
    finally:
        database.close()


def test_source_excerpt_preserves_locator_and_reveal_path_is_separate(tmp_path: Path) -> None:
    catalog, database, _, document = prepare_library(tmp_path)
    library_document = catalog.find_document_by_path(
        catalog.list_knowledge_bases()[0].id,
        document,
    )
    sources = SourceService(catalog, tmp_path / "indexes")
    search = SearchService(tmp_path / "indexes", HashEmbeddingProvider())
    try:
        hit = search.search(
            "HT-2026-099",
            (library_document.knowledge_base_id,),
            SearchFilters(),
            page=1,
            page_size=10,
        ).items[0]
        excerpt = sources.get_excerpt(library_document.id, hit.chunk_id)

        assert excerpt.filename == document.name
        assert excerpt.locators[0].value == "1"
        assert str(tmp_path) not in excerpt.model_dump_json()
        assert sources.reveal_path(library_document.id) == document.resolve()
    finally:
        database.close()


def test_search_falls_back_to_keyword_when_embedding_is_unavailable(tmp_path: Path) -> None:
    _, database, knowledge_base_id, _ = prepare_library(tmp_path)
    service = SearchService(tmp_path / "indexes", MissingEmbedding())
    try:
        page = service.search(
            "HT-2026-099",
            (knowledge_base_id,),
            SearchFilters(),
            page=1,
            page_size=10,
        )

        assert page.total == 1
        assert page.semantic_available is False
        assert page.items[0].match_kind == "exact"
    finally:
        database.close()


def test_retrieve_evidence_returns_raw_grounding_text(tmp_path: Path) -> None:
    _, database, knowledge_base_id, _ = prepare_library(tmp_path)
    service = SearchService(tmp_path / "indexes", HashEmbeddingProvider())
    try:
        evidence = service.retrieve_evidence(
            "HT-2026-099",
            (knowledge_base_id,),
            limit=3,
        )

        assert len(evidence) == 1
        assert "延期交付违约金为 5%" in evidence[0].text
        assert evidence[0].match_kind == "exact"
    finally:
        database.close()


def test_document_content_and_delete_remove_index_and_vectors(tmp_path: Path) -> None:
    catalog, database, knowledge_base_id, _ = prepare_library(tmp_path)
    document_id = catalog.list_documents(knowledge_base_id).items[0].id
    sources = SourceService(catalog, tmp_path / "indexes")
    search = SearchService(tmp_path / "indexes", HashEmbeddingProvider())
    try:
        content = sources.get_document_content(document_id)
        assert content.filename == "合同与风险.txt"
        assert "HT-2026-099" in content.chunks[0].text

        assert search.search(
            "HT-2026-099", (knowledge_base_id,), SearchFilters(), page=1, page_size=10
        ).total == 1

        sources.delete_document(document_id)

        assert catalog.list_documents(knowledge_base_id).total == 0
        assert search.search(
            "HT-2026-099", (knowledge_base_id,), SearchFilters(), page=1, page_size=10
        ).total == 0
        try:
            sources.get_document_content(document_id)
            raise AssertionError("document content should be gone")
        except MkbError as error:
            assert error.code is ErrorCode.DOCUMENT_NOT_FOUND
    finally:
        database.close()


def test_scan_documents_filters_formats_and_skips_system_directories(
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    (home / "Documents" / "报告.docx").write_bytes(b"docx")
    (home / "Documents" / "笔记.txt").write_text("note", encoding="utf-8")
    (home / "Documents" / "photo.jpg").write_bytes(b"jpg")
    (home / "AppData" / "Local").mkdir(parents=True)
    (home / "AppData" / "Local" / "junk.txt").write_text("junk", encoding="utf-8")
    (home / "Documents" / ".hidden.txt").write_text("hidden", encoding="utf-8")

    from mkb_core.service.scan import scan_documents

    result = scan_documents((str(home),), max_results=10)

    paths = [item.path for item in result.items]
    scanned = {Path(path).relative_to(home).as_posix() for path in paths}
    assert "Documents/报告.docx" in scanned
    assert "Documents/笔记.txt" in scanned
    assert all(not item.path.endswith("junk.txt") for item in result.items)
    assert all(not item.path.endswith("photo.jpg") for item in result.items)
    assert all(not Path(path).name.startswith(".") for path in paths)
