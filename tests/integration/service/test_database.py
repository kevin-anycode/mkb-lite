import sqlite3
import sys
from pathlib import Path

import pytest

from mkb_core.service.database import ApplicationDatabase


def _migration_count() -> int:
    """迁移目录里的编号即目标 schema_version；断言动态化后新增迁移不再改测试。"""
    module_file = Path(sys.modules[ApplicationDatabase.__module__].__file__)
    return len(list(module_file.with_name("migrations").glob("[0-9][0-9][0-9]_*.sql")))


def test_database_migrates_once_and_reopens(tmp_path: Path) -> None:
    path = tmp_path / "database" / "app.db"
    backups = tmp_path / "backups"

    first = ApplicationDatabase.open(path, backups)
    assert first.schema_version == _migration_count()
    assert {
        "knowledge_bases",
        "library_documents",
        "import_roots",
        "jobs",
        "job_items",
        "conversations",
        "messages",
        "favorites",
        "settings",
        "schema_migrations",
        "import_root_files",
        "model_installation",
    }.issubset(first.table_names())
    first.close()

    second = ApplicationDatabase.open(path, backups)
    assert second.schema_version == _migration_count()
    second.close()
    assert list(backups.glob("*.db")) == []


def test_failed_migration_rolls_back_and_keeps_backup(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    backups = tmp_path / "backups"
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    (migrations / "001_initial.sql").write_text(
        "CREATE TABLE example(id TEXT PRIMARY KEY);",
        encoding="utf-8",
    )
    database = ApplicationDatabase.open(path, backups, migrations_directory=migrations)
    database.close()
    (migrations / "002_broken.sql").write_text(
        "CREATE TABLE should_rollback(id TEXT); INVALID SQL;",
        encoding="utf-8",
    )

    with pytest.raises(sqlite3.DatabaseError):
        ApplicationDatabase.open(path, backups, migrations_directory=migrations)

    recovered = ApplicationDatabase.open(
        path,
        backups,
        migrations_directory=migrations,
        target_version=1,
    )
    assert recovered.schema_version == 1
    assert "should_rollback" not in recovered.table_names()
    recovered.close()
    assert len(list(backups.glob("app-before-2-*.db"))) == 1
