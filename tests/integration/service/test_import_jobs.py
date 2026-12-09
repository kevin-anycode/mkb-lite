from pathlib import Path

import numpy as np

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.importer import ImportWorker
from mkb_core.service.jobs import ImportRequest, JobService
from mkb_core.storage.sqlite_store import SqliteStore


class MissingEmbeddingProvider:
    @property
    def dimension(self) -> int:
        return 512

    def embed(self, texts: list[str]) -> np.ndarray:
        del texts
        raise MkbError(ErrorCode.MODEL_NOT_INSTALLED, "embedding model is not installed")


def test_directory_import_isolates_file_failures_and_indexes_successes(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    knowledge_base = catalog.create_knowledge_base("工作", "blue")
    folder = tmp_path / "资料"
    folder.mkdir()
    (folder / "合同.txt").write_text("合同编号 HT-2026-088", encoding="utf-8")
    (folder / "程序.exe").write_bytes(b"not a document")
    jobs = JobService(database)
    job = jobs.enqueue_import(
        ImportRequest(
            knowledge_base_id=knowledge_base.id,
            paths=(folder,),
            recursive=True,
            managed_copy=False,
        )
    )
    worker = ImportWorker(
        jobs,
        catalog,
        tmp_path / "indexes",
        HashEmbeddingProvider(),
    )

    completed = worker.run_next()

    assert completed is not None
    assert completed.id == job.id
    assert completed.status == "COMPLETED_WITH_ERRORS"
    assert completed.total_items == 2
    assert completed.succeeded_items == 1
    assert completed.failed_items == 1
    items = jobs.list_items(job.id)
    assert {item.status for item in items} == {"SUCCEEDED", "FAILED"}
    failure = next(item for item in items if item.status == "FAILED")
    assert failure.error_code == ErrorCode.UNSUPPORTED_FORMAT
    assert catalog.list_knowledge_bases()[0].document_count == 1
    index_store = SqliteStore.open(tmp_path / "indexes" / knowledge_base.id / "knowledge.db")
    try:
        from mkb_core.domain.search import SearchFilters

        assert index_store.keyword_search("HT-2026-088", 10, SearchFilters())
    finally:
        index_store.close()
        database.close()


def test_interrupted_jobs_return_to_pending_on_restart(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    knowledge_base = catalog.create_knowledge_base("工作", "blue")
    jobs = JobService(database)
    queued = jobs.enqueue_import(
        ImportRequest(
            knowledge_base_id=knowledge_base.id,
            paths=(tmp_path / "source.txt",),
            recursive=False,
            managed_copy=False,
        )
    )
    claimed = jobs.claim_next()
    assert claimed is not None
    assert claimed.status == "RUNNING"

    recovered_count = jobs.recover_interrupted()

    assert recovered_count == 1
    assert jobs.get(queued.id).status == "PENDING"
    database.close()


def test_import_completes_with_keyword_index_when_embedding_model_is_missing(
    tmp_path: Path,
) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    knowledge_base = catalog.create_knowledge_base("工作", "blue")
    source = tmp_path / "合同.txt"
    source.write_text("合同编号 HT-2026-088", encoding="utf-8")
    jobs = JobService(database)
    queued = jobs.enqueue_import(
        ImportRequest(
            knowledge_base_id=knowledge_base.id,
            paths=(source,),
            recursive=False,
            managed_copy=False,
        )
    )
    worker = ImportWorker(
        jobs,
        catalog,
        tmp_path / "indexes",
        MissingEmbeddingProvider(),
    )

    completed = worker.run_next()

    assert completed is not None
    assert completed.id == queued.id
    assert completed.status == "COMPLETED"
    assert completed.succeeded_items == 1
    index_store = SqliteStore.open(
        tmp_path / "indexes" / knowledge_base.id / "knowledge.db"
    )
    try:
        from mkb_core.domain.search import SearchFilters

        assert index_store.keyword_search("HT-2026-088", 10, SearchFilters())
    finally:
        index_store.close()
        database.close()
