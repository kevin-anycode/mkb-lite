"""网页一键收藏：bookmarklet / 粘贴 URL 把网页正文存成 .md 并入检索管线。

- 唯一写入点是应用自生成的托管文件 ``uploads/web-clips/<slug>-<id8>.md``
  （首行 ``# 标题``，次行 ``> 来源：URL · 收藏于日期``），用户原始文件与原网页
  零接触；文件名带唯一短 id 后缀，避开导入管线"同名不同内容即覆盖"的路径；
- 判重键 url_key 归一化（scheme+host 小写、去默认端口、剥 utm_* 等追踪参数、
  去 fragment），表上 UNIQUE 兜底并发，服务内先查后插 + threading.Lock；
- 删除复用 :meth:`SourceService.delete_document` 的完整清理链路
  （chunks + chunks_fts + 向量索引 + library_documents 行 + 托管 md），
  先删 web_clips 行保证幂等；文档尚未导入完成时按孤儿文件直接清理。
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit, urlunsplit
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.domain.library import KnowledgeBase, LibraryDocument
from mkb_core.parsing.html_reader import extract_article
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.jobs import ImportRequest, JobService
from mkb_core.service.sources import SourceService

_LOGGER = logging.getLogger(__name__)

DEFAULT_LIBRARY_NAME = "网页收藏"
DEFAULT_LIBRARY_COLOR = "spruce"
_MAX_TITLE_CHARS = 200
_MAX_SLUG_CHARS = 60
# 追踪参数：判重时剥离，避免同一篇文章因 utm 来源不同被当成两个网页。
_TRACKING_PARAM_RE = re.compile(
    r"^(utm_[a-z_]+|fbclid|gclid|dclid|msclkid|mc_eid|igshid|ref_src|ref_url"
    r"|vd_source|spm)$",
    re.IGNORECASE,
)
_SLUG_UNSAFE_RE = re.compile(r"[^\w.\-\u4e00-\u9fff]+")
_DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36"
)
_FETCH_TIMEOUT_SECONDS = 15.0


def normalize_url_key(url: str) -> str:
    """归一化判重键：scheme+host 小写、去默认端口、剥追踪参数、去 fragment。"""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower() or "https"
    if scheme not in {"http", "https"}:
        raise ValueError("only http(s) urls can be clipped")
    hostname = (parts.hostname or "").lower()
    if not hostname:
        raise ValueError("url must include a host")
    try:
        port = parts.port
    except ValueError as error:
        raise ValueError("url port is invalid") from error
    netloc = hostname if port is None else f"{hostname}:{port}"
    if (scheme == "https" and port == 443) or (scheme == "http" and port == 80):
        netloc = hostname
    query = "&".join(
        f"{key}={value}"
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not _TRACKING_PARAM_RE.match(key)
    )
    return urlunsplit((scheme, netloc, parts.path or "/", query, ""))


def _default_fetch_html(url: str) -> str:
    """服务端抓取（应用内粘贴 URL 辅助入口）：httpx + 桌面 UA + 15s 超时。"""
    import httpx

    try:
        response = httpx.get(
            url,
            follow_redirects=True,
            timeout=_FETCH_TIMEOUT_SECONDS,
            headers={"User-Agent": _DESKTOP_UA, "Accept-Language": "zh-CN,zh;q=0.9"},
        )
        response.raise_for_status()
    except httpx.HTTPError as error:
        raise MkbError(
            ErrorCode.WEB_CLIP_FETCH_FAILED,
            "无法抓取该网页（可能需要登录或有反爬限制），请在页面里用收藏书签重试。",
        ) from error
    return response.text


class WebClip(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    url: str
    url_key: str
    title: str
    knowledge_base_id: str
    file_name: str
    file_path: str
    created_at: datetime


class WebClipPage(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: tuple[WebClip, ...]
    total: int
    page: int
    page_size: int


class WebClipMutationResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    clip: WebClip
    duplicate: bool


class WebClipsService:
    def __init__(
        self,
        database: ApplicationDatabase,
        catalog: Catalog,
        sources: SourceService,
        jobs: JobService,
        uploads_root: Path | Callable[[], Path],
        *,
        default_library_name: str = DEFAULT_LIBRARY_NAME,
        fetch_html: Callable[[str], str] | None = None,
    ) -> None:
        self._database = database
        self._catalog = catalog
        self._sources = sources
        self._jobs = jobs
        self._uploads_root = uploads_root
        self._default_library_name = default_library_name
        self._fetch_html = fetch_html or _default_fetch_html
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ 创建

    def create(
        self,
        *,
        url: str,
        title: str | None = None,
        html: str | None = None,
        selected_text: str | None = None,
    ) -> WebClipMutationResult:
        cleaned_url = url.strip()
        try:
            url_key = normalize_url_key(cleaned_url)
        except ValueError as error:
            raise MkbError(
                ErrorCode.WEB_CLIP_INVALID_URL, "网页地址无效，请检查后重试。"
            ) from error

        with self._lock:
            existing = self._find_by_url_key(url_key)
            if existing is not None:
                return WebClipMutationResult(clip=existing, duplicate=True)

            paragraphs, extracted_title = self._collect_content(
                cleaned_url, html=html, selected_text=selected_text
            )
            if not paragraphs:
                raise MkbError(
                    ErrorCode.WEB_CLIP_NO_CONTENT,
                    "没有从该网页提取到正文，请在页面里用收藏书签重试。",
                )
            clip_title = (title or "").strip() or extracted_title or urlsplit(
                cleaned_url
            ).netloc
            clip_title = clip_title[:_MAX_TITLE_CHARS]

            clip_id = str(uuid4())
            file_name = self._build_file_name(clip_title)
            destination = self._web_clips_directory() / file_name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(
                self._render_markdown(clip_title, cleaned_url, paragraphs),
                encoding="utf-8",
            )
            knowledge_base = self._ensure_default_library()
            try:
                self._database.execute(
                    """
                    INSERT INTO web_clips(
                        id, url, url_key, title, knowledge_base_id,
                        file_name, file_path, normalized_file_path, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        clip_id,
                        cleaned_url,
                        url_key,
                        clip_title,
                        knowledge_base.id,
                        file_name,
                        str(destination),
                        self._normalize_path(destination),
                        datetime.now(UTC).isoformat(),
                    ),
                )
            except sqlite3.IntegrityError:
                # 并发收藏同一 URL：以先落库者为准，清掉本地刚写的文件。
                destination.unlink(missing_ok=True)
                existing = self._find_by_url_key(url_key)
                if existing is None:
                    raise
                return WebClipMutationResult(clip=existing, duplicate=True)
            self._jobs.enqueue_import(
                ImportRequest(
                    knowledge_base_id=knowledge_base.id,
                    paths=(destination,),
                    recursive=False,
                    managed_copy=False,
                )
            )
            return WebClipMutationResult(clip=self.get(clip_id), duplicate=False)

    def _collect_content(
        self,
        url: str,
        *,
        html: str | None,
        selected_text: str | None,
    ) -> tuple[tuple[str, ...], str]:
        """bookmarklet 优先用选区，其次用送来的渲染 DOM，最后服务端抓取。"""
        selection = (selected_text or "").strip()
        if selection:
            paragraphs = tuple(
                line.strip() for line in selection.splitlines() if line.strip()
            )
            return paragraphs, ""
        source_html = html if html and html.strip() else self._fetch(url)
        article = extract_article(source_html)
        return article.paragraphs, article.title

    def _fetch(self, url: str) -> str:
        """服务端抓取入口：任何抓取通道异常统一翻译为 WEB_CLIP_FETCH_FAILED。"""
        try:
            return self._fetch_html(url)
        except MkbError:
            raise
        except Exception as error:  # 抓取失败必须语义化，不能 500
            raise MkbError(
                ErrorCode.WEB_CLIP_FETCH_FAILED,
                "无法抓取该网页（可能需要登录或有反爬限制），请在页面里用收藏书签重试。",
            ) from error

    def _build_file_name(self, title: str) -> str:
        slug = _SLUG_UNSAFE_RE.sub("-", title.strip()).strip("-._")[:_MAX_SLUG_CHARS]
        if not slug:
            slug = "web-clip"
        return f"{slug}-{uuid4().hex[:8]}.md"

    def _web_clips_directory(self) -> Path:
        root = self._uploads_root() if callable(self._uploads_root) else self._uploads_root
        return Path(root) / "web-clips"

    def _ensure_default_library(self) -> KnowledgeBase:
        """无库自动建"网页收藏"；已有同名库（含用户自建）直接复用。"""
        for knowledge_base in self._catalog.list_knowledge_bases():
            if knowledge_base.name.casefold() == self._default_library_name.casefold():
                return knowledge_base
        return self._catalog.create_knowledge_base(
            self._default_library_name, DEFAULT_LIBRARY_COLOR
        )

    # ------------------------------------------------------------------ 查询

    def get(self, clip_id: str) -> WebClip:
        row = self._database.execute(
            "SELECT * FROM web_clips WHERE id = ?", (clip_id,)
        ).fetchone()
        if row is None:
            raise MkbError(ErrorCode.WEB_CLIP_NOT_FOUND, "网页收藏不存在或已被删除。")
        return self._clip_from_row(row)

    def _find_by_url_key(self, url_key: str) -> WebClip | None:
        row = self._database.execute(
            "SELECT * FROM web_clips WHERE url_key = ?", (url_key,)
        ).fetchone()
        return None if row is None else self._clip_from_row(row)

    def lookup_by_document_path(self, document_path: str | Path) -> WebClip | None:
        """搜索结果回链：按文档托管路径找对应网页收藏记录。"""
        normalized = self._normalize_path(Path(document_path))
        row = self._database.execute(
            "SELECT * FROM web_clips WHERE normalized_file_path = ?", (normalized,)
        ).fetchone()
        return None if row is None else self._clip_from_row(row)

    def list(self, query: str = "", *, page: int = 1, page_size: int = 20) -> WebClipPage:
        if page < 1 or not 1 <= page_size <= 100:
            raise ValueError("invalid pagination")
        pattern = f"%{query.strip()}%"
        clause = "WHERE title LIKE ? OR url LIKE ?" if query.strip() else ""
        params: tuple[object, ...] = (pattern, pattern) if clause else ()
        total = self._database.execute(
            f"SELECT COUNT(*) AS count FROM web_clips {clause}", params
        ).fetchone()
        assert total is not None  # COUNT(*) 恒返回一行
        rows = self._database.execute(
            f"""
            SELECT * FROM web_clips {clause}
            ORDER BY created_at DESC, id DESC
            LIMIT ? OFFSET ?
            """,
            (*params, page_size, (page - 1) * page_size),
        )
        return WebClipPage(
            items=tuple(self._clip_from_row(row) for row in rows),
            total=int(total["count"]),
            page=page,
            page_size=page_size,
        )

    # ------------------------------------------------------------------ 删除

    def remove(self, clip_id: str) -> None:
        clip = self.get(clip_id)
        # 先删 web_clips 行：后续任何失败重试都不再重复触发文档删除（幂等）。
        self._database.execute("DELETE FROM web_clips WHERE id = ?", (clip_id,))
        document = self._find_document(clip)
        if document is not None:
            try:
                # 完整清理链路：chunks + chunks_fts + 向量索引 + library_documents
                # 行 + 托管 md；用户原网页（远端）自然不受影响。
                self._sources.delete_document(document.id)
                return
            except MkbError as error:
                if error.code is not ErrorCode.DOCUMENT_NOT_FOUND:
                    raise
                _LOGGER.info(
                    "Web clip %s document %s was already gone; treating as removed",
                    clip_id,
                    document.id,
                )
        # 文档尚未导入完成（或目录迁移后路径已变）时按孤儿托管文件清理。
        Path(clip.file_path).unlink(missing_ok=True)

    def _find_document(self, clip: WebClip) -> LibraryDocument | None:
        try:
            return self._catalog.find_document_by_path(
                clip.knowledge_base_id, Path(clip.file_path)
            )
        except MkbError as error:
            if error.code is not ErrorCode.DOCUMENT_NOT_FOUND:
                raise
        # 目录迁移后 catalog 里的 source_path 已变；按唯一文件名兜底反查。
        row = self._database.execute(
            "SELECT id FROM library_documents WHERE normalized_path LIKE ? LIMIT 1",
            (f"%{clip.file_name.casefold()}",),
        ).fetchone()
        if row is None:
            return None
        return self._catalog.get_document(str(row["id"]))

    # ------------------------------------------------------------------ 内部

    @staticmethod
    def _clip_from_row(row: sqlite3.Row) -> WebClip:
        return WebClip(
            id=str(row["id"]),
            url=str(row["url"]),
            url_key=str(row["url_key"]),
            title=str(row["title"]),
            knowledge_base_id=str(row["knowledge_base_id"]),
            file_name=str(row["file_name"]),
            file_path=str(row["file_path"]),
            created_at=datetime.fromisoformat(str(row["created_at"])),
        )

    @staticmethod
    def _normalize_path(path: Path) -> str:
        import unicodedata

        return unicodedata.normalize("NFKC", str(path.resolve())).casefold()

    @staticmethod
    def _render_markdown(title: str, url: str, paragraphs: tuple[str, ...]) -> str:
        collected = datetime.now(UTC).astimezone().strftime("%Y-%m-%d")
        body = "\n\n".join(paragraphs)
        return f"# {title}\n\n> 来源：{url} · 收藏于 {collected}\n\n{body}\n"
