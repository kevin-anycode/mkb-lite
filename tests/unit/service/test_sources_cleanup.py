from pathlib import Path

from mkb_core.domain.models import SourceDocument
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.sources import SourceService


def register_document(database: ApplicationDatabase, catalog: Catalog, doc_id: str, path: Path) -> None:
    database.execute(
        """
        INSERT INTO knowledge_bases(id, name, normalized_name, color, created_at, updated_at)
        VALUES ('kb-1', '测试库', '测试库', 'blue', '2026-09-29T00:00:00Z', '2026-09-29T00:00:00Z')
        ON CONFLICT(id) DO NOTHING
        """
    )
    catalog.upsert_document(
        "kb-1",
        SourceDocument(
            id=doc_id,
            path=path,
            content_hash=f"hash-{doc_id}",
            size_bytes=path.stat().st_size,
            modified_ns=0,
            media_type="application/pdf",
        ),
    )


def test_delete_document_removes_managed_copy_but_keeps_original(tmp_path: Path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    catalog = Catalog(database)
    uploads_root = tmp_path / "uploads"
    managed = uploads_root / "abc123" / "托管副本.pdf"
    managed.parent.mkdir(parents=True)
    managed.write_bytes(b"managed")
    original = tmp_path / "originals" / "用户的原文件.pdf"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"original")

    register_document(database, catalog, "doc-managed", managed)
    register_document(database, catalog, "doc-original", original)

    service = SourceService(catalog, tmp_path / "indexes", uploads_root)
    service.delete_document("doc-managed")
    service.delete_document("doc-original")

    # 托管副本连同其 UUID 目录一起清理；用户原文件原封不动
    assert not managed.exists()
    assert not (uploads_root / "abc123").exists()
    assert original.exists() and original.read_bytes() == b"original"
    database.close()
