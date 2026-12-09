from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Literal

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.embedding.base import EmbeddingProvider
from mkb_core.ingest.pipeline import IngestPipeline
from mkb_core.service.catalog import Catalog
from mkb_core.service.jobs import Job, JobService
from mkb_core.storage.sqlite_store import SqliteStore


class ImportWorker:
    def __init__(
        self,
        jobs: JobService,
        catalog: Catalog,
        indexes_root: Path,
        embedding: EmbeddingProvider,
        uploads_root: Path | Callable[[], Path] | None = None,
    ) -> None:
        self._jobs = jobs
        self._catalog = catalog
        self._indexes_root = indexes_root
        self._uploads_root = uploads_root
        self._embedding = embedding

    def _cleanup_replaced_document(self, knowledge_base_id: str, result: object) -> None:
        """同名覆盖后，删掉被替换的旧记录和它的托管副本。"""
        replaced_path = getattr(result, "replaced_path", None)
        document = getattr(result, "document", None)
        document_path = getattr(document, "path", None)
        if replaced_path is None or document_path is None or replaced_path == document_path:
            return
        try:
            old_document = self._catalog.find_document_by_path(knowledge_base_id, replaced_path)
        except Exception:
            old_document = None
        if old_document is not None:
            self._catalog.delete_document_row(old_document.id)
        root = self._uploads_root() if callable(self._uploads_root) else self._uploads_root
        if root is None:
            return
        try:
            resolved = replaced_path.resolve()
            if resolved.is_relative_to(Path(root).resolve()):
                resolved.unlink(missing_ok=True)
                if resolved.parent != Path(root).resolve() and not any(resolved.parent.iterdir()):
                    resolved.parent.rmdir()
        except OSError:
            return

    def run_next(self) -> Job | None:
        job = self._jobs.claim_next()
        if job is None:
            return None
        paths = self._enumerate(job.request.paths, job.request.recursive)
        self._jobs.add_items(job.id, paths)
        index_root = self._indexes_root / job.knowledge_base_id
        store = SqliteStore.open(index_root / "knowledge.db")
        pipeline = IngestPipeline(store, self._embedding, index_root / "vectors")
        indexed = False
        try:
            for item in self._jobs.list_items(job.id):
                self._jobs.mark_item_running(item.id)
                try:
                    result = pipeline.ingest(
                        item.source_path,
                        job.knowledge_base_id,
                        rebuild_index=False,
                    )
                    self._catalog.upsert_document(job.knowledge_base_id, result.document)
                    self._cleanup_replaced_document(job.knowledge_base_id, result)
                    item_status: Literal["SUCCEEDED", "UNCHANGED"] = (
                        "SUCCEEDED" if result.status == "INGESTED" else "UNCHANGED"
                    )
                    self._jobs.finish_item(item.id, item_status)
                    indexed = indexed or result.status == "INGESTED"
                except MkbError as error:
                    self._jobs.finish_item(
                        item.id,
                        "FAILED",
                        error_code=error.code,
                        error_message=str(error),
                    )
                except OSError as error:
                    self._jobs.finish_item(
                        item.id,
                        "FAILED",
                        error_code=ErrorCode.SOURCE_UNREADABLE,
                        error_message=str(error),
                    )
            if indexed:
                try:
                    pipeline.rebuild_index()
                except MkbError as error:
                    if error.code is not ErrorCode.MODEL_NOT_INSTALLED:
                        raise
        finally:
            store.close()
        return self._jobs.complete(job.id)

    @staticmethod
    def _enumerate(roots: tuple[Path, ...], recursive: bool) -> tuple[Path, ...]:
        by_normalized_path: dict[str, Path] = {}
        for root in roots:
            if root.is_dir():
                candidates = root.rglob("*") if recursive else root.glob("*")
                for candidate in candidates:
                    if candidate.is_file():
                        resolved = candidate.resolve()
                        by_normalized_path[str(resolved).casefold()] = resolved
            else:
                resolved = root.resolve()
                by_normalized_path[str(resolved).casefold()] = resolved
        return tuple(by_normalized_path[key] for key in sorted(by_normalized_path))
