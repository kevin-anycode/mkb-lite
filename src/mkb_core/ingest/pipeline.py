from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from mkb_core.chunking.window import chunk_blocks
from mkb_core.domain.models import Chunk, SourceDocument
from mkb_core.embedding.base import EmbeddingProvider
from mkb_core.ingest.fingerprint import fingerprint_file
from mkb_core.parsing.registry import ParserRegistry
from mkb_core.storage.sqlite_store import SqliteStore
from mkb_core.vector.numpy_index import NumpyVectorIndex


class IngestResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    status: Literal["INGESTED", "UNCHANGED"]
    document: SourceDocument
    chunks: tuple[Chunk, ...]
    # 同名覆盖时被替换掉的旧文档路径；未发生覆盖时为 None。
    replaced_path: Path | None = None


class IngestPipeline:
    def __init__(
        self,
        store: SqliteStore,
        embedding: EmbeddingProvider,
        vector_directory: Path,
        registry: ParserRegistry | None = None,
    ) -> None:
        self._store = store
        self._embedding = embedding
        self._vector_directory = vector_directory
        self._registry = registry or ParserRegistry.default()

    def ingest(
        self,
        path: Path,
        knowledge_base_id: str,
        *,
        rebuild_index: bool = True,
    ) -> IngestResult:
        result = self._ingest_without_rebuild(path, knowledge_base_id)
        if result.status == "INGESTED" and rebuild_index:
            self._rebuild_vector_index()
        return result

    def ingest_many(
        self,
        paths: Sequence[Path],
        knowledge_base_id: str,
    ) -> tuple[IngestResult, ...]:
        results = tuple(
            self._ingest_without_rebuild(path, knowledge_base_id) for path in paths
        )
        if any(result.status == "INGESTED" for result in results):
            self._rebuild_vector_index()
        return results

    def _ingest_without_rebuild(
        self,
        path: Path,
        knowledge_base_id: str,
    ) -> IngestResult:
        document = fingerprint_file(path)
        previous_document_id = self._store.document_id_for_path(document.path)
        if previous_document_id == document.id:
            existing = tuple(
                chunk
                for chunk in self._store.all_chunks()
                if chunk.document_id == document.id
            )
            return IngestResult(status="UNCHANGED", document=document, chunks=existing)

        # 同名判重：内容相同视为同一份文件（用户重复导入时不再产生重复条目）；
        # 内容不同视为版本更新，覆盖旧文档（复用其索引占位，替换解析内容）。
        replaced_path: Path | None = None
        existing_by_name = self._store.document_by_name(document.path.name)
        if existing_by_name is not None:
            existing_id, existing_path, existing_hash = existing_by_name
            if existing_hash == document.content_hash:
                existing_chunks = tuple(
                    chunk
                    for chunk in self._store.all_chunks()
                    if chunk.document_id == existing_id
                )
                return IngestResult(
                    status="UNCHANGED", document=document, chunks=existing_chunks
                )
            previous_document_id = previous_document_id or existing_id
            if existing_path != document.path:
                replaced_path = existing_path

        parser = self._registry.parser_for(document.path)
        chunks = self._with_knowledge_base(
            chunk_blocks(document.id, parser.parse(document.path)), knowledge_base_id
        )
        self._store.replace_document(
            document,
            chunks,
            previous_document_id=previous_document_id,
        )
        return IngestResult(
            status="INGESTED", document=document, chunks=tuple(chunks), replaced_path=replaced_path
        )

    def load_vector_index(self) -> NumpyVectorIndex:
        return NumpyVectorIndex.load(self._vector_directory)

    def rebuild_index(self) -> None:
        self._rebuild_vector_index()

    @staticmethod
    def _with_knowledge_base(chunks: Sequence[Chunk], knowledge_base_id: str) -> list[Chunk]:
        return [
            chunk.model_copy(
                update={"metadata": {**chunk.metadata, "knowledge_base_id": knowledge_base_id}}
            )
            for chunk in chunks
        ]

    def _rebuild_vector_index(self) -> None:
        chunks = self._store.all_chunks()
        vectors = self._embedding.embed([chunk.text for chunk in chunks])
        NumpyVectorIndex.build([chunk.id for chunk in chunks], vectors).save(
            self._vector_directory
        )

