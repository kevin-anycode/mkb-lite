from pathlib import Path

from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.file_index import FileIndexService


def _make_service(tmp_path: Path) -> tuple[FileIndexService, ApplicationDatabase]:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    return FileIndexService(database), database


def _make_tree(tmp_path: Path) -> Path:
    root = tmp_path / "资料"
    (root / "子目录").mkdir(parents=True)
    (root / "合同2024.docx").write_text("a", encoding="utf-8")
    (root / "周报.pdf").write_text("b", encoding="utf-8")
    (root / "notes.txt").write_text("c", encoding="utf-8")
    (root / "子目录" / "photo.jpg").write_text("d", encoding="utf-8")
    (root / ".hidden.md").write_text("e", encoding="utf-8")
    return root


def test_add_root_deduplicates_by_normalized_path(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    root = _make_tree(tmp_path)
    first = service.add_root(root)
    second = service.add_root(root)
    assert first.id == second.id
    assert len(service.status().roots) == 1
    database.close()


def test_refresh_indexes_all_visible_files_and_skips_hidden(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    root = _make_tree(tmp_path)
    service.add_root(root)
    status = service.refresh()
    assert status.total_files == 4
    assert status.scanning is False
    assert status.last_scan_at is not None
    database.close()


def test_search_matches_name_pinyin_and_initials(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    service.add_root(_make_tree(tmp_path))
    service.refresh()
    by_name = service.search("合同")
    assert [hit.name for hit in by_name] == ["合同2024.docx"]
    assert by_name[0].match_kind == "name"
    assert by_name[0].importable is True
    assert service.search("ht")[0].match_kind == "initials"
    assert service.search("hetong")[0].match_kind == "pinyin"
    assert service.search("zhou")[0].name == "周报.pdf"
    assert service.search("jpg")[0].importable is False
    assert service.search("不存在词") == []
    database.close()


def test_search_escapes_like_wildcards(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    root = tmp_path / "wild"
    root.mkdir()
    (root / "100%纯棉报告.txt").write_text("x", encoding="utf-8")
    (root / "ab.txt").write_text("y", encoding="utf-8")
    service.add_root(root)
    service.refresh()
    assert service.search("100%")[0].name == "100%纯棉报告.txt"
    assert service.search("a_b") == []  # 下划线不当作任意通配符
    database.close()


def test_refresh_removes_missing_files_and_error_roots_keep_entries(
    tmp_path: Path,
) -> None:
    service, database = _make_service(tmp_path)
    root = _make_tree(tmp_path)
    service.add_root(root)
    service.refresh()
    (root / "notes.txt").unlink()
    service.refresh()
    assert service.search("notes") == []
    assert service.search("合同") != []

    (root / "合同2024.docx").write_text("changed", encoding="utf-8")
    service.refresh()
    assert service.status().total_files == 3
    database.close()


def test_missing_root_records_error_without_wiping(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    root = _make_tree(tmp_path)
    service.add_root(root)
    service.refresh()
    import shutil

    shutil.rmtree(root)
    status = service.refresh()
    assert status.total_files == 4
    assert status.roots[0].last_error == "目录不可访问"
    database.close()


def test_remove_root_deletes_its_entries(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    root = _make_tree(tmp_path)
    registered = service.add_root(root)
    service.refresh()
    service.remove_root(registered.id)
    status = service.status()
    assert status.roots == ()
    assert status.total_files == 0
    try:
        service.remove_root(registered.id)
    except KeyError:
        pass
    else:
        raise AssertionError("expected KeyError for unknown root")
    database.close()


def test_search_marks_already_imported_paths(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    root = _make_tree(tmp_path)
    service.add_root(root)
    service.refresh()
    imported = frozenset({str((root / "合同2024.docx").resolve()).casefold()})
    hits = service.search("合同", imported_paths=imported)
    assert hits[0].already_imported is True
    others = service.search("txt")
    assert all(not hit.already_imported for hit in others)
    database.close()


def test_refresh_is_mutually_exclusive(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    service.add_root(_make_tree(tmp_path))
    first = service.refresh()
    second = service.refresh()
    assert first.total_files == second.total_files
    database.close()


def test_search_falls_back_to_parent_path_and_prefers_real_pdf(
    tmp_path: Path,
) -> None:
    service, database = _make_service(tmp_path)
    root = tmp_path / "客户资料"
    root.mkdir()
    (root / "报价单.pdf").write_text("x", encoding="utf-8")
    (root / "pdf-notes.txt").write_text("y", encoding="utf-8")
    service.add_root(root)
    service.refresh()

    # 文件名里没有“客户”，仍能通过父目录找到。
    by_folder = service.search("客户")
    assert {hit.name for hit in by_folder} == {"报价单.pdf", "pdf-notes.txt"}
    assert by_folder[0].match_kind == "path"

    # 输入扩展名时，真实 PDF 排在“名字以 pdf 开头”的文本前面。
    assert service.search("pdf")[0].name == "报价单.pdf"
    database.close()


def test_short_pinyin_initials_outranks_english_substring(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    root = tmp_path / "拼音"
    root.mkdir()
    (root / "合同.docx").write_text("x", encoding="utf-8")
    (root / "http_notes.txt").write_text("y", encoding="utf-8")
    service.add_root(root)
    service.refresh()

    hits = service.search("ht")
    assert hits[0].name == "合同.docx"
    assert hits[0].match_kind == "initials"
    database.close()


def test_index_only_keeps_document_like_extensions(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    root = tmp_path / "类型"
    root.mkdir()
    (root / "报告.pdf").write_text("x", encoding="utf-8")
    (root / "main.py").write_text("y", encoding="utf-8")
    (root / "cache.json").write_text("z", encoding="utf-8")
    service.add_root(root)
    service.refresh()

    assert [hit.name for hit in service.search("报告")] == ["报告.pdf"]
    assert service.search("main") == []
    assert service.search("cache") == []
    database.close()
