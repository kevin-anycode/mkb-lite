from pathlib import Path

from mkb_core.domain.search import SearchFilters
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.importer import ImportWorker
from mkb_core.service.jobs import JobService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService
from mkb_core.service.watcher import DirectoryWatcher


def test_reconcile_detects_create_modify_move_and_delete(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    knowledge_base = catalog.create_knowledge_base("工作", "blue")
    jobs = JobService(database)
    watcher = DirectoryWatcher(database, jobs, catalog)
    folder = tmp_path / "同步目录"
    folder.mkdir()
    original = folder / "原名称.txt"
    original.write_text("项目编号 P-001", encoding="utf-8")
    root = watcher.register(knowledge_base.id, folder)
    worker = ImportWorker(jobs, catalog, tmp_path / "indexes", HashEmbeddingProvider())

    created = watcher.reconcile(root.id)
    assert created.created == (original.resolve(),)
    assert created.modified == ()
    assert created.moved == ()
    assert created.deleted == ()
    assert created.import_job_id is not None
    assert worker.run_next() is not None

    original.write_text("项目编号 P-002", encoding="utf-8")
    modified = watcher.reconcile(root.id)
    assert modified.modified == (original.resolve(),)
    assert worker.run_next() is not None

    renamed = folder / "新名称.txt"
    original.rename(renamed)
    moved = watcher.reconcile(root.id)
    assert moved.moved == ((original.resolve(), renamed.resolve()),)
    assert moved.created == ()
    assert moved.deleted == ()
    assert worker.run_next() is not None

    renamed.unlink()
    deleted = watcher.reconcile(root.id)
    assert deleted.deleted == (renamed.resolve(),)
    assert deleted.import_job_id is None
    assert catalog.find_document_by_path(knowledge_base.id, renamed).status == "MISSING"
    database.close()


def test_reconcile_does_not_misclassify_duplicate_content_as_move(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    knowledge_base = catalog.create_knowledge_base("工作", "blue")
    jobs = JobService(database)
    watcher = DirectoryWatcher(database, jobs, catalog)
    folder = tmp_path / "资料"
    folder.mkdir()
    first = folder / "一.txt"
    second = folder / "二.txt"
    first.write_text("相同内容", encoding="utf-8")
    second.write_text("相同内容", encoding="utf-8")
    root = watcher.register(knowledge_base.id, folder)
    watcher.reconcile(root.id)
    replacement = folder / "三.txt"
    first.rename(replacement)

    result = watcher.reconcile(root.id)

    assert result.moved == ()
    assert result.created == (replacement.resolve(),)
    assert result.deleted == (first.resolve(),)
    database.close()


def test_monitored_deletion_removes_searchable_content(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    kb = catalog.create_knowledge_base("同步库", "blue")
    jobs = JobService(database)
    indexes = tmp_path / "indexes"
    watcher = DirectoryWatcher(database, jobs, catalog, SourceService(catalog, indexes))
    folder = tmp_path / "docs"
    folder.mkdir()
    source = folder / "note.txt"
    source.write_text("唯一标记 ABC7788", encoding="utf-8")
    root = watcher.register(kb.id, folder)
    watcher.reconcile(root.id)
    ImportWorker(jobs, catalog, indexes, HashEmbeddingProvider()).run_next()
    search = SearchService(indexes, HashEmbeddingProvider())
    assert search.search("ABC7788", (kb.id,), SearchFilters()).total == 1

    source.unlink()
    watcher.reconcile(root.id)
    assert search.search("ABC7788", (kb.id,), SearchFilters()).total == 0
    assert catalog.list_documents(kb.id).total == 0
    database.close()


def test_missing_monitored_directory_does_not_erase_snapshot(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    kb = catalog.create_knowledge_base("同步库", "blue")
    watcher = DirectoryWatcher(database, JobService(database), catalog)
    folder = tmp_path / "docs"
    folder.mkdir()
    source = folder / "note.txt"
    source.write_text("keep", encoding="utf-8")
    root = watcher.register(kb.id, folder)
    watcher.reconcile(root.id)
    source.unlink()
    folder.rmdir()

    try:
        watcher.reconcile(root.id)
    except FileNotFoundError:
        pass
    else:
        raise AssertionError("missing root should report an error")
    assert watcher.list_roots(kb.id)[0].last_error is not None
    assert database.execute("SELECT COUNT(*) AS n FROM import_root_files").fetchone()["n"] == 1
    database.close()


def test_watch_loop_uses_roots_saved_before_restart(tmp_path: Path) -> None:
    from mkb_core.runtime.service_host import DirectoryWatchLoop

    database_path = tmp_path / "app.db"
    backups = tmp_path / "backups"
    database = ApplicationDatabase.open(database_path, backups)
    catalog = Catalog(database)
    kb = catalog.create_knowledge_base("同步库", "blue")
    folder = tmp_path / "docs"
    folder.mkdir()
    first = DirectoryWatcher(database, JobService(database), catalog)
    first.register(kb.id, folder)
    database.close()

    reopened = ApplicationDatabase.open(database_path, backups)
    jobs = JobService(reopened)
    restarted = DirectoryWatcher(reopened, jobs, Catalog(reopened))
    (folder / "new.txt").write_text("restart", encoding="utf-8")
    loop = DirectoryWatchLoop(restarted)
    assert loop.run_once() == 1
    assert jobs.active_job_count() == 1
    reopened.close()
