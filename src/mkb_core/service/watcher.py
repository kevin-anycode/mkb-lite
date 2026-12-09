from __future__ import annotations

import hashlib
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.jobs import ImportRequest, JobService
from mkb_core.service.scan import SUPPORTED_EXTENSIONS
from mkb_core.service.sources import SourceService


class ImportRoot(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    knowledge_base_id: str
    path: Path
    recursive: bool
    watch_mode: str
    last_error: str | None = None


class ReconcileResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    created: tuple[Path, ...]
    modified: tuple[Path, ...]
    moved: tuple[tuple[Path, Path], ...]
    deleted: tuple[Path, ...]
    import_job_id: str | None


class _FileState(BaseModel):
    model_config = ConfigDict(frozen=True)
    path: Path
    normalized_path: str
    content_hash: str
    size_bytes: int
    modified_ns: int


class DirectoryWatcher:
    def __init__(
        self,
        database: ApplicationDatabase,
        jobs: JobService,
        catalog: Catalog,
        sources: SourceService | None = None,
    ) -> None:
        self._database = database
        self._jobs = jobs
        self._catalog = catalog
        self._sources = sources

    def list_roots(self, knowledge_base_id: str | None = None) -> tuple[ImportRoot, ...]:
        if knowledge_base_id is None:
            rows = self._database.execute("SELECT id FROM import_roots ORDER BY created_at, id")
        else:
            rows = self._database.execute(
                "SELECT id FROM import_roots WHERE knowledge_base_id = ? ORDER BY created_at, id",
                (knowledge_base_id,),
            )
        return tuple(self._get_root(str(row["id"])) for row in rows)

    def remove(self, root_id: str) -> None:
        result = self._database.execute("DELETE FROM import_roots WHERE id = ?", (root_id,))
        if result.rowcount == 0:
            raise KeyError(root_id)

    def register(
        self,
        knowledge_base_id: str,
        root: Path,
        *,
        recursive: bool = True,
        watch_mode: str = "events_with_scan",
    ) -> ImportRoot:
        resolved = root.resolve()
        if not resolved.is_dir():
            raise NotADirectoryError(resolved)
        existing = self._database.execute(
            "SELECT id FROM import_roots WHERE knowledge_base_id = ? AND normalized_path = ?",
            (knowledge_base_id, self._normalize(resolved)),
        ).fetchone()
        if existing is not None:
            return self._get_root(str(existing["id"]))
        root_id = str(uuid4())
        self._database.execute(
            """
            INSERT INTO import_roots(
                id, knowledge_base_id, source_path, normalized_path,
                recursive, watch_mode, created_at, last_scan_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL)
            """,
            (
                root_id,
                knowledge_base_id,
                str(resolved),
                self._normalize(resolved),
                int(recursive),
                watch_mode,
                datetime.now(UTC).isoformat(),
            ),
        )
        return ImportRoot(
            id=root_id,
            knowledge_base_id=knowledge_base_id,
            path=resolved,
            recursive=recursive,
            watch_mode=watch_mode,
        )

    def reconcile(self, root_id: str) -> ReconcileResult:
        root = self._get_root(root_id)
        if not root.path.is_dir():
            self._database.execute(
                "UPDATE import_roots SET last_error = ? WHERE id = ?",
                ("目录暂时不可访问", root_id),
            )
            raise FileNotFoundError(root.path)
        previous = self._load_snapshot(root_id)
        try:
            current = self._scan(root)
        except OSError:
            self._database.execute(
                "UPDATE import_roots SET last_error = ? WHERE id = ?",
                ("目录扫描失败", root_id),
            )
            raise
        previous_keys = set(previous)
        current_keys = set(current)
        created_keys = current_keys - previous_keys
        deleted_keys = previous_keys - current_keys
        modified_keys = {
            key
            for key in previous_keys & current_keys
            if previous[key].content_hash != current[key].content_hash
            or previous[key].size_bytes != current[key].size_bytes
        }

        old_hash_counts = Counter(item.content_hash for item in previous.values())
        new_hash_counts = Counter(item.content_hash for item in current.values())
        moved: list[tuple[Path, Path]] = []
        for deleted_key in sorted(tuple(deleted_keys)):
            old = previous[deleted_key]
            matching = [
                key
                for key in created_keys
                if current[key].content_hash == old.content_hash
            ]
            if (
                len(matching) == 1
                and old_hash_counts[old.content_hash] == 1
                and new_hash_counts[old.content_hash] == 1
            ):
                created_key = matching[0]
                moved.append((old.path, current[created_key].path))
                deleted_keys.remove(deleted_key)
                created_keys.remove(created_key)

        deleted_paths = tuple(previous[key].path for key in sorted(deleted_keys))
        for path in (*deleted_paths, *(old for old, _ in moved)):
            if self._sources is None:
                self._catalog.mark_document_missing_by_path(root.knowledge_base_id, path)
            else:
                try:
                    document = self._catalog.find_document_by_path(root.knowledge_base_id, path)
                except Exception:
                    continue
                self._sources.delete_document(document.id, remove_managed_copy=False)

        created_paths = tuple(current[key].path for key in sorted(created_keys))
        modified_paths = tuple(current[key].path for key in sorted(modified_keys))
        moved_targets = tuple(new for _, new in moved)
        import_paths = (*created_paths, *modified_paths, *moved_targets)
        job_id: str | None = None
        if import_paths:
            job = self._jobs.enqueue_import(
                ImportRequest(
                    knowledge_base_id=root.knowledge_base_id,
                    paths=tuple(import_paths),
                    recursive=False,
                    managed_copy=False,
                )
            )
            job_id = job.id
        self._replace_snapshot(root_id, current)
        self._database.execute(
            "UPDATE import_roots SET last_scan_at = ?, last_error = NULL WHERE id = ?",
            (datetime.now(UTC).isoformat(), root_id),
        )
        return ReconcileResult(
            created=created_paths,
            modified=modified_paths,
            moved=tuple(moved),
            deleted=deleted_paths,
            import_job_id=job_id,
        )

    def _get_root(self, root_id: str) -> ImportRoot:
        row = self._database.execute(
            "SELECT * FROM import_roots WHERE id = ?",
            (root_id,),
        ).fetchone()
        if row is None:
            raise KeyError(root_id)
        return ImportRoot(
            id=str(row["id"]),
            knowledge_base_id=str(row["knowledge_base_id"]),
            path=Path(str(row["source_path"])),
            recursive=bool(row["recursive"]),
            watch_mode=str(row["watch_mode"]),
            last_error=None if row["last_error"] is None else str(row["last_error"]),
        )

    def _scan(self, root: ImportRoot) -> dict[str, _FileState]:
        candidates = root.path.rglob("*") if root.recursive else root.path.glob("*")
        states: dict[str, _FileState] = {}
        for path in candidates:
            if not path.is_file():
                continue
            if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            resolved = path.resolve()
            stat = resolved.stat()
            digest = hashlib.sha256()
            with resolved.open("rb") as stream:
                while block := stream.read(1024 * 1024):
                    digest.update(block)
            normalized = self._normalize(resolved)
            states[normalized] = _FileState(
                path=resolved,
                normalized_path=normalized,
                content_hash=digest.hexdigest(),
                size_bytes=stat.st_size,
                modified_ns=stat.st_mtime_ns,
            )
        return states

    def _load_snapshot(self, root_id: str) -> dict[str, _FileState]:
        rows = self._database.execute(
            "SELECT * FROM import_root_files WHERE root_id = ?",
            (root_id,),
        )
        return {
            str(row["normalized_path"]): _FileState(
                path=Path(str(row["source_path"])),
                normalized_path=str(row["normalized_path"]),
                content_hash=str(row["content_hash"]),
                size_bytes=int(row["size_bytes"]),
                modified_ns=int(row["modified_ns"]),
            )
            for row in rows
        }

    def _replace_snapshot(self, root_id: str, states: dict[str, _FileState]) -> None:
        with self._database.transaction():
            self._database.execute(
                "DELETE FROM import_root_files WHERE root_id = ?",
                (root_id,),
            )
            for state in states.values():
                self._database.execute(
                    """
                    INSERT INTO import_root_files(
                        root_id, source_path, normalized_path, content_hash,
                        size_bytes, modified_ns
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        root_id,
                        str(state.path),
                        state.normalized_path,
                        state.content_hash,
                        state.size_bytes,
                        state.modified_ns,
                    ),
                )

    @staticmethod
    def _normalize(path: Path) -> str:
        return str(path.resolve()).casefold()
