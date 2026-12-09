"""本机文件名索引：只读文件名与元数据（不读内容）的持久索引。

设计目标与 Listary 对齐：
- 默认覆盖所有本机磁盘（系统目录单独跳过），不只覆盖桌面/文档/下载；
- 输入即搜：按文件名、父目录、拼音全拼/首字母匹配，多关键词用空格分隔；
- 文件系统事件增量更新（watchdog），新增/改名/删除不必等全量刷新；
- 结果按“完全匹配 → 前缀 → 包含 → 路径命中 → 最近修改”排序。

索引只保存路径、大小、修改时间和拼音键，不读取文件内容，也不移动/删除
用户原文件。
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import subprocess
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.pinyin import pinyin_keys
from mkb_core.service.scan import SUPPORTED_EXTENSIONS
from mkb_core.service.text_sanitizer import sanitize_text

_CANDIDATE_LIMIT = 12_000
_BATCH_SIZE = 500
_APP_DATA_DIR_NAME = "com.mkb.desktop"
_FILE_OPEN_MAX = 50
_MAX_QUERY_TERMS = 6
_INDEX_VERSION = 2

# 真正需要“找文件”的类型：办公文档、图片、压缩包、电子书和常见音视频。
# 代码/构建产物/日志/数据库不进入索引，否则 C 盘开发目录会产生几百万条
# 记录，既占空间又让搜索变慢；这与“只跳过系统目录和缓存”并不冲突。
_INDEXABLE_EXTENSIONS = frozenset(
    {
        *SUPPORTED_EXTENSIONS,
        ".doc", ".xls", ".ppt", ".csv", ".rtf", ".wps", ".et", ".dps", ".ofd",
        ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz",
        ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".heic", ".tif", ".tiff",
        ".psd", ".ai", ".dwg", ".dxf", ".sketch",
        ".epub", ".mobi", ".azw3", ".pdf",
        ".mp3", ".wav", ".m4a", ".flac", ".mp4", ".mov", ".avi", ".mkv", ".wmv",
        ".xmind", ".mm", ".drawio", ".vsdx",
    }
)

# 这些目录在任何层级都不索引：版本库/依赖缓存/回收站/本应用数据。
# 注意：不再跳过 dist、build —— 用户资料很可能就放在这种名字的目录里。
_SKIP_DIRECTORY_NAMES = frozenset(
    {
        "$recycle.bin",
        "system volume information",
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "node_modules",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".cache",
        ".npm",
        ".pnpm-store",
        "com.mkb.desktop",
        "code cache",
        "cachestorage",
        "service worker",
        "node-compile-cache",
        "gpucache",
        "shadercache",
        "dawncache",
        "blob_storage",
        "indexeddb",
        "target",
        "$windows.~bt",
        "$windows.~ws",
    }
)

# 只在磁盘根目录跳过：用户项目里同名的目录仍然会索引。
_SKIP_AT_DRIVE_ROOT = frozenset(
    {
        "windows",
        "program files",
        "program files (x86)",
        "programdata",
        "perflogs",
        "recovery",
        "msocache",
        "config.msi",
        "boot",
        "efi",
        "temp",
        "tmp",
        "system volume information",
        "$recycle.bin",
    }
)

_LOGGER = logging.getLogger(__name__)


class FileIndexRoot(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: str
    label: str
    path: str
    file_count: int = Field(ge=0, default=0)
    last_scan_at: str | None = None
    last_error: str | None = None


class FileIndexStatus(BaseModel):
    model_config = ConfigDict(frozen=True)
    scanning: bool
    total_files: int = Field(ge=0)
    last_scan_at: str | None
    roots: tuple[FileIndexRoot, ...]


class LocalFileHit(BaseModel):
    model_config = ConfigDict(frozen=True)
    path: str
    name: str
    parent_path: str
    extension: str
    size_bytes: int = Field(ge=0)
    modified_ns: int = Field(ge=0)
    importable: bool
    already_imported: bool = False
    match_kind: Literal["name", "pinyin", "initials", "path"] = "name"


class _ScoredHit:
    __slots__ = ("hit", "score")

    def __init__(self, hit: LocalFileHit, score: float) -> None:
        self.hit = hit
        self.score = score


def escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _prefix_pattern(normalized_root: str) -> str:
    if not normalized_root.endswith(os.sep):
        normalized_root += os.sep
    return escape_like(normalized_root) + "%"


def _normalize_path(path: Path) -> str:
    return str(path).casefold()


def _terms(query: str) -> list[str]:
    return [item for item in re.split(r"\s+", query.strip()) if item][:_MAX_QUERY_TERMS]


def _grams(text: str) -> str:
    """把文本拆成二元组，供 FTS5 做“包含”搜索。

    中文两字词（合同、周报）正好是一个 token；英文和拼音则拆成连续
    二元组，查询时所有 token 同时命中才算候选，误报由应用层再校验。
    """
    cleaned = re.sub(r"[^\w\u3400-\u9fff]+", " ", text.casefold(), flags=re.UNICODE)
    compact = " ".join(part for part in cleaned.split() if part)
    if not compact:
        return ""
    if len(compact) == 1:
        return compact
    return " ".join(compact[index : index + 2] for index in range(len(compact) - 1))


def _parent_grams(parent: str) -> str:
    """父目录只取最后两级，既支持按文件夹搜，又避免整条长路径撑大索引。"""
    parts = [part for part in Path(parent).parts if not part.endswith((":\\", ":/"))]
    return _grams(" ".join(parts[-2:]))


class FileIndexService:
    def __init__(self, database: ApplicationDatabase) -> None:
        self._database = database
        self._refresh_lock = threading.Lock()
        self._scanning = False
        self._watcher: FileIndexWatcher | None = None
        self._upgrade_index_if_needed()
        self._reclaim_space_if_needed()
        self._ensure_fts()

    def _upgrade_index_if_needed(self) -> None:
        row = self._database.execute(
            "SELECT index_version FROM file_index_state WHERE singleton_id = 1"
        ).fetchone()
        version = 1 if row is None else int(row["index_version"])
        if version >= _INDEX_VERSION:
            return
        # 旧版索引包含代码/构建产物，可能有几百万条；直接清空重扫，
        # 避免升级后搜索被旧数据拖慢。索引是缓存，可随时重建。
        with self._database.transaction():
            self._database.execute("DELETE FROM file_index_fts")
            self._database.execute("DELETE FROM file_index_files")
            self._database.execute(
                """
                UPDATE file_index_state
                SET index_version = ?, last_scan_at = NULL, last_error = NULL
                WHERE singleton_id = 1
                """,
                (_INDEX_VERSION,),
            )

    def _reclaim_space_if_needed(self) -> None:
        """旧索引删除后回收磁盘空间，避免数据库文件长期停在几个 GB。"""
        row = self._database.execute("PRAGMA freelist_count").fetchone()
        free_pages = 0 if row is None else int(row[0])
        if free_pages < 50_000:
            return
        _LOGGER.info("vacuuming file index database to reclaim %s pages", free_pages)
        self._database.execute("VACUUM")

    def _ensure_fts(self) -> None:
        try:
            fts_row = self._database.execute("SELECT COUNT(*) FROM file_index_fts").fetchone()
            file_row = self._database.execute("SELECT COUNT(*) FROM file_index_files").fetchone()
            if fts_row is None or file_row is None:
                return
            fts_count = int(fts_row[0])
            file_count = int(file_row[0])
        except sqlite3.OperationalError:
            return
        if fts_count == file_count:
            return
        # 升级后旧索引还没有 FTS 条目：启动时一次性重建，之后扫描/监听增量同步。
        started = time.monotonic()
        rows = self._database.execute(
            """
            SELECT rowid, name_lc, parent_path, pinyin_full, pinyin_initials
            FROM file_index_files
            """
        )
        with self._database.transaction():
            self._database.execute("DELETE FROM file_index_fts")
            batch: list[tuple[object, ...]] = []
            for row in rows:
                batch.append(self._fts_row(row))
                if len(batch) >= 1000:
                    self._database.executemany(
                        """
                        INSERT INTO file_index_fts(
                            rowid, name_grams, parent_grams, pinyin_grams, initials_grams
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        batch,
                    )
                    batch.clear()
            if batch:
                self._database.executemany(
                    """
                    INSERT INTO file_index_fts(
                        rowid, name_grams, parent_grams, pinyin_grams, initials_grams
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    batch,
                )
        _LOGGER.info(
            "file index FTS rebuilt for %s files in %.1fs",
            file_count,
            time.monotonic() - started,
        )

    @staticmethod
    def _fts_row(row: sqlite3.Row) -> tuple[object, ...]:
        return (
            int(row["rowid"]),
            _grams(str(row["name_lc"])),
            _parent_grams(str(row["parent_path"])),
            _grams(str(row["pinyin_full"])),
            _grams(str(row["pinyin_initials"])),
        )

    def _sync_fts_batch(self, batch: list[tuple[object, ...]]) -> None:
        paths = [str(row[0]) for row in batch]
        rowids: list[int] = []
        for index in range(0, len(paths), 500):
            chunk = paths[index : index + 500]
            placeholders = ",".join("?" for _ in chunk)
            rowids.extend(
                int(row[0])
                for row in self._database.execute(
                    f"""
                    SELECT rowid FROM file_index_files
                    WHERE normalized_path IN ({placeholders})
                    """,
                    tuple(chunk),
                )
            )
        self._sync_fts_rowids(rowids)

    def _delete_fts_rowids(self, rowids: list[int]) -> None:
        for index in range(0, len(rowids), 500):
            chunk = rowids[index : index + 500]
            self._database.executemany(
                "DELETE FROM file_index_fts WHERE rowid = ?",
                ((rowid,) for rowid in chunk),
            )

    def _sync_fts_rowids(self, rowids: list[int]) -> None:
        if not rowids:
            return
        rows: list[sqlite3.Row] = []
        for index in range(0, len(rowids), 500):
            chunk = rowids[index : index + 500]
            placeholders = ",".join("?" for _ in chunk)
            rows.extend(
                self._database.execute(
                    f"""
                    SELECT rowid, name_lc, parent_path, pinyin_full, pinyin_initials
                    FROM file_index_files
                    WHERE rowid IN ({placeholders})
                    """,
                    tuple(chunk),
                ).fetchall()
            )
        with self._database.transaction():
            self._delete_fts_rowids(rowids)
            self._database.executemany(
                """
                INSERT INTO file_index_fts(
                    rowid, name_grams, parent_grams, pinyin_grams, initials_grams
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (self._fts_row(row) for row in rows),
            )

    def _delete_files_where(self, where: str, params: tuple[object, ...]) -> None:
        rowids = [
            int(row[0])
            for row in self._database.execute(
                f"SELECT rowid FROM file_index_files WHERE {where}", params
            )
        ]
        with self._database.transaction():
            self._delete_fts_rowids(rowids)
            self._database.execute(
                f"DELETE FROM file_index_files WHERE {where}", params
            )

    # ------------------------------------------------------------------ 状态

    def is_scanning(self) -> bool:
        return self._scanning

    def status(self) -> FileIndexStatus:
        total_row = self._database.execute(
            "SELECT COUNT(*) AS n FROM file_index_files"
        ).fetchone()
        total = 0 if total_row is None else int(total_row["n"])
        state = self._database.execute(
            "SELECT last_scan_at FROM file_index_state WHERE singleton_id = 1"
        ).fetchone()
        last_scan = (
            None if state is None or state["last_scan_at"] is None else str(state["last_scan_at"])
        )
        roots = []
        for row in self._database.execute(
            "SELECT * FROM file_index_roots ORDER BY created_at, id"
        ):
            normalized = str(row["normalized_path"])
            count = self._database.execute(
                """
                SELECT COUNT(*) AS n FROM file_index_files
                WHERE normalized_path LIKE ? ESCAPE '\\'
                """,
                (_prefix_pattern(normalized),),
            ).fetchone()
            roots.append(
                FileIndexRoot(
                    id=str(row["id"]),
                    label=str(row["label"]),
                    path=str(row["source_path"]),
                    file_count=0 if count is None else int(count["n"]),
                    last_scan_at=None if row["last_scan_at"] is None else str(row["last_scan_at"]),
                    last_error=None if row["last_error"] is None else str(row["last_error"]),
                )
            )
        return FileIndexStatus(
            scanning=self._scanning,
            total_files=total,
            last_scan_at=last_scan,
            roots=tuple(roots),
        )

    def attach_watcher(self, watcher: FileIndexWatcher) -> None:
        self._watcher = watcher

    def auto_roots_version(self) -> int:
        row = self._database.execute(
            "SELECT auto_roots_version FROM file_index_state WHERE singleton_id = 1"
        ).fetchone()
        return 0 if row is None else int(row["auto_roots_version"])

    def mark_auto_roots_done(self, version: int) -> None:
        self._database.execute(
            "UPDATE file_index_state SET auto_roots_version = ? WHERE singleton_id = 1",
            (version,),
        )

    # ------------------------------------------------------------------ 目录

    def add_root(self, path: Path) -> FileIndexRoot:
        resolved = path.expanduser()
        if not resolved.is_dir():
            raise NotADirectoryError(resolved)
        resolved = resolved.resolve()
        normalized = _normalize_path(resolved)
        existing = self._database.execute(
            "SELECT id FROM file_index_roots WHERE normalized_path = ?", (normalized,)
        ).fetchone()
        if existing is not None:
            return self._get_root(str(existing["id"]))
        root_id = str(uuid4())
        self._database.execute(
            """
            INSERT INTO file_index_roots(id, label, source_path, normalized_path, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                root_id,
                resolved.name or str(resolved),
                str(resolved),
                normalized,
                datetime.now(UTC).isoformat(),
            ),
        )
        if self._watcher is not None:
            self._watcher.sync_roots()
        return self._get_root(root_id)

    def remove_root(self, root_id: str) -> None:
        row = self._database.execute(
            "SELECT normalized_path FROM file_index_roots WHERE id = ?", (root_id,)
        ).fetchone()
        if row is None:
            raise KeyError(root_id)
        # 嵌套目录的条目可能一并删除；被保留的子根目录会在下轮刷新时补回。
        pattern = _prefix_pattern(str(row["normalized_path"]))
        self._delete_files_where(
            "normalized_path LIKE ? ESCAPE '\\'",
            (pattern,),
        )
        self._database.execute("DELETE FROM file_index_roots WHERE id = ?", (root_id,))
        if self._watcher is not None:
            self._watcher.sync_roots()

    def _get_root(self, root_id: str) -> FileIndexRoot:
        for root in self.status().roots:
            if root.id == root_id:
                return root
        raise KeyError(root_id)

    # ------------------------------------------------------------------ 刷新

    def refresh_async(self) -> FileIndexStatus:
        """在后台线程触发一次刷新；已有刷新在跑时直接返回当前状态。"""
        if self._refresh_lock.acquire(blocking=False):
            self._refresh_lock.release()
            threading.Thread(
                target=self._refresh_guarded, name="mkb-file-index", daemon=True
            ).start()
        return self.status()

    def refresh(self) -> FileIndexStatus:
        """同步刷新（测试与循环用）；已有刷新在跑时直接返回当前状态。"""
        if not self._refresh_lock.acquire(blocking=False):
            return self.status()
        try:
            self._refresh_locked()
        finally:
            self._refresh_lock.release()
        return self.status()

    def _refresh_guarded(self) -> None:
        if not self._refresh_lock.acquire(blocking=False):
            return
        try:
            self._refresh_locked()
        except Exception:
            _LOGGER.exception("File index refresh failed")
        finally:
            self._refresh_lock.release()

    def _refresh_locked(self) -> None:
        roots = self._database.execute(
            "SELECT * FROM file_index_roots ORDER BY created_at, id"
        ).fetchall()
        self._scanning = True
        try:
            # 父目录已经覆盖子目录时不再重复扫描，避免盘根 + 桌面这类
            # 默认目录同时存在时把磁盘扫两遍。
            normalized_roots = [str(row["normalized_path"]) for row in roots]
            for row in roots:
                normalized = str(row["normalized_path"])
                if any(
                    normalized != other
                    and normalized.startswith(other.rstrip(os.sep) + os.sep)
                    for other in normalized_roots
                ):
                    continue
                self._scan_root(
                    str(row["id"]), str(row["source_path"]), normalized
                )
            self._database.execute(
                """
                UPDATE file_index_state
                SET last_scan_at = ?, last_error = NULL
                WHERE singleton_id = 1
                """,
                (datetime.now(UTC).isoformat(),),
            )
        finally:
            self._scanning = False

    def _scan_root(self, root_id: str, source_path: str, normalized_root: str) -> None:
        root = Path(source_path)
        if not root.is_dir():
            self._set_root_error(root_id, "目录不可访问")
            return
        self._database.execute(
            "CREATE TEMP TABLE IF NOT EXISTS scan_current(path TEXT PRIMARY KEY)"
        )
        self._database.execute("DELETE FROM scan_current")
        batch: list[tuple[object, ...]] = []
        try:
            for dirpath, dirnames, filenames in os.walk(
                root, onerror=lambda _error: None, followlinks=False
            ):
                current = Path(dirpath)
                kept_dirs: list[str] = []
                for name in dirnames:
                    if not self._keep_dir(name, current, root):
                        continue
                    child = current / name
                    try:
                        # 不进入 junction/symlink，避免 OneDrive/系统链接成环。
                        if child.is_symlink() or child.is_junction():
                            continue
                    except (OSError, AttributeError):
                        pass
                    kept_dirs.append(name)
                dirnames[:] = kept_dirs
                for filename in filenames:
                    if filename.startswith("."):
                        continue
                    file_path = current / filename
                    row = self._file_row(file_path, root)
                    if row is None:
                        continue
                    batch.append(row)
                    if len(batch) >= _BATCH_SIZE:
                        self._flush_batch(batch)
                        batch.clear()
            if batch:
                self._flush_batch(batch)
            self._delete_files_where(
                """
                normalized_path LIKE ? ESCAPE '\\'
                  AND normalized_path NOT IN (SELECT path FROM scan_current)
                """,
                (_prefix_pattern(normalized_root),),
            )
        except OSError:
            self._set_root_error(root_id, "目录扫描失败")
            return
        self._database.execute("DELETE FROM scan_current")
        self._database.execute(
            "UPDATE file_index_roots SET last_scan_at = ?, last_error = NULL WHERE id = ?",
            (datetime.now(UTC).isoformat(), root_id),
        )

    @staticmethod
    def _is_drive_root(root: Path) -> bool:
        try:
            return root.parent == root
        except OSError:
            return False

    @staticmethod
    def _is_ignored_path(path: Path, scan_root: Path | None = None) -> bool:
        """增量更新与搜索兜底：系统/缓存目录里的文件永远不进结果。

        scan_root 是本次扫描的根目录：只有从磁盘根扫描时才跳过
        Windows/Program Files/AppData/Temp 等系统目录；用户手动添加
        E:\\Temp 这类目录时仍然尊重用户选择。
        """
        parts = path.parts
        if not parts:
            return False
        drive_scan = scan_root is not None and FileIndexService._is_drive_root(scan_root)
        for index, part in enumerate(parts[1:], start=1):
            lowered = part.casefold()
            if part.startswith(".") or lowered in _SKIP_DIRECTORY_NAMES:
                return True
            if drive_scan:
                if index == 1 and lowered in _SKIP_AT_DRIVE_ROOT:
                    return True
                # C:\Users\<用户>\AppData 与应用缓存；用户手动添加的目录不跳过。
                if lowered.startswith("appdata"):
                    return True
        return False

    def _file_row(
        self, path: Path, scan_root: Path | None = None
    ) -> tuple[object, ...] | None:
        if self._is_ignored_path(path, scan_root):
            return None
        if path.suffix.lower() not in _INDEXABLE_EXTENSIONS:
            return None
        try:
            stat = path.stat()
        except OSError:
            return None
        if not path.is_file():
            return None
        filename = sanitize_text(path.name)
        dirpath = sanitize_text(str(path.parent))
        safe_path = Path(dirpath) / filename
        full, initials = pinyin_keys(safe_path.stem)
        return (
            _normalize_path(safe_path),
            str(safe_path),
            filename,
            filename.casefold(),
            dirpath,
            safe_path.suffix.lower(),
            max(stat.st_size, 0),
            max(stat.st_mtime_ns, 0),
            full,
            initials,
        )

    def _flush_batch(self, batch: list[tuple[object, ...]]) -> None:
        with self._database.transaction():
            self._database.executemany(
                """
                INSERT INTO file_index_files(
                    normalized_path, source_path, name, name_lc, parent_path,
                    extension, size_bytes, modified_ns, pinyin_full, pinyin_initials
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(normalized_path) DO UPDATE SET
                    source_path = excluded.source_path,
                    name = excluded.name,
                    name_lc = excluded.name_lc,
                    parent_path = excluded.parent_path,
                    extension = excluded.extension,
                    size_bytes = excluded.size_bytes,
                    modified_ns = excluded.modified_ns,
                    pinyin_full = excluded.pinyin_full,
                    pinyin_initials = excluded.pinyin_initials
                """,
                batch,
            )
            self._database.executemany(
                "INSERT OR IGNORE INTO scan_current(path) VALUES (?)",
                ((row[0],) for row in batch),
            )
        self._sync_fts_batch(batch)

    def _set_root_error(self, root_id: str, message: str) -> None:
        self._database.execute(
            "UPDATE file_index_roots SET last_error = ? WHERE id = ?", (message, root_id)
        )

    @staticmethod
    def _keep_dir(name: str, parent: Path, root: Path) -> bool:
        lowered = name.lower()
        if name.startswith("."):
            return False
        if lowered in _SKIP_DIRECTORY_NAMES:
            return False
        if lowered == _APP_DATA_DIR_NAME:
            return False
        # 只在磁盘根目录屏蔽系统目录；D:\项目\Windows 这类用户目录仍保留。
        try:
            drive_root = root.parent == root
            at_drive_root = parent == root and drive_root
        except OSError:
            drive_root = False
            at_drive_root = False
        if drive_root and lowered.startswith("appdata"):
            return False
        return not (at_drive_root and lowered in _SKIP_AT_DRIVE_ROOT)

    # ------------------------------------------------------------------ 增量更新

    def upsert_path(self, path: Path, scan_root: Path | None = None) -> None:
        row = self._file_row(path.expanduser(), scan_root)
        if row is None:
            return
        with self._database.transaction():
            self._database.execute(
                """
                INSERT INTO file_index_files(
                    normalized_path, source_path, name, name_lc, parent_path,
                    extension, size_bytes, modified_ns, pinyin_full, pinyin_initials
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(normalized_path) DO UPDATE SET
                    source_path = excluded.source_path,
                    name = excluded.name,
                    name_lc = excluded.name_lc,
                    parent_path = excluded.parent_path,
                    extension = excluded.extension,
                    size_bytes = excluded.size_bytes,
                    modified_ns = excluded.modified_ns,
                    pinyin_full = excluded.pinyin_full,
                    pinyin_initials = excluded.pinyin_initials
                """,
                row,
            )
        self._sync_fts_batch([row])

    def remove_path(self, path: Path) -> None:
        self._delete_files_where(
            "normalized_path = ?",
            (_normalize_path(path.expanduser()),),
        )

    def remove_prefix(self, path: Path) -> None:
        self._delete_files_where(
            "normalized_path LIKE ? ESCAPE '\\'",
            (_prefix_pattern(_normalize_path(path.expanduser())),),
        )

    def scan_subtree(
        self, path: Path, scan_root: Path | None = None
    ) -> None:
        """增量加入一个新目录（用于新建/移入目录），不删除已有条目。"""
        root = path.expanduser()
        if not root.is_dir() or self._is_ignored_path(root, scan_root):
            return
        batch: list[tuple[object, ...]] = []
        for dirpath, dirnames, filenames in os.walk(
            root, onerror=lambda _error: None, followlinks=False
        ):
            current = Path(dirpath)
            dirnames[:] = [
                name for name in dirnames if self._keep_dir(name, current, root)
            ]
            for filename in filenames:
                if filename.startswith("."):
                    continue
                row = self._file_row(current / filename, scan_root)
                if row is None:
                    continue
                batch.append(row)
                if len(batch) >= _BATCH_SIZE:
                    self._flush_incremental(batch)
                    batch.clear()
        if batch:
            self._flush_incremental(batch)

    def _flush_incremental(self, batch: list[tuple[object, ...]]) -> None:
        with self._database.transaction():
            self._database.executemany(
                """
                INSERT INTO file_index_files(
                    normalized_path, source_path, name, name_lc, parent_path,
                    extension, size_bytes, modified_ns, pinyin_full, pinyin_initials
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(normalized_path) DO UPDATE SET
                    source_path = excluded.source_path,
                    name = excluded.name,
                    name_lc = excluded.name_lc,
                    parent_path = excluded.parent_path,
                    extension = excluded.extension,
                    size_bytes = excluded.size_bytes,
                    modified_ns = excluded.modified_ns,
                    pinyin_full = excluded.pinyin_full,
                    pinyin_initials = excluded.pinyin_initials
                """,
                batch,
            )
        self._sync_fts_batch(batch)

    def handle_fs_event(
        self,
        source: str,
        *,
        is_directory: bool,
        kind: Literal["created", "modified", "deleted", "moved"],
        destination: str | None = None,
        scan_root: Path | None = None,
    ) -> None:
        try:
            source_path = Path(source)
            if kind in ("deleted", "moved"):
                if is_directory:
                    self.remove_prefix(source_path)
                else:
                    self.remove_path(source_path)
            if kind in ("created", "moved") and destination:
                target = Path(destination)
                if is_directory:
                    threading.Thread(
                        target=self.scan_subtree,
                        args=(target, scan_root),
                        name="mkb-file-index-subtree",
                        daemon=True,
                    ).start()
                else:
                    self.upsert_path(target, scan_root)
            elif kind == "created" and is_directory:
                threading.Thread(
                    target=self.scan_subtree,
                    args=(source_path, scan_root),
                    name="mkb-file-index-subtree",
                    daemon=True,
                ).start()
            elif kind in ("created", "modified") and not is_directory:
                self.upsert_path(source_path, scan_root)
        except Exception:
            _LOGGER.debug("file index incremental update failed", exc_info=True)

    # ------------------------------------------------------------------ 搜索

    def search(
        self,
        query: str,
        *,
        limit: int = 20,
        imported_paths: frozenset[str] = frozenset(),
    ) -> list[LocalFileHit]:
        terms = _terms(query)
        if not terms or limit <= 0:
            return []
        # 先用最长词收窄候选，再在应用层校验所有词；SQL 数量很小的查询
        # （例如单个汉字）也能在 1.2 万条候选内按前缀/最近修改排序。
        primary = max(terms, key=len)
        needle = escape_like(primary.casefold())
        pattern = f"%{needle}%"
        prefix = f"{needle}%"
        def query_rows(include_parent: bool) -> list[sqlite3.Row]:
            clauses: list[str] = []
            params: list[object] = []
            for term in terms:
                escaped = escape_like(term.casefold())
                if include_parent:
                    clauses.append(
                        "(name_lc LIKE ? ESCAPE '\\' OR parent_path LIKE ? ESCAPE '\\' "
                        "OR pinyin_full LIKE ? ESCAPE '\\' OR pinyin_initials LIKE ? ESCAPE '\\')"
                    )
                    params.extend(
                        (f"%{escaped}%", f"%{escaped}%", f"%{escaped}%", f"%{escaped}%")
                    )
                else:
                    # 绝大多数搜索是在找文件名/拼音；父目录比对成本高，先不放进
                    # 主查询，只有主查询结果不够时才回退到全字段查询。
                    clauses.append(
                        "(name_lc LIKE ? ESCAPE '\\' "
                        "OR pinyin_full LIKE ? ESCAPE '\\' OR pinyin_initials LIKE ? ESCAPE '\\')"
                    )
                    params.extend((f"%{escaped}%", f"%{escaped}%", f"%{escaped}%"))
            return self._database.execute(
                f"""
                SELECT source_path, name, name_lc, parent_path, extension,
                       size_bytes, modified_ns, pinyin_full, pinyin_initials
                FROM file_index_files
                WHERE {" AND ".join(clauses)}
                ORDER BY
                  CASE
                    WHEN name_lc = ? THEN 0
                    WHEN name_lc LIKE ? ESCAPE '\\' THEN 1
                    WHEN pinyin_full = ? THEN 2
                    WHEN pinyin_initials = ? THEN 3
                    WHEN name_lc LIKE ? ESCAPE '\\' THEN 4
                    WHEN pinyin_full LIKE ? ESCAPE '\\' THEN 5
                    WHEN pinyin_initials LIKE ? ESCAPE '\\' THEN 6
                    ELSE 7
                  END,
                  modified_ns DESC
                LIMIT ?
                """,
                (*params, primary.casefold(), prefix, primary.casefold(),
                 primary.casefold(), pattern, pattern, pattern, _CANDIDATE_LIMIT),
            ).fetchall()

        def rows_for_ids(rowids: list[int]) -> list[sqlite3.Row]:
            result: list[sqlite3.Row] = []
            for index in range(0, len(rowids), 500):
                chunk = rowids[index : index + 500]
                placeholders = ",".join("?" for _ in chunk)
                result.extend(
                    self._database.execute(
                        f"""
                        SELECT source_path, name, name_lc, parent_path, extension,
                               size_bytes, modified_ns, pinyin_full, pinyin_initials
                        FROM file_index_files
                        WHERE rowid IN ({placeholders})
                        """,
                        tuple(chunk),
                    ).fetchall()
                )
            return result

        now_ns = time.time_ns()

        def score_rows(rows: list[sqlite3.Row]) -> list[_ScoredHit]:
            result: list[_ScoredHit] = []
            for row in rows:
                hit = self._score_row(row, terms, now_ns)
                if hit is not None:
                    result.append(hit)
            return result

        scored: list[_ScoredHit] = []
        fts_query = " ".join(_grams(term) for term in terms)
        if fts_query and all(len(term) >= 2 for term in terms):
            try:
                matched_ids = [
                    int(row[0])
                    for row in self._database.execute(
                        """
                        SELECT rowid FROM file_index_fts
                        WHERE file_index_fts MATCH ?
                        LIMIT ?
                        """,
                        (fts_query, _CANDIDATE_LIMIT),
                    )
                ]
            except sqlite3.OperationalError:
                matched_ids = []
            if matched_ids:
                scored = score_rows(rows_for_ids(matched_ids))

        # FTS 没命中（例如只输入一个汉字、或用父目录找人）时回退 SQL。
        if not scored:
            scored = score_rows(query_rows(False))
        # 文件名/拼音仍然没结果时再查父目录，兼顾速度与“按文件夹找”。
        if not scored:
            scored = score_rows(query_rows(True))
        scored.sort(key=lambda item: (-item.score, len(item.hit.name), item.hit.path))
        hits = []
        for item in scored[: min(limit, _FILE_OPEN_MAX)]:
            normalized = os.path.normcase(os.path.normpath(item.hit.path))
            hits.append(
                item.hit.model_copy(update={"already_imported": normalized in imported_paths})
            )
        return hits

    def recent(self, *, limit: int = 12) -> list[LocalFileHit]:
        # 多取一些再过滤，避免升级前残留的系统目录条目占满最近文件。
        rows = self._database.execute(
            """
            SELECT source_path, name, name_lc, parent_path, extension,
                   size_bytes, modified_ns, pinyin_full, pinyin_initials
            FROM file_index_files
            ORDER BY modified_ns DESC
            LIMIT ?
            """,
            (max(1, min(limit * 4, _FILE_OPEN_MAX)),),
        ).fetchall()
        hits = [
            self._hit_from_row(row, "name", 0.0)
            for row in rows
            if str(row["extension"]) in SUPPORTED_EXTENSIONS
            and not self._is_ignored_path(Path(str(row["source_path"])))
        ]
        return hits[: max(1, min(limit, _FILE_OPEN_MAX))]

    @staticmethod
    def _score_row(
        row: sqlite3.Row, terms: list[str], now_ns: int
    ) -> _ScoredHit | None:
        if FileIndexService._is_ignored_path(Path(str(row["source_path"]))):
            return None
        if str(row["extension"]) not in _INDEXABLE_EXTENSIONS:
            return None
        name_lc = str(row["name_lc"])
        parent = str(row["parent_path"]).casefold()
        extension = str(row["extension"])
        pinyin_full = str(row["pinyin_full"])
        pinyin_initials = str(row["pinyin_initials"])
        score = 0.0
        kind: Literal["name", "pinyin", "initials", "path"] = "name"
        for term in terms:
            lowered = term.casefold()
            # 用户直接输入扩展名（pdf/jpg/docx）时优先给出真实文件，而不是
            # 名字里恰好带 “pdf” 的脚本或图标。
            if lowered.lstrip(".") == extension.lstrip("."):
                score += 5.0
            if lowered in name_lc:
                if name_lc == lowered:
                    score += 10.0
                elif name_lc.startswith(lowered):
                    score += 8.0
                else:
                    score += 6.0
            elif lowered in pinyin_full:
                score += 4.5 if pinyin_full.startswith(lowered) else 3.0
                if kind == "name":
                    kind = "pinyin"
            elif lowered in pinyin_initials:
                # 短首字母（ht = 合同）容易被 http 这类英文名挤掉；
                # 首字母完全一致时按“名字前缀”级别打分。
                if pinyin_initials == lowered:
                    score += 8.5
                elif pinyin_initials.startswith(lowered):
                    score += 4.5
                else:
                    score += 2.5
                if kind == "name":
                    kind = "initials"
            elif lowered in parent:
                score += 1.2
                if kind == "name":
                    kind = "path"
            else:
                return None
        # 办公文档/PDF 等可导入文件优先于前端依赖、脚本缓存里的同名片段。
        if extension in SUPPORTED_EXTENSIONS:
            score += 0.3
        age_days = max((now_ns - int(row["modified_ns"])) / 86_400_000_000_000, 0.0)
        score += max(0.0, 0.5 - 0.5 * min(age_days, 365.0) / 365.0)
        return _ScoredHit(FileIndexService._hit_from_row(row, kind, score), score)

    @staticmethod
    def _hit_from_row(
        row: sqlite3.Row,
        kind: Literal["name", "pinyin", "initials", "path"],
        score: float,
    ) -> LocalFileHit:
        del score
        extension = str(row["extension"])
        return LocalFileHit(
            path=str(row["source_path"]),
            name=str(row["name"]),
            parent_path=str(row["parent_path"]),
            extension=extension,
            size_bytes=int(row["size_bytes"]),
            modified_ns=int(row["modified_ns"]),
            importable=extension in SUPPORTED_EXTENSIONS,
            match_kind=kind,
        )

    # ------------------------------------------------------------------ 打开

    def open_file(self, path: str) -> Path:
        target = Path(path)
        if not target.is_file():
            raise FileNotFoundError(path)
        os.startfile(target)
        return target

    def open_folder(self, path: str) -> Path:
        target = Path(path)
        if not target.exists():
            raise FileNotFoundError(path)
        if target.is_dir():
            subprocess.Popen(["explorer", str(target)])
        else:
            subprocess.Popen(["explorer", "/select,", str(target)])
        return target


class _FileIndexEventHandler:
    """watchdog 事件转成单条索引更新；目录事件在后台扫描，避免阻塞监听线程。"""

    def __init__(self, service: FileIndexService, root: Path) -> None:
        self._service = service
        self._root = root

    def dispatch(self, event: object) -> None:
        source = getattr(event, "src_path", None)
        if not source:
            return
        try:
            self._route(event, str(source))
        except UnicodeDecodeError:
            # watchdog 在 Windows 上解析含非法 UTF-16 代理对的文件名时会崩
            # （崩溃发生在它自己的读目录线程，会把整个监听线程带死）。
            # 这里兜不住它内部线程，但保证我们的事件处理不添乱；
            # 监听线程崩溃由 FileIndexWatcher.start 的周期性 sync 兜底。
            _LOGGER.warning("文件名包含无法解码的字符，跳过该事件: %r", source[:200])
        except Exception:
            _LOGGER.exception("文件索引事件处理失败: %s", str(source)[:200])

    def _route(self, event: object, source: str) -> None:
        is_directory = bool(getattr(event, "is_directory", False))
        event_type = type(event).__name__
        if event_type == "FileMovedEvent":
            destination = getattr(event, "dest_path", None)
            self._service.handle_fs_event(
                str(source),
                is_directory=is_directory,
                kind="moved",
                destination=str(destination) if destination else None,
                scan_root=self._root,
            )
        elif event_type == "FileDeletedEvent":
            self._service.handle_fs_event(
                source,
                is_directory=is_directory,
                kind="deleted",
                scan_root=self._root,
            )
        elif event_type == "FileCreatedEvent":
            self._service.handle_fs_event(
                source,
                is_directory=is_directory,
                kind="created",
                scan_root=self._root,
            )
        elif event_type in ("FileModifiedEvent", "DirModifiedEvent"):
            if not is_directory:
                self._service.handle_fs_event(
                    source,
                    is_directory=False,
                    kind="modified",
                    scan_root=self._root,
                )


class FileIndexWatcher:
    """为每个索引根挂一个递归 watchdog，提供 Listary 式即时新增/改名/删除。"""

    def __init__(self, service: FileIndexService) -> None:
        self._service = service
        self._observer: object | None = None
        self._handlers: dict[str, object] = {}
        self._scheduled: dict[str, object] = {}
        self._lock = threading.Lock()
        service.attach_watcher(self)

    def start(self) -> None:
        try:
            from watchdog.observers import Observer
        except Exception:
            _LOGGER.warning("watchdog unavailable; file index falls back to periodic refresh")
            return
        with self._lock:
            if self._observer is not None:
                return
            self._observer = Observer()
            self._observer.start()
        self.sync_roots()

    def stop(self) -> None:
        with self._lock:
            observer = self._observer
            self._observer = None
            self._scheduled.clear()
            self._handlers.clear()
        if observer is not None:
            observer.stop()  # type: ignore[attr-defined]
            observer.join(timeout=3)  # type: ignore[attr-defined]

    def sync_roots(self) -> None:
        with self._lock:
            observer = self._observer
            if observer is None:
                return
            roots = self._service.status().roots
            wanted = {root.path: root for root in roots}
            for path in list(self._scheduled):
                if path not in wanted:
                    watch = self._scheduled.pop(path)
                    self._handlers.pop(path, None)
                    observer.unschedule(watch)  # type: ignore[attr-defined]
            for path in wanted:
                if path in self._scheduled:
                    continue
                try:
                    handler = _FileIndexEventHandler(self._service, Path(path))
                    watch = observer.schedule(handler, path, recursive=True)  # type: ignore[attr-defined]
                    self._scheduled[path] = watch
                    self._handlers[path] = handler
                except Exception:
                    _LOGGER.warning("cannot watch file index root: %s", path, exc_info=True)
