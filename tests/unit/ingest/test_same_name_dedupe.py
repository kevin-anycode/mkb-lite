import json
from pathlib import Path

import pytest

from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.ingest.pipeline import IngestPipeline
from mkb_core.parsing.registry import ParserRegistry
from mkb_core.storage.sqlite_store import SqliteStore


@pytest.fixture
def pipeline(tmp_path: Path) -> IngestPipeline:
    store = SqliteStore.open(tmp_path / "index" / "knowledge.db")
    return IngestPipeline(store, HashEmbeddingProvider(), tmp_path / "index" / "vectors")


def write_pdf_like(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_same_name_same_content_from_different_path_is_skipped(
    tmp_path: Path, pipeline: IngestPipeline
) -> None:
    first = write_pdf_like(tmp_path / "a" / "手册.txt", "合同编号 HT-2026-099，交付日期 2026-11-15。")
    second = write_pdf_like(tmp_path / "b" / "手册.txt", "合同编号 HT-2026-099，交付日期 2026-11-15。")

    first_result = pipeline.ingest(first, "kb-1", rebuild_index=False)
    second_result = pipeline.ingest(second, "kb-1", rebuild_index=False)

    assert first_result.status == "INGESTED"
    assert second_result.status == "UNCHANGED"
    # 库里仍然只有一份文档
    assert pipeline._store.document_by_name("手册.txt") is not None
    all_docs = pipeline._store._connection.execute("SELECT id, path FROM documents").fetchall()
    assert len(all_docs) == 1


def test_same_name_different_content_overwrites_old_version(
    tmp_path: Path, pipeline: IngestPipeline
) -> None:
    old_file = write_pdf_like(tmp_path / "v1" / "手册.txt", "旧版本内容：违约金为 5%。")
    new_file = write_pdf_like(tmp_path / "v2" / "手册.txt", "新版本内容：违约金为 8%。")

    pipeline.ingest(old_file, "kb-1", rebuild_index=False)
    result = pipeline.ingest(new_file, "kb-1", rebuild_index=False)

    assert result.status == "INGESTED"
    assert result.replaced_path == old_file
    # 旧文档被替换：库里只有新内容的文档
    docs = pipeline._store._connection.execute("SELECT id, path, content_hash FROM documents").fetchall()
    assert len(docs) == 1
    assert Path(docs[0]["path"]) == new_file.resolve()
    chunks = pipeline._store.all_chunks()
    assert any("违约金为 8%" in chunk.text for chunk in chunks)
    assert not any("违约金为 5%" in chunk.text for chunk in chunks)


def test_different_names_are_kept_separately(tmp_path: Path, pipeline: IngestPipeline) -> None:
    one = write_pdf_like(tmp_path / "a" / "手册.txt", "内容一")
    two = write_pdf_like(tmp_path / "b" / "指南.txt", "内容二")

    pipeline.ingest(one, "kb-1", rebuild_index=False)
    pipeline.ingest(two, "kb-1", rebuild_index=False)

    docs = pipeline._store._connection.execute("SELECT id FROM documents").fetchall()
    assert len(docs) == 2


def test_same_path_content_change_still_updates(tmp_path: Path, pipeline: IngestPipeline) -> None:
    same_path = write_pdf_like(tmp_path / "a" / "手册.txt", "第一版")
    pipeline.ingest(same_path, "kb-1", rebuild_index=False)
    same_path.write_text("第二版", encoding="utf-8")

    result = pipeline.ingest(same_path, "kb-1", rebuild_index=False)

    assert result.status == "INGESTED"
    assert result.replaced_path is None  # 同路径更新不算“覆盖别的文件”
    docs = pipeline._store._connection.execute("SELECT id FROM documents").fetchall()
    assert len(docs) == 1
