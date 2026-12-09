from __future__ import annotations

from pathlib import Path

import pytest

from mkb_core.domain.errors import MkbError
from mkb_core.service.batch_rename import BatchRenameService, RenameRule
from mkb_core.service.database import ApplicationDatabase


def _service(tmp_path: Path) -> tuple[BatchRenameService, ApplicationDatabase]:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    return BatchRenameService(database), database


def test_preview_applies_replace_prefix_and_numbering(tmp_path: Path) -> None:
    service, database = _service(tmp_path)
    try:
        first = tmp_path / "a.txt"
        second = tmp_path / "b.txt"
        first.write_text("a", encoding="utf-8")
        second.write_text("b", encoding="utf-8")

        preview = service.preview(
            [str(first), str(second)],
            RenameRule(
                find="a",
                replace="A",
                prefix="项目_",
                numbering=True,
                number_digits=2,
            ),
        )

        assert [item.new_name for item in preview.items] == [
            "项目_A_01.txt",
            "项目_b_02.txt",
        ]
        assert preview.ready_count == 2
        assert preview.can_apply is True
    finally:
        database.close()


def test_preview_reports_existing_target_as_conflict(tmp_path: Path) -> None:
    service, database = _service(tmp_path)
    try:
        source = tmp_path / "a.txt"
        source.write_text("a", encoding="utf-8")
        (tmp_path / "x.txt").write_text("x", encoding="utf-8")

        preview = service.preview(
            [str(source)],
            RenameRule(find="a", replace="x"),
        )

        item = preview.items[0]
        assert item.status == "conflict"
        assert "已存在" in item.reason
        assert preview.can_apply is False
    finally:
        database.close()


def test_preview_rejects_invalid_and_reserved_names(tmp_path: Path) -> None:
    service, database = _service(tmp_path)
    try:
        source = tmp_path / "a.txt"
        source.write_text("a", encoding="utf-8")

        invalid = service.preview([str(source)], RenameRule(prefix="a/b"))
        assert invalid.items[0].status == "invalid"

        reserved = service.preview(
            [str(source)],
            RenameRule(find="a", replace="", prefix="CON"),
        )
        assert reserved.items[0].status == "invalid"
        assert "保留" in reserved.items[0].reason
    finally:
        database.close()


def test_apply_renames_and_undo_restores(tmp_path: Path) -> None:
    service, database = _service(tmp_path)
    try:
        first = tmp_path / "合同一.txt"
        second = tmp_path / "合同二.txt"
        first.write_text("1", encoding="utf-8")
        second.write_text("2", encoding="utf-8")

        result = service.apply(
            [str(first), str(second)],
            RenameRule(prefix="2026_"),
        )

        assert result.renamed_count == 2
        assert result.rename_id
        assert (tmp_path / "2026_合同一.txt").is_file()
        assert (tmp_path / "2026_合同二.txt").is_file()

        undo = service.undo(result.rename_id)

        assert undo.restored_count == 2
        assert (tmp_path / "合同一.txt").is_file()
        assert (tmp_path / "合同二.txt").is_file()
        assert not (tmp_path / "2026_合同一.txt").exists()

        with pytest.raises(MkbError):
            service.undo(result.rename_id)
    finally:
        database.close()


def test_apply_skips_conflicts_and_never_overwrites(tmp_path: Path) -> None:
    service, database = _service(tmp_path)
    try:
        source = tmp_path / "a.txt"
        source.write_text("a", encoding="utf-8")
        existing = tmp_path / "x.txt"
        existing.write_text("keep", encoding="utf-8")

        preview = service.preview([str(source)], RenameRule(find="a", replace="x"))
        assert preview.conflict_count == 1

        with pytest.raises(MkbError):
            service.apply([str(source)], RenameRule(find="a", replace="x"))

        assert existing.read_text(encoding="utf-8") == "keep"
        assert source.read_text(encoding="utf-8") == "a"
    finally:
        database.close()


def test_case_only_rename_is_supported(tmp_path: Path) -> None:
    service, database = _service(tmp_path)
    try:
        source = tmp_path / "report.txt"
        source.write_text("x", encoding="utf-8")

        result = service.apply([str(source)], RenameRule(case="upper"))

        assert result.renamed_count == 1
        assert (tmp_path / "REPORT.txt").is_file()

        undo = service.undo(result.rename_id)

        assert undo.restored_count == 1
        assert (tmp_path / "report.txt").is_file()
    finally:
        database.close()


def test_operation_history_lists_recent_renames_with_undo_state(
    tmp_path: Path,
) -> None:
    service, database = _service(tmp_path)
    try:
        first = tmp_path / "甲.txt"
        second = tmp_path / "乙.txt"
        first.write_text("1", encoding="utf-8")
        second.write_text("2", encoding="utf-8")

        older = service.apply([str(first)], RenameRule(prefix="旧_"))
        newer = service.apply([str(second)], RenameRule(prefix="新_"))

        history = service.list_operations(limit=10)

        assert [item.id for item in history] == [newer.rename_id, older.rename_id]
        assert history[0].file_count == 1
        assert history[0].names == ("新_乙.txt",)
        assert history[0].folder == str(tmp_path)
        assert history[0].undone is False
        assert history[1].names == ("旧_甲.txt",)

        service.undo(older.rename_id)
        history = service.list_operations(limit=10)

        assert [item.undone for item in history] == [False, True]

        assert service.list_operations(limit=1)[0].id == newer.rename_id
    finally:
        database.close()
