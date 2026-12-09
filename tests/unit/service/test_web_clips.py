"""WebClipsService：判重、正文写入、自动建库、删除全链路守卫。"""

from pathlib import Path

import httpx
import pytest

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.domain.search import SearchFilters
from mkb_core.embedding.hash import HashEmbeddingProvider
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.importer import ImportWorker
from mkb_core.service.jobs import JobService
from mkb_core.service.search import SearchService
from mkb_core.service.sources import SourceService
from mkb_core.service.web_clips import WebClipsService, normalize_url_key
from mkb_core.storage.sqlite_store import SqliteStore

_ARTICLE_HTML = """
<html><head><title>站点标题</title></head><body>
<nav><a href="/">首页</a></nav>
<article><h1>季度经营复盘</h1>
<p>本季度营收增长来自订阅续费与新客首单的双轮驱动，渠道费用率保持稳定。</p>
<p>下季度重点是把客户成功团队的响应时限从 48 小时压缩到 8 小时。</p>
</article></body></html>
"""

_EMPTY_HTML = "<html><head><title>空</title></head><body><div id='app'></div></body></html>"


class _Context:
    """一个测试一套装配：database/catalog/jobs/sources/uploads_root 同根。"""

    def __init__(self, tmp_path: Path, fetch_html=None) -> None:
        self.tmp_path = tmp_path
        self.database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
        self.catalog = Catalog(self.database)
        self.jobs = JobService(self.database)
        self.uploads_root = tmp_path / "uploads"
        self.sources = SourceService(self.catalog, tmp_path / "indexes", self.uploads_root)
        self.service = WebClipsService(
            self.database,
            self.catalog,
            self.sources,
            self.jobs,
            self.uploads_root,
            fetch_html=fetch_html,
        )

    def run_imports(self) -> None:
        worker = ImportWorker(
            self.jobs,
            self.catalog,
            self.tmp_path / "indexes",
            HashEmbeddingProvider(),
            self.uploads_root,
        )
        while worker.run_next() is not None:
            pass

    def search(self, query: str, knowledge_base_id: str):
        service = SearchService(self.tmp_path / "indexes", HashEmbeddingProvider())
        return service.search(
            query,
            (knowledge_base_id,),
            SearchFilters(knowledge_base_ids=(knowledge_base_id,)),
        )

    def fts_hits(self, knowledge_base_id: str, query: str) -> list:
        store = SqliteStore.open(self.tmp_path / "indexes" / knowledge_base_id / "knowledge.db")
        try:
            return store.keyword_search(
                query, limit=50, filters=SearchFilters(knowledge_base_ids=(knowledge_base_id,))
            )
        finally:
            store.close()

    def close(self) -> None:
        self.database.close()


@pytest.fixture()
def context(tmp_path: Path):
    harness = _Context(tmp_path)
    yield harness
    harness.close()


def test_create_writes_markdown_with_title_and_source_and_enqueues_import(
    context: _Context,
) -> None:
    result = context.service.create(url="https://example.com/post/1", html=_ARTICLE_HTML)

    assert result.duplicate is False
    clip = result.clip
    md = Path(clip.file_path)
    assert md.is_file()
    assert md.parent.name == "web-clips"
    text = md.read_text(encoding="utf-8")
    lines = text.splitlines()
    # 首行标题、次行来源 URL（中间空行是 markdown 段落规范）
    assert lines[0] == "# 季度经营复盘"
    assert lines[2].startswith("> 来源：https://example.com/post/1 · 收藏于 ")
    assert "订阅续费与新客首单" in text
    # 标题已单独成首行，不再重复出现在正文段落里
    assert all(paragraph != "季度经营复盘" for paragraph in text.splitlines()[2:])

    # 自动建"网页收藏"库并 enqueue 导入任务
    libraries = {base.name: base for base in context.catalog.list_knowledge_bases()}
    assert "网页收藏" in libraries
    page = context.jobs.list_jobs()
    assert page.total == 1
    assert page.items[0].knowledge_base_id == libraries["网页收藏"].id


def test_duplicate_url_with_tracking_params_does_not_rewrite_or_reenqueue(
    context: _Context,
) -> None:
    first = context.service.create(url="https://example.com/post/1", html=_ARTICLE_HTML)
    second = context.service.create(
        url="https://EXAMPLE.com/post/1?utm_source=wechat&fbclid=x", html=_ARTICLE_HTML
    )
    assert second.duplicate is True
    assert second.clip.id == first.clip.id
    # 不重复写文件、不重复 enqueue（仍只有 1 个 job、1 个 md 文件）
    clips_dir = Path(first.clip.file_path).parent
    assert len(list(clips_dir.glob("*.md"))) == 1
    assert context.jobs.list_jobs().total == 1


def test_same_title_different_urls_do_not_overwrite_each_other(context: _Context) -> None:
    """回归守卫：导入管线同名不同内容即覆盖，文件名必须带唯一短 id。"""
    first = context.service.create(url="https://a.com/post", title="季度报告", html=_ARTICLE_HTML)
    second = context.service.create(url="https://b.com/post", title="季度报告", html=_ARTICLE_HTML)
    assert first.clip.file_path != second.clip.file_path
    assert Path(first.clip.file_path).is_file()
    assert Path(second.clip.file_path).is_file()
    assert context.jobs.list_jobs().total == 2


