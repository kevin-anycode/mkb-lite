from pathlib import Path

import pytest

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.domain.models import SourceDocument
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase


def open_catalog(tmp_path: Path) -> tuple[Catalog, ApplicationDatabase]:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    return Catalog(database), database


def source(document_id: str, path: Path) -> SourceDocument:
    return SourceDocument(
        id=document_id,
        path=path,
        content_hash=f"hash-{document_id}",
        size_bytes=12,
        modified_ns=42,
        media_type="text/plain",
    )


def test_catalog_trims_names_and_rejects_case_insensitive_duplicates(tmp_path: Path) -> None:
    catalog, database = open_catalog(tmp_path)
    try:
        created = catalog.create_knowledge_base("  工作资料  ", "blue")

        assert created.name == "工作资料"
        assert created.document_count == 0
        with pytest.raises(MkbError) as captured:
            catalog.create_knowledge_base("工作资料", "green")
        assert captured.value.code is ErrorCode.KNOWLEDGE_BASE_NAME_CONFLICT
    finally:
        database.close()


def test_document_counts_are_derived_and_delete_is_isolated(tmp_path: Path) -> None:
    catalog, database = open_catalog(tmp_path)
    try:
        work = catalog.create_knowledge_base("工作", "blue")
        personal = catalog.create_knowledge_base("个人", "orange")
        catalog.upsert_document(work.id, source("doc-1", tmp_path / "项目.txt"))
        catalog.upsert_document(personal.id, source("doc-2", tmp_path / "日记.txt"))

        counts = {item.name: item.document_count for item in catalog.list_knowledge_bases()}
        assert counts == {"工作": 1, "个人": 1}

        catalog.delete_knowledge_base(work.id)

        remaining = catalog.list_knowledge_bases()
        assert [(item.name, item.document_count) for item in remaining] == [("个人", 1)]
        assert catalog.get_document("doc-2").knowledge_base_id == personal.id
        with pytest.raises(MkbError) as captured:
            catalog.get_document("doc-1")
        assert captured.value.code is ErrorCode.DOCUMENT_NOT_FOUND
    finally:
        database.close()


def test_rename_missing_knowledge_base_uses_stable_error(tmp_path: Path) -> None:
    catalog, database = open_catalog(tmp_path)
    try:
        with pytest.raises(MkbError) as captured:
            catalog.rename_knowledge_base("missing", "新名称")
        assert captured.value.code is ErrorCode.KNOWLEDGE_BASE_NOT_FOUND
    finally:
        database.close()
