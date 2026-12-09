"""文档存储位置：上传副本的根目录可配置，更改位置时自动迁移。

托管副本（导入时复制进应用目录的文件）集中放在 uploads 根目录下；
用户把它换到别的盘时，把旧目录里的文件逐个搬走并同步更新数据库记录，
最后清空旧目录。用户以“引用原文件”方式导入的路径不在旧目录内，不受影响。
"""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from mkb_core.service.catalog import Catalog


class StorageUsage(BaseModel):
    model_config = ConfigDict(frozen=True)
    uploads_root: str
    default_root: str
    is_default: bool
    file_count: int
    total_bytes: int


class MigrationResult(BaseModel):
    model_config = ConfigDict(frozen=True)
    moved: int
    skipped_missing: int
    new_root: str
    freed_bytes: int


class StorageService:
    def __init__(self, config_path: Path, catalog: Catalog, default_root: Path) -> None:
        self._config_path = config_path
        self._catalog = catalog
        self._default_root = default_root.resolve()
        self._lock = threading.Lock()
        self._migrating = False
        self._configured: Path | None = self._load()

    def _load(self) -> Path | None:
        try:
            payload = json.loads(self._config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        root = payload.get("uploads_root") if isinstance(payload, dict) else None
        if not isinstance(root, str) or not root.strip():
            return None
        return Path(root.strip())

    def _persist(self, root: Path) -> None:
        self._config_path.parent.mkdir(parents=True, exist_ok=True)
        self._config_path.write_text(
            json.dumps({"uploads_root": str(root)}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @property
    def is_migrating(self) -> bool:
        return self._migrating

    def uploads_root(self) -> Path:
        return self._configured or self._default_root

    def _tree_usage(self, root: Path) -> tuple[int, int]:
        file_count = 0
        total_bytes = 0
        if not root.exists():
            return 0, 0
        for path in root.rglob("*"):
            if path.is_file():
                file_count += 1
                total_bytes += path.stat().st_size
        return file_count, total_bytes

    def usage(self) -> StorageUsage:
        root = self.uploads_root()
        file_count, total_bytes = self._tree_usage(root)
        return StorageUsage(
            uploads_root=str(root),
            default_root=str(self._default_root),
            is_default=root == self._default_root,
            file_count=file_count,
            total_bytes=total_bytes,
        )

    def change_uploads_root(self, new_root: Path) -> MigrationResult:
        old_root = self.uploads_root()
        resolved = new_root.expanduser().resolve()
        if resolved == old_root:
            raise ValueError("新的存储位置和当前位置相同。")
        self._validate_writable(resolved)

        with self._lock:
            self._migrating = True
            try:
                moved, skipped_missing, moved_bytes = self._migrate_documents(old_root, resolved)
                self._configured = resolved
                self._persist(resolved)
                freed = self._cleanup_old_tree(old_root, resolved)
                return MigrationResult(
                    moved=moved,
                    skipped_missing=skipped_missing,
                    new_root=str(resolved),
                    freed_bytes=freed + moved_bytes,
                )
            finally:
                self._migrating = False

    @staticmethod
    def _validate_writable(root: Path) -> None:
        try:
            root.mkdir(parents=True, exist_ok=True)
            probe = root / ".mkb-write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except OSError as error:
            raise ValueError(f"这个位置无法写入，请换一个目录。（{error}）") from error

    def _migrate_documents(self, old_root: Path, new_root: Path) -> tuple[int, int, int]:
        moved = 0
        skipped_missing = 0
        moved_bytes = 0
        for document_id, source in self._catalog.documents_with_source_under(old_root):
            if not source.exists():
                skipped_missing += 1
                continue
            destination = new_root / source.relative_to(old_root)
            destination.parent.mkdir(parents=True, exist_ok=True)
            size = source.stat().st_size
            shutil.move(str(source), str(destination))
            self._catalog.update_document_source(document_id, destination)
            moved += 1
            moved_bytes += size
        return moved, skipped_missing, moved_bytes

    @staticmethod
    def _cleanup_old_tree(old_root: Path, new_root: Path) -> int:
        """清空旧目录里的残留（含已失效的空目录），返回释放的字节数。"""
        if old_root == new_root or new_root.is_relative_to(old_root):
            return 0
        freed = 0
        if old_root.exists():
            for path in old_root.rglob("*"):
                if path.is_file():
                    freed += path.stat().st_size
            shutil.rmtree(old_root, ignore_errors=True)
        return freed
