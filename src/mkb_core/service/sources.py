from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.domain.models import Locator
from mkb_core.service.catalog import Catalog
from mkb_core.storage.sqlite_store import SqliteStore
from mkb_core.vector.numpy_index import NumpyVectorIndex


class SourceExcerpt(BaseModel):
    model_config = ConfigDict(frozen=True)
    document_id: str
    chunk_id: str
    filename: str
    media_type: str
    text: str
    locators: tuple[Locator, ...]


class DocumentContent(BaseModel):
    model_config = ConfigDict(frozen=True)
    document_id: str
    filename: str
    media_type: str
    size_bytes: int
    chunks: tuple[DocumentChunk, ...]


class DocumentChunk(BaseModel):
    model_config = ConfigDict(frozen=True)
    ordinal: int
    text: str
    locators: tuple[Locator, ...]


class SourceService:
    def __init__(
        self,
        catalog: Catalog,
        indexes_root: Path,
        uploads_root: Path | Callable[[], Path] | None = None,
    ) -> None:
        self._catalog = catalog
        self._indexes_root = indexes_root
        # 托管副本的根目录（可以是动态 provider）：删除文档时同步清掉副本。
        self._uploads_root = uploads_root

    def _current_uploads_root(self) -> Path | None:
        if self._uploads_root is None:
            return None
        root = self._uploads_root() if callable(self._uploads_root) else self._uploads_root
        return root.resolve()

    def get_excerpt(self, document_id: str, chunk_id: str) -> SourceExcerpt:
        document = self._catalog.get_document(document_id)
        store = SqliteStore.open(
            self._indexes_root / document.knowledge_base_id / "knowledge.db"
        )
        try:
            chunks = store.get_chunks((chunk_id,))
        finally:
            store.close()
        if not chunks or chunks[0].document_id != document_id:
            raise MkbError(ErrorCode.DOCUMENT_NOT_FOUND, "Source excerpt was not found.")
        chunk = chunks[0]
        return SourceExcerpt(
            document_id=document.id,
            chunk_id=chunk.id,
            filename=document.source_path.name,
            media_type=document.media_type,
            text=chunk.text,
            locators=chunk.locators,
        )

    def get_document_content(self, document_id: str) -> DocumentContent:
        document = self._catalog.get_document(document_id)
        store = SqliteStore.open(
            self._indexes_root / document.knowledge_base_id / "knowledge.db"
        )
        try:
            chunks = store.chunks_for_document(document_id)
        finally:
            store.close()
        return DocumentContent(
            document_id=document.id,
            filename=document.source_path.name,
            media_type=document.media_type,
            size_bytes=document.size_bytes,
            chunks=tuple(
                DocumentChunk(
                    ordinal=chunk.ordinal,
                    text=chunk.text,
                    locators=chunk.locators,
                )
                for chunk in chunks
            ),
        )

    def delete_document(self, document_id: str, *, remove_managed_copy: bool = True) -> None:
        document = self._catalog.get_document(document_id)
        knowledge_root = self._indexes_root / document.knowledge_base_id
        store = SqliteStore.open(knowledge_root / "knowledge.db")
        try:
            chunk_ids = store.delete_document(document_id)
        finally:
            store.close()
        vector_directory = knowledge_root / "vectors"
        if vector_directory.exists() and chunk_ids:
            index = NumpyVectorIndex.load(vector_directory)
            index.remove(chunk_ids)
            index.save(vector_directory)
        self._catalog.delete_document_row(document_id)
        if remove_managed_copy:
            self._remove_managed_copy(document.source_path)

    def _remove_managed_copy(self, source_path: Path) -> None:
        """删除文档的托管副本；引用的用户原文件不动，失败也不影响删除本身。"""
        uploads_root = self._current_uploads_root()
        if uploads_root is None:
            return
        try:
            resolved = source_path.resolve()
            if not resolved.is_relative_to(uploads_root):
                return
            resolved.unlink(missing_ok=True)
            if resolved.parent != uploads_root and not any(resolved.parent.iterdir()):
                resolved.parent.rmdir()
        except OSError:
            return

    def reveal_path(self, document_id: str) -> Path:
        return self._catalog.get_document(document_id).source_path

    def document_file(self, document_id: str) -> tuple[Path, str]:
        """原始文件与其媒体类型，用于应用内原格式预览。"""
        document = self._catalog.get_document(document_id)
        path = document.source_path
        if not path.is_file():
            raise MkbError(ErrorCode.SOURCE_UNREADABLE, "原始文件不存在，它可能已被移动或删除。")
        return path, document.media_type or "application/octet-stream"

    def open_document(self, document_id: str) -> Path:
        """用系统默认程序打开原始文件（如 Word/PDF 阅读器）。"""
        path, _ = self.document_file(document_id)
        _open_with_system(path)
        return path


def _open_with_system(path: Path) -> None:
    if sys.platform == "win32":
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])
