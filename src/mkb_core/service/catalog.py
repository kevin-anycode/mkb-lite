from __future__ import annotations

import os
import sqlite3
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.domain.library import (
    DocumentPage,
    DocumentSummary,
    KnowledgeBase,
    LibraryDocument,
)
from mkb_core.domain.models import SourceDocument
from mkb_core.service.database import ApplicationDatabase


class Catalog:
    def __init__(self, database: ApplicationDatabase) -> None:
        self._database = database

    def create_knowledge_base(self, name: str, color: str) -> KnowledgeBase:
        display_name, normalized_name = self._normalize_name(name)
        now = datetime.now(UTC)
        knowledge_base_id = str(uuid4())
        try:
            self._database.execute(
                """
                INSERT INTO knowledge_bases(
                    id, name, normalized_name, color, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    knowledge_base_id,
                    display_name,
                    normalized_name,
                    color,
                    now.isoformat(),
                    now.isoformat(),
                ),
            )
        except sqlite3.IntegrityError as error:
            raise MkbError(
                ErrorCode.KNOWLEDGE_BASE_NAME_CONFLICT,
                "A knowledge base with this name already exists.",
            ) from error
        return KnowledgeBase(
            id=knowledge_base_id,
            name=display_name,
            color=color,
            created_at=now,
            document_count=0,
        )

    def list_knowledge_bases(self) -> list[KnowledgeBase]:
        rows = self._database.execute(
            """
            SELECT kb.id, kb.name, kb.color, kb.created_at, COUNT(doc.id) AS document_count
            FROM knowledge_bases AS kb
            LEFT JOIN library_documents AS doc ON doc.knowledge_base_id = kb.id
            GROUP BY kb.id
            ORDER BY kb.created_at, kb.id
            """
        )
        return [
            KnowledgeBase(
                id=str(row["id"]),
                name=str(row["name"]),
                color=str(row["color"]),
                created_at=datetime.fromisoformat(str(row["created_at"])),
                document_count=int(row["document_count"]),
            )
            for row in rows
        ]

    def get_knowledge_base(self, knowledge_base_id: str) -> KnowledgeBase:
        for knowledge_base in self.list_knowledge_bases():
            if knowledge_base.id == knowledge_base_id:
                return knowledge_base
        raise MkbError(
            ErrorCode.KNOWLEDGE_BASE_NOT_FOUND,
            "Knowledge base was not found.",
        )

    def rename_knowledge_base(self, knowledge_base_id: str, name: str) -> KnowledgeBase:
        display_name, normalized_name = self._normalize_name(name)
        try:
            cursor = self._database.execute(
                """
                UPDATE knowledge_bases
                SET name = ?, normalized_name = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    display_name,
                    normalized_name,
                    datetime.now(UTC).isoformat(),
                    knowledge_base_id,
                ),
            )
        except sqlite3.IntegrityError as error:
            raise MkbError(
                ErrorCode.KNOWLEDGE_BASE_NAME_CONFLICT,
                "A knowledge base with this name already exists.",
            ) from error
        if cursor.rowcount == 0:
            raise MkbError(
                ErrorCode.KNOWLEDGE_BASE_NOT_FOUND,
                "Knowledge base was not found.",
            )
        return self.get_knowledge_base(knowledge_base_id)

    def delete_knowledge_base(self, knowledge_base_id: str) -> None:
        cursor = self._database.execute(
            "DELETE FROM knowledge_bases WHERE id = ?",
            (knowledge_base_id,),
        )
        if cursor.rowcount == 0:
            raise MkbError(
                ErrorCode.KNOWLEDGE_BASE_NOT_FOUND,
                "Knowledge base was not found.",
            )

    def delete_document_row(self, document_id: str) -> None:
        cursor = self._database.execute(
            "DELETE FROM library_documents WHERE id = ?",
            (document_id,),
        )
        if cursor.rowcount == 0:
            raise MkbError(
                ErrorCode.DOCUMENT_NOT_FOUND,
                "Document was not found.",
            )

    def documents_with_source_under(self, root: Path) -> list[tuple[str, Path]]:
        """列出托管副本位于 root 目录之下的文档，供存储位置迁移使用。"""
        prefix = self._normalize_path(root).rstrip("\\/") + os.sep
        matches: list[tuple[str, Path]] = []
        for row in self._database.execute(
            "SELECT id, source_path FROM library_documents"
        ):
            source = Path(str(row["source_path"]))
            if self._normalize_path(source).startswith(prefix):
                matches.append((str(row["id"]), source))
        return matches

    def update_document_source(self, document_id: str, new_path: Path) -> None:
        self._database.execute(
            "UPDATE library_documents SET source_path = ?, normalized_path = ? WHERE id = ?",
            (str(new_path), self._normalize_path(new_path), document_id),
        )

    def all_document_paths(self) -> set[str]:
        rows = self._database.execute("SELECT source_path FROM library_documents")
        return {
            os.path.normcase(os.path.normpath(str(row["source_path"])))
            for row in rows
        }

    def upsert_document(
        self,
        knowledge_base_id: str,
        document: SourceDocument,
        *,
        status: str = "READY",
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> LibraryDocument:
        if not self._knowledge_base_exists(knowledge_base_id):
            raise MkbError(
                ErrorCode.KNOWLEDGE_BASE_NOT_FOUND,
                "Knowledge base was not found.",
            )
        now = datetime.now(UTC)
        normalized_path = self._normalize_path(document.path)
        self._database.execute(
            """
            INSERT INTO library_documents(
                id, knowledge_base_id, source_path, normalized_path, content_hash,
                media_type, size_bytes, modified_ns, status, error_code, error_message,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                knowledge_base_id = excluded.knowledge_base_id,
                source_path = excluded.source_path,
                normalized_path = excluded.normalized_path,
                content_hash = excluded.content_hash,
                media_type = excluded.media_type,
                size_bytes = excluded.size_bytes,
                modified_ns = excluded.modified_ns,
                status = excluded.status,
                error_code = excluded.error_code,
                error_message = excluded.error_message,
                updated_at = excluded.updated_at
            ON CONFLICT(knowledge_base_id, normalized_path) DO UPDATE SET
                id = excluded.id,
                content_hash = excluded.content_hash,
                media_type = excluded.media_type,
                size_bytes = excluded.size_bytes,
                modified_ns = excluded.modified_ns,
                status = excluded.status,
                error_code = excluded.error_code,
                error_message = excluded.error_message,
                updated_at = excluded.updated_at
            """,
            (
                document.id,
                knowledge_base_id,
                str(document.path.resolve()),
                normalized_path,
                document.content_hash,
                document.media_type,
                document.size_bytes,
                document.modified_ns,
                status,
                error_code,
                error_message,
                now.isoformat(),
                now.isoformat(),
            ),
        )
        return self.get_document(document.id)

    def get_document(self, document_id: str) -> LibraryDocument:
        row = self._database.execute(
            "SELECT * FROM library_documents WHERE id = ?",
            (document_id,),
        ).fetchone()
        if row is None:
            raise MkbError(ErrorCode.DOCUMENT_NOT_FOUND, "Document was not found.")
        return LibraryDocument(
            id=str(row["id"]),
            knowledge_base_id=str(row["knowledge_base_id"]),
            source_path=Path(str(row["source_path"])),
            content_hash=str(row["content_hash"]),
            media_type=str(row["media_type"]),
            size_bytes=int(row["size_bytes"]),
            modified_ns=int(row["modified_ns"]),
            status=str(row["status"]),
            error_code=None if row["error_code"] is None else str(row["error_code"]),
            error_message=(
                None if row["error_message"] is None else str(row["error_message"])
            ),
            created_at=datetime.fromisoformat(str(row["created_at"])),
            updated_at=datetime.fromisoformat(str(row["updated_at"])),
        )

    def list_documents(
        self,
        knowledge_base_id: str,
        *,
        page: int = 1,
        page_size: int = 20,
    ) -> DocumentPage:
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("invalid pagination")
        if not self._knowledge_base_exists(knowledge_base_id):
            raise MkbError(
                ErrorCode.KNOWLEDGE_BASE_NOT_FOUND,
                "Knowledge base was not found.",
            )
        total_row = self._database.execute(
            "SELECT COUNT(*) AS count FROM library_documents WHERE knowledge_base_id = ?",
            (knowledge_base_id,),
        ).fetchone()
        assert total_row is not None  # COUNT(*) 恒返回一行
        rows = self._database.execute(
            """
            SELECT * FROM library_documents
            WHERE knowledge_base_id = ?
            ORDER BY updated_at DESC, id
            LIMIT ? OFFSET ?
            """,
            (knowledge_base_id, page_size, (page - 1) * page_size),
        )
        return DocumentPage(
            items=tuple(
                DocumentSummary(
                    id=str(row["id"]),
                    knowledge_base_id=str(row["knowledge_base_id"]),
                    filename=Path(str(row["source_path"])).name,
                    path=str(row["source_path"]),
                    media_type=str(row["media_type"]),
                    size_bytes=int(row["size_bytes"]),
                    modified_ns=int(row["modified_ns"]),
                    status=str(row["status"]),
                    error_code=(
                        None if row["error_code"] is None else str(row["error_code"])
                    ),
                    error_message=(
                        None if row["error_message"] is None else str(row["error_message"])
                    ),
                    updated_at=datetime.fromisoformat(str(row["updated_at"])),
                )
                for row in rows
            ),
            total=int(total_row["count"]),
            page=page,
            page_size=page_size,
        )

    def find_document_by_path(
        self,
        knowledge_base_id: str,
        path: Path,
    ) -> LibraryDocument:
        row = self._database.execute(
            """
            SELECT id FROM library_documents
            WHERE knowledge_base_id = ? AND normalized_path = ?
            """,
            (knowledge_base_id, self._normalize_path(path)),
        ).fetchone()
        if row is None:
            raise MkbError(ErrorCode.DOCUMENT_NOT_FOUND, "Document was not found.")
        return self.get_document(str(row["id"]))

    def mark_document_missing_by_path(self, knowledge_base_id: str, path: Path) -> bool:
        cursor = self._database.execute(
            """
            UPDATE library_documents
            SET status = 'MISSING', updated_at = ?
            WHERE knowledge_base_id = ? AND normalized_path = ?
            """,
            (
                datetime.now(UTC).isoformat(),
                knowledge_base_id,
                self._normalize_path(path),
            ),
        )
        return cursor.rowcount > 0

    def _knowledge_base_exists(self, knowledge_base_id: str) -> bool:
        return (
            self._database.execute(
                "SELECT 1 FROM knowledge_bases WHERE id = ?",
                (knowledge_base_id,),
            ).fetchone()
            is not None
        )

    @staticmethod
    def _normalize_name(name: str) -> tuple[str, str]:
        display = unicodedata.normalize("NFKC", name).strip()
        if not display:
            raise ValueError("knowledge base name must not be blank")
        return display, display.casefold()

    @staticmethod
    def _normalize_path(path: Path) -> str:
        return unicodedata.normalize("NFKC", str(path.resolve())).casefold()
