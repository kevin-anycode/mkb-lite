from __future__ import annotations

import shutil
import sqlite3
import threading
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path


class _MaterializedCursor:
    """已在锁内取回全部结果的只读游标。

    应用数据库连接被 API 线程池与多个后台线程共享（check_same_thread=False），
    sqlite3 不允许一个线程在遍历 statement 的同时另一个线程在同一连接上执行
    语句——那会触发 InterfaceError/SQLITE_MISUSE 或读到错乱的数据。因此
    execute 在连接锁内把行一次性取回，游标之后只读内存列表。
    """

    def __init__(self, rows: list[sqlite3.Row], rowcount: int) -> None:
        self._rows = rows
        self._index = 0
        self.rowcount = rowcount

    def fetchone(self) -> sqlite3.Row | None:
        if self._index >= len(self._rows):
            return None
        row = self._rows[self._index]
        self._index += 1
        return row

    def fetchall(self) -> list[sqlite3.Row]:
        rows = self._rows[self._index :]
        self._index = len(self._rows)
        return rows

    def __iter__(self) -> Iterator[sqlite3.Row]:
        return iter(self._rows)


class ApplicationDatabase:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._connection.row_factory = sqlite3.Row
        self._lock = threading.RLock()

    @classmethod
    def open(
        cls,
        path: Path,
        backup_directory: Path,
        *,
        migrations_directory: Path | None = None,
        target_version: int | None = None,
    ) -> ApplicationDatabase:
        path.parent.mkdir(parents=True, exist_ok=True)
        backup_directory.mkdir(parents=True, exist_ok=True)
        existed_before_startup = path.exists()
        connection = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        database = cls(connection)
        directory = migrations_directory or Path(__file__).with_name("migrations")
        migrations = database._discover_migrations(directory, target_version)
        try:
            for version, name, script in migrations:
                if version <= database.schema_version:
                    continue
                if existed_before_startup:
                    database._backup(path, backup_directory, version)
                database._apply_migration(version, name, script)
        except Exception:
            database.close()
            raise
        return database

    @property
    def schema_version(self) -> int:
        with self._lock:
            row = self._connection.execute(
                "SELECT COALESCE(MAX(version), 0) AS version FROM schema_migrations"
            ).fetchone()
        return int(row["version"])

    def table_names(self) -> set[str]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        return {str(row["name"]) for row in rows}

    def execute(
        self,
        statement: str,
        parameters: Sequence[object] = (),
    ) -> _MaterializedCursor:
        with self._lock:
            cursor = self._connection.execute(statement, parameters)
            rows = cursor.fetchall()
            return _MaterializedCursor(rows, cursor.rowcount)

    def executemany(
        self,
        statement: str,
        parameters: Iterable[Sequence[object]],
    ) -> _MaterializedCursor:
        with self._lock:
            cursor = self._connection.executemany(statement, parameters)
            rows = cursor.fetchall()
            return _MaterializedCursor(rows, cursor.rowcount)

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """在连接锁内执行一个 IMMEDIATE 事务；异常回滚，正常退出提交。

        事务内的每条语句与其它线程的语句在连接级互斥，避免显式
        BEGIN/COMMIT 序列被其它线程的语句穿插进同一连接的未提交事务。
        """
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self._connection.execute("ROLLBACK")
                raise
            self._connection.execute("COMMIT")

    def close(self) -> None:
        with self._lock:
            self._connection.close()

    @staticmethod
    def _discover_migrations(
        directory: Path,
        target_version: int | None,
    ) -> list[tuple[int, str, str]]:
        migrations: list[tuple[int, str, str]] = []
        for path in sorted(directory.glob("[0-9][0-9][0-9]_*.sql")):
            version = int(path.name.split("_", 1)[0])
            if target_version is None or version <= target_version:
                migrations.append((version, path.name, path.read_text(encoding="utf-8")))
        return migrations

    @staticmethod
    def _backup(path: Path, backup_directory: Path, version: int) -> None:
        timestamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
        shutil.copy2(path, backup_directory / f"{path.stem}-before-{version}-{timestamp}.db")

    def _apply_migration(self, version: int, name: str, script: str) -> None:
        applied_at = datetime.now(UTC).isoformat()
        escaped_name = name.replace("'", "''")
        escaped_time = applied_at.replace("'", "''")
        transaction = (
            "BEGIN IMMEDIATE;\n"
            f"{script}\n"
            "INSERT INTO schema_migrations(version, name, applied_at) "
            f"VALUES ({version}, '{escaped_name}', '{escaped_time}');\n"
            "COMMIT;"
        )
        try:
            with self._lock:
                self._connection.executescript(transaction)
        except Exception:
            self._connection.execute("ROLLBACK")
            raise
