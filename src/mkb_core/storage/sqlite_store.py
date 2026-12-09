import json
import sqlite3
from collections.abc import Callable, Sequence
from functools import wraps
from pathlib import Path
from threading import RLock
from typing import Any, Concatenate, ParamSpec, TypeVar, cast

from mkb_core.domain.models import Chunk, Locator, SourceDocument
from mkb_core.domain.search import SearchFilters, SearchHit

_P = ParamSpec("_P")
_R = TypeVar("_R")


def _serialized(
    method: "Callable[Concatenate[SqliteStore, _P], _R]",
) -> "Callable[Concatenate[SqliteStore, _P], _R]":
    @wraps(method)
    def wrapper(self: "SqliteStore", *args: _P.args, **kwargs: _P.kwargs) -> _R:
        with self._lock:
            return method(self, *args, **kwargs)

    return cast("Callable[Concatenate[SqliteStore, _P], _R]", wrapper)


class SqliteStore:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._connection.row_factory = sqlite3.Row
        self._lock = RLock()

    @classmethod
    def open(cls, path: Path) -> "SqliteStore":
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        connection.executescript(schema)
        return cls(connection)

    @_serialized
    def close(self) -> None:
        self._connection.close()

    @_serialized
    def replace_document(
        self,
        document: SourceDocument,
        chunks: Sequence[Chunk],
        *,
        previous_document_id: str | None = None,
    ) -> None:
        connection = self._connection
        connection.execute("BEGIN IMMEDIATE")
        try:
            replaced_ids = tuple(dict.fromkeys((document.id, previous_document_id)))
            old_chunk_ids = [
                str(row["id"])
                for row in connection.execute(
                    "SELECT id FROM chunks WHERE document_id IN "
                    f"({','.join('?' for _ in replaced_ids)})",
                    replaced_ids,
                )
            ]
            connection.executemany(
                "DELETE FROM chunks_fts WHERE chunk_id = ?",
                ((chunk_id,) for chunk_id in old_chunk_ids),
            )
            connection.executemany(
                "DELETE FROM documents WHERE id = ?",
                ((document_id,) for document_id in replaced_ids),
            )
            connection.execute(
                """
                INSERT INTO documents(id, path, content_hash, size_bytes, modified_ns, media_type)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    document.id,
                    str(document.path),
                    document.content_hash,
                    document.size_bytes,
                    document.modified_ns,
                    document.media_type,
                ),
            )
            for chunk in chunks:
                knowledge_base_id = chunk.metadata.get("knowledge_base_id", "")
                connection.execute(
                    """
                    INSERT INTO chunks(
                        id, document_id, ordinal, text, knowledge_base_id, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chunk.id,
                        document.id,
                        chunk.ordinal,
                        chunk.text,
                        knowledge_base_id,
                        json.dumps(chunk.metadata, ensure_ascii=False, sort_keys=True),
                    ),
                )
                connection.executemany(
                    """
                    INSERT INTO chunk_locators(chunk_id, ordinal, kind, value)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        (chunk.id, ordinal, locator.kind, locator.value)
                        for ordinal, locator in enumerate(chunk.locators)
                    ),
                )
                connection.execute(
                    "INSERT INTO chunks_fts(chunk_id, text) VALUES (?, ?)",
                    (chunk.id, chunk.text),
                )
            connection.execute("COMMIT")
        except Exception:
            connection.execute("ROLLBACK")
            raise

    @_serialized
    def delete_document(self, document_id: str) -> list[str]:
        """Remove a document and its chunks; returns the deleted chunk ids."""
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            chunk_ids = [
                str(row["id"])
                for row in self._connection.execute(
                    "SELECT id FROM chunks WHERE document_id = ?", (document_id,)
                )
            ]
            self._connection.executemany(
                "DELETE FROM chunks_fts WHERE chunk_id = ?",
                ((chunk_id,) for chunk_id in chunk_ids),
            )
            self._connection.execute("DELETE FROM documents WHERE id = ?", (document_id,))
            self._connection.execute("COMMIT")
        except Exception:
            self._connection.execute("ROLLBACK")
            raise
        return chunk_ids

    @_serialized
    def keyword_search(
        self,
        query: str,
        limit: int,
        filters: SearchFilters,
    ) -> list[SearchHit]:
        query = query.strip()
        if not query or limit <= 0:
            return []

        phrase = '"' + query.replace('"', '""') + '"'
        conditions = ["chunks_fts MATCH ?"]
        parameters: list[Any] = [phrase]
        self._append_sequence_filter(
            conditions, parameters, "c.knowledge_base_id", filters.knowledge_base_ids
        )
        self._append_sequence_filter(conditions, parameters, "d.media_type", filters.media_types)
        self._append_sequence_filter(conditions, parameters, "d.id", filters.document_ids)
        if filters.modified_after_ns is not None:
            conditions.append("d.modified_ns >= ?")
            parameters.append(filters.modified_after_ns)
        parameters.append(limit)

        rows = self._connection.execute(
            f"""
            SELECT c.id, c.document_id, c.text, bm25(chunks_fts) AS rank
            FROM chunks_fts
            JOIN chunks AS c ON c.id = chunks_fts.chunk_id
            JOIN documents AS d ON d.id = c.document_id
            WHERE {' AND '.join(conditions)}
            ORDER BY rank, c.id
            LIMIT ?
            """,
            parameters,
        ).fetchall()

        return [
            SearchHit(
                chunk_id=str(row["id"]),
                document_id=str(row["document_id"]),
                text=str(row["text"]),
                locators=self._locators_for(str(row["id"])),
                score=1.0 / (1.0 + abs(float(row["rank"]))),
                match_kind=(
                    "exact" if query.casefold() in str(row["text"]).casefold() else "related"
                ),
            )
            for row in rows
        ]

    @_serialized
    def get_chunks(self, ids: Sequence[str]) -> list[Chunk]:
        chunks_by_id: dict[str, Chunk] = {}
        for chunk_id in ids:
            row = self._connection.execute(
                """
                SELECT id, document_id, ordinal, text, metadata_json
                FROM chunks WHERE id = ?
                """,
                (chunk_id,),
            ).fetchone()
            if row is None:
                continue
            chunks_by_id[chunk_id] = Chunk(
                id=str(row["id"]),
                document_id=str(row["document_id"]),
                ordinal=int(row["ordinal"]),
                text=str(row["text"]),
                locators=self._locators_for(chunk_id),
                metadata=json.loads(str(row["metadata_json"])),
            )
        return [chunks_by_id[chunk_id] for chunk_id in ids if chunk_id in chunks_by_id]

    @_serialized
    def all_chunks(self) -> list[Chunk]:
        rows = self._connection.execute("SELECT id FROM chunks ORDER BY id")
        ids = [str(row["id"]) for row in rows]
        return self.get_chunks(ids)

    @_serialized
    def chunks_for_document(self, document_id: str) -> list[Chunk]:
        rows = self._connection.execute(
            "SELECT id FROM chunks WHERE document_id = ? ORDER BY ordinal, id",
            (document_id,),
        )
        ids = [str(row["id"]) for row in rows]
        return self.get_chunks(ids)

    @_serialized
    def document_by_name(self, name: str) -> tuple[str, Path, str] | None:
        """按文件名（忽略大小写）查找文档，返回 (id, path, content_hash)。"""
        normalized = name.casefold()
        for row in self._connection.execute("SELECT id, path, content_hash FROM documents"):
            if Path(str(row["path"])).name.casefold() == normalized:
                return str(row["id"]), Path(str(row["path"])), str(row["content_hash"])
        return None

    @_serialized
    def document_id_for_path(self, path: Path) -> str | None:
        row = self._connection.execute(
            "SELECT id FROM documents WHERE path = ?", (str(path.resolve()),)
        ).fetchone()
        return None if row is None else str(row["id"])

    @_serialized
    def document_path(self, document_id: str) -> Path | None:
        row = self._connection.execute(
            "SELECT path FROM documents WHERE id = ?",
            (document_id,),
        ).fetchone()
        return None if row is None else Path(str(row["path"]))

    @_serialized
    def eligible_chunk_ids(self, ids: Sequence[str], filters: SearchFilters) -> set[str]:
        if not ids:
            return set()
        placeholders = ",".join("?" for _ in ids)
        conditions = [f"c.id IN ({placeholders})"]
        parameters: list[Any] = list(ids)
        self._append_sequence_filter(
            conditions, parameters, "c.knowledge_base_id", filters.knowledge_base_ids
        )
        self._append_sequence_filter(conditions, parameters, "d.media_type", filters.media_types)
        self._append_sequence_filter(conditions, parameters, "d.id", filters.document_ids)
        if filters.modified_after_ns is not None:
            conditions.append("d.modified_ns >= ?")
            parameters.append(filters.modified_after_ns)
        rows = self._connection.execute(
            f"""
            SELECT c.id FROM chunks AS c
            JOIN documents AS d ON d.id = c.document_id
            WHERE {' AND '.join(conditions)}
            """,
            parameters,
        )
        return {str(row["id"]) for row in rows}

    @staticmethod
    def _append_sequence_filter(
        conditions: list[str],
        parameters: list[Any],
        column: str,
        values: Sequence[str],
    ) -> None:
        if not values:
            return
        placeholders = ",".join("?" for _ in values)
        conditions.append(f"{column} IN ({placeholders})")
        parameters.extend(values)

    def _locators_for(self, chunk_id: str) -> tuple[Locator, ...]:
        rows = self._connection.execute(
            """
            SELECT kind, value FROM chunk_locators
            WHERE chunk_id = ? ORDER BY ordinal
            """,
            (chunk_id,),
        )
        return tuple(Locator(kind=row["kind"], value=str(row["value"])) for row in rows)
