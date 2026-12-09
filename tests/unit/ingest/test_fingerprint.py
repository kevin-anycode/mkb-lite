from pathlib import Path

from mkb_core.ingest.fingerprint import fingerprint_file


def test_same_content_has_same_document_id(tmp_path: Path) -> None:
    first = tmp_path / "合同 A.txt"
    second = tmp_path / "合同 B.txt"
    first.write_text("交付日期为 2026-10-01", encoding="utf-8")
    second.write_bytes(first.read_bytes())

    first_fingerprint = fingerprint_file(first)
    second_fingerprint = fingerprint_file(second)

    assert first_fingerprint.id == second_fingerprint.id
    assert first_fingerprint.content_hash == second_fingerprint.content_hash
    assert first_fingerprint.path == first.resolve()
    assert second_fingerprint.path == second.resolve()


def test_changed_content_changes_document_id(tmp_path: Path) -> None:
    document = tmp_path / "合同.txt"
    document.write_text("版本一", encoding="utf-8")
    first = fingerprint_file(document)
    document.write_text("版本二", encoding="utf-8")

    assert fingerprint_file(document).id != first.id


def test_media_type_is_inferred_from_extension(tmp_path: Path) -> None:
    document = tmp_path / "说明.md"
    document.write_text("# 标题", encoding="utf-8")

    assert fingerprint_file(document).media_type == "text/markdown"