def test_pasted_url_without_html_is_fetched_server_side(tmp_path: Path) -> None:
    harness = _Context(tmp_path, fetch_html=lambda url: _ARTICLE_HTML)
    try:
        result = harness.service.create(url="https://example.com/remote")
        assert "双轮驱动" in Path(result.clip.file_path).read_text(encoding="utf-8")
    finally:
        harness.close()


def test_fetch_failure_maps_to_web_clip_fetch_failed(tmp_path: Path) -> None:
    def failing_fetch(url: str) -> str:
        raise httpx.ConnectTimeout("timeout", request=httpx.Request("GET", url))

    harness = _Context(tmp_path, fetch_html=failing_fetch)
    try:
        with pytest.raises(MkbError) as excinfo:
            harness.service.create(url="https://example.com/paywalled")
        assert excinfo.value.code is ErrorCode.WEB_CLIP_FETCH_FAILED
    finally:
        harness.close()


def test_no_extractable_content_maps_to_web_clip_no_content(context: _Context) -> None:
    with pytest.raises(MkbError) as excinfo:
        context.service.create(url="https://example.com/empty", html=_EMPTY_HTML)
    assert excinfo.value.code is ErrorCode.WEB_CLIP_NO_CONTENT


def test_non_http_scheme_maps_to_web_clip_invalid_url(context: _Context) -> None:
    """API 请求模型会先拦一道；这里是服务层自身的二次防御。"""
    with pytest.raises(MkbError) as excinfo:
        context.service.create(url="ftp://example.com/file", html=_ARTICLE_HTML)
    assert excinfo.value.code is ErrorCode.WEB_CLIP_INVALID_URL


def test_selection_takes_priority_over_full_page_html(context: _Context) -> None:
    result = context.service.create(
        url="https://example.com/post/1",
        html=_ARTICLE_HTML,
        selected_text="只收藏这一句。\n第二行选区。",
    )
    text = Path(result.clip.file_path).read_text(encoding="utf-8")
    assert "只收藏这一句。" in text
    assert "第二行选区。" in text
    assert "订阅续费" not in text  # 全页正文没有进来


def test_remove_runs_full_delete_chain_and_search_no_longer_hits(
    context: _Context,
) -> None:
    """硬约束守卫：删除走 SourceService.delete_document 完整链路，
    chunks_fts 无残留行，关键词搜索立即不再命中，托管 md 消失。"""
    created = context.service.create(url="https://example.com/quarterly", html=_ARTICLE_HTML)
    library_id = created.clip.knowledge_base_id
    context.run_imports()

    # 导入完成后：关键词搜索命中，snippet 中能看到来源 URL
    before = context.search("双轮驱动", library_id)
    assert before.total == 1
    hit = before.items[0]
    assert hit.filename == Path(created.clip.file_path).name
    assert "https://example.com/quarterly" in hit.highlighted_snippet

    context.service.remove(created.clip.id)

    # chunks 与 chunks_fts 均无残留（守卫：不是只删 library_documents 行）
    assert context.fts_hits(library_id, "双轮驱动") == []
    after = context.search("双轮驱动", library_id)
    assert after.total == 0
    # 托管 md 已删除；web_clips 行已删；重复删除明确报 NOT_FOUND
    assert not Path(created.clip.file_path).exists()
    assert context.service.list().total == 0
    with pytest.raises(MkbError) as excinfo:
        context.service.remove(created.clip.id)
    assert excinfo.value.code is ErrorCode.WEB_CLIP_NOT_FOUND


def test_remove_before_import_finished_cleans_orphan_file(context: _Context) -> None:
    """收藏后导入任务尚未完成就删除：孤儿托管文件被直接清理，不阻塞。"""
    created = context.service.create(url="https://example.com/pending", html=_ARTICLE_HTML)
    assert Path(created.clip.file_path).is_file()
    context.service.remove(created.clip.id)
    assert not Path(created.clip.file_path).exists()
    assert context.service.list().total == 0


def test_lookup_by_document_path_returns_clip(context: _Context) -> None:
    created = context.service.create(url="https://example.com/lookup", html=_ARTICLE_HTML)
    found = context.service.lookup_by_document_path(created.clip.file_path)
    assert found is not None and found.id == created.clip.id
    assert context.service.lookup_by_document_path(
        context.tmp_path / "not-a-clip.md"
    ) is None


def test_existing_library_with_same_name_is_reused(context: _Context) -> None:
    user_library = context.catalog.create_knowledge_base("网页收藏", "lavender")
    created = context.service.create(
        url="https://example.com/into-user-library", html=_ARTICLE_HTML
    )
    assert created.clip.knowledge_base_id == user_library.id
    assert len(context.catalog.list_knowledge_bases()) == 1


def test_normalize_url_key_strips_tracking_and_default_ports() -> None:
    assert (
        normalize_url_key("HTTPS://News.Example.com:443/a/1?utm_source=rss&id=7#top")
        == "https://news.example.com/a/1?id=7"
    )
    assert normalize_url_key("http://example.com:80") == "http://example.com/"
    assert (
        normalize_url_key("https://example.com/x?fbclid=abc&keep=1")
        == "https://example.com/x?keep=1"
    )
    with pytest.raises(ValueError):
        normalize_url_key("not-a-url")
