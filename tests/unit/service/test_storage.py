import json
from pathlib import Path

import pytest

from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.storage import StorageService


@pytest.fixture
def database(tmp_path: Path) -> ApplicationDatabase:
    return ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")


def insert_document(database: ApplicationDatabase, source_path: Path) -> None:
    database.execute(
        """
        INSERT INTO knowledge_bases(id, name, normalized_name, color, created_at, updated_at)
        VALUES ('kb-1', '测试库', '测试库', 'blue', '2026-09-29T00:00:00Z', '2026-09-29T00:00:00Z')
        ON CONFLICT(id) DO NOTHING
        """
    )
    database.execute(
        """
        INSERT INTO library_documents(
            id, knowledge_base_id, source_path, normalized_path, content_hash,
            media_type, size_bytes, modified_ns, status, error_code, error_message,
            created_at, updated_at
        ) VALUES (?, 'kb-1', ?, ?, 'hash', 'application/pdf', 1, 0, 'READY', NULL, NULL,
                  '2026-09-29T00:00:00Z', '2026-09-29T00:00:00Z')
        """,
        (
            f"doc-{abs(hash(str(source_path)))}",
            str(source_path),
            str(source_path).casefold(),
        ),
    )


def test_change_uploads_root_moves_files_and_updates_records(tmp_path: Path, database: ApplicationDatabase) -> None:
    old_root = tmp_path / "old-uploads"
    kept = old_root / "aaa" / "手动.pdf"
    kept.parent.mkdir(parents=True)
    kept.write_bytes(b"pdf-bytes")
    insert_document(database, kept)
    # 已失效的记录：文件早已不在磁盘上
    insert_document(database, old_root / "bbb" / "丢失.pdf")
    # 用户引用的原文件（不在旧目录内）不允许被搬动
    outside = tmp_path / "原始资料" / "外部的.pdf"
    outside.parent.mkdir(parents=True)
    outside.write_bytes(b"outside")
    insert_document(database, outside)

    catalog = Catalog(database)
    config_path = tmp_path / "config" / "storage.json"
    service = StorageService(config_path, catalog, old_root)

    new_root = tmp_path / "docs" / "mkb-files"
    result = service.change_uploads_root(new_root)

    assert result.moved == 1
    assert result.skipped_missing == 1
    assert Path(result.new_root) == new_root
    moved_file = new_root / "aaa" / "手动.pdf"
    assert moved_file.read_bytes() == b"pdf-bytes"
    assert not kept.exists()
    assert outside.read_bytes() == b"outside"

    # 数据库记录指向新位置
    matches = catalog.documents_with_source_under(new_root)
    assert len(matches) == 1
    assert matches[0][1] == moved_file

    # 旧目录已清空，新配置已持久化，后续上传走新目录
    assert not old_root.exists()
    assert service.uploads_root() == new_root
    assert json.loads(config_path.read_text(encoding="utf-8"))["uploads_root"] == str(new_root)
    usage = service.usage()
    assert usage.is_default is False
    assert usage.file_count == 1
    assert usage.total_bytes == len(b"pdf-bytes")

    database.close()


def test_change_to_same_root_is_rejected(tmp_path: Path, database: ApplicationDatabase) -> None:
    old_root = tmp_path / "uploads"
    old_root.mkdir()
    service = StorageService(tmp_path / "storage.json", Catalog(database), old_root)
    with pytest.raises(ValueError):
        service.change_uploads_root(old_root)
    database.close()


def test_unwritable_target_is_rejected(tmp_path: Path, database: ApplicationDatabase) -> None:
    blocker = tmp_path / "占位文件.txt"
    blocker.write_text("not a dir", encoding="utf-8")
    service = StorageService(tmp_path / "storage.json", Catalog(database), tmp_path / "uploads")
    with pytest.raises(ValueError):
        service.change_uploads_root(blocker / "sub")
    database.close()


def test_default_root_used_when_config_missing_or_broken(tmp_path: Path, database: ApplicationDatabase) -> None:
    default_root = tmp_path / "uploads"
    config_path = tmp_path / "config" / "storage.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text("not-json", encoding="utf-8")
    service = StorageService(config_path, Catalog(database), default_root)
    assert service.uploads_root() == default_root
    assert service.usage().is_default is True
    database.close()
