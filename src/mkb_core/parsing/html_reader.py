"""网页正文提取：标准库 html.parser 上的简化版 readability（零第三方依赖）。

- 输入是浏览器已渲染的 DOM HTML（bookmarklet 通道）或服务端抓到的静态 HTML，
  输出标题与正文段落，供网页收藏以 .md 入库；
- 候选容器打分：article/main/[role=main]/内容型 class·id 加权，叠加子树
  文本量与块级段落数，链接文本占比过高的容器（导航/列表页）降权；
- script/style/nav 等噪音子树整棵跳过，绝不进入输出；
- 标题优先级：h1 > og:title > <title>。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

from pydantic import BaseModel, ConfigDict

# 块级元素：段落切分边界；叶子块（自身无块级子节点）成段。
_BLOCK_TAGS = frozenset(
    {
        "address", "article", "aside", "blockquote", "dd", "details", "div", "dl", "dt",
        "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4",
        "h5", "h6", "header", "hgroup", "hr", "li", "main", "nav", "ol", "p", "pre",
        "section", "summary", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "ul",
    }
)
# 噪音子树：整棵跳过，文本不参与打分也不进入输出。
_NOISE_TAGS = frozenset(
    {
        "aside", "audio", "button", "canvas", "dialog", "embed", "figure", "footer",
        "form", "header", "iframe", "label", "nav", "noscript", "object", "option",
        "picture", "script", "select", "style", "svg", "template", "video",
    }
)
_VOID_TAGS = frozenset(
    {
        "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
        "param", "source", "track", "wbr",
    }
)
# 行内元素：不作为段落边界，文本并入最近的块级祖先。
_INLINE_TAGS = frozenset(
    {
        "a", "abbr", "b", "bdi", "bdo", "big", "cite", "code", "data", "del", "dfn",
        "em", "i", "ins", "kbd", "mark", "q", "s", "samp", "small", "span", "strong",
        "sub", "sup", "time", "u", "var",
    }
)
_CONTAINER_WEIGHT_BY_TAG = {"article": 1.6, "main": 1.5, "section": 1.1}
_POSITIVE_HINT_RE = re.compile(
    r"(article|content|post|entry|story|main|body|text|rich|detail)", re.IGNORECASE
)
_NEGATIVE_HINT_RE = re.compile(
    r"(comment|sidebar|footer|header|nav|menu|widget|promo|share|social|related"
    r"|recommend|banner|breadcrumb|pagination|ad-|-ad|^ads?$|advert)",
    re.IGNORECASE,
)
_LIST_STRUCTURE_TAGS = frozenset({"ul", "ol", "table", "tbody", "thead", "tr", "dl", "select"})
_MIN_CONTAINER_CHARS = 120
_MAX_TITLE_CHARS = 500
# 段落里的硬换行（<br>）与空白归一化后按此切分。
_WHITESPACE_RE = re.compile(r"[ \t\r\f\v]+")


class ExtractedArticle(BaseModel):
    model_config = ConfigDict(frozen=True)

    title: str
    paragraphs: tuple[str, ...]


@dataclass
class _Node:
    tag: str
    attrs: dict[str, str]
    parent: _Node | None = None
    children: list[_Node] = field(default_factory=list)
    # 直接挂在节点上的文本（子节点文本分别在各自节点里）。
    own_text_parts: list[str] = field(default_factory=list)

    @property
    def own_text(self) -> str:
        return "".join(self.own_text_parts)

    def attr_value(self, *names: str) -> str:
        joined = " ".join(
            self.attrs.get(name, "") for name in names if self.attrs.get(name)
        )
        return joined


class _TreeBuilder(HTMLParser):
    """把 HTML 解析成轻量节点树；顺带捕获 <title> 与 og:title。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("#root", {})
        self._stack: list[_Node] = [self.root]
        self.title_tag_text = ""
        self.og_title = ""
        self._inside_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        normalized = (tag or "").lower()
        attr_map = {key.lower(): (value or "") for key, value in attrs}
        if normalized == "br":
            # <br> 等价于块内硬换行：给宿主文本埋一个换行标记。
            self._stack[-1].own_text_parts.append("\n")
            return
        if normalized == "meta":
            if attr_map.get("property", "").casefold() == "og:title" or attr_map.get(
                "name", ""
            ).casefold() in {"og:title", "weixin:title"}:
                candidate = attr_map.get("content", "").strip()
                if candidate and not self.og_title:
                    self.og_title = candidate
            return
        if normalized == "title":
            self._inside_title = True
            return
        node = _Node(normalized, attr_map, parent=self._stack[-1])
        self._stack[-1].children.append(node)
        if normalized not in _VOID_TAGS:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        normalized = (tag or "").lower()
        if normalized == "br":
            self._stack[-1].own_text_parts.append("\n")
            return
        if normalized not in _VOID_TAGS:
            return
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        normalized = (tag or "").lower()
        if normalized == "title":
            self._inside_title = False
            return
        if normalized in _VOID_TAGS:
            return
        # 容错弹栈：标签不配对（常见于真实网页）时忽略多余闭合，
        # 尽量弹到最近的同名祖先。
        for index in range(len(self._stack) - 1, 0, -1):
            if self._stack[index].tag == normalized:
                del self._stack[index:]
                return

    def handle_data(self, data: str) -> None:
        if self._inside_title:
            self.title_tag_text += data
            return
        if data:
            self._stack[-1].own_text_parts.append(data)


def _is_noise(node: _Node) -> bool:
    if node.tag in _NOISE_TAGS:
        return True
    # aria-hidden 装饰元素与输入辅助结构不参与正文。
    return node.attrs.get("aria-hidden", "").casefold() == "true"


def _hint_penalty(node: _Node) -> float:
    hints = node.attr_value("class", "id")
    if not hints:
        return 1.0
    if _NEGATIVE_HINT_RE.search(hints):
        return 0.55
    if _POSITIVE_HINT_RE.search(hints):
        return 1.25
    return 1.0


@dataclass
class _Subtree:
    text: str
    link_text: str
    blocks: int


def _collect_subtree(node: _Node) -> _Subtree:
    """后序统计：子树有效文本（噪音子树为 0）、链接文本量、块级叶子数。"""
    if _is_noise(node):
        return _Subtree(text="", link_text="", blocks=0)
    parts: list[str] = []
    link_parts: list[str] = []
    blocks = 0
    for child in node.children:
        subtree = _collect_subtree(child)
        parts.append(subtree.text)
        link_parts.append(subtree.link_text)
        blocks += subtree.blocks
    if node.tag == "a":
        link_parts.append(node.own_text)
    else:
        parts.append(node.own_text)
        if node.tag in _BLOCK_TAGS and not _has_block_descendant(node):
            blocks += 1
    return _Subtree(text="".join(parts), link_text="".join(link_parts), blocks=blocks)


def _has_block_descendant(node: _Node) -> bool:
    for child in node.children:
        if _is_noise(child):
            continue
        if child.tag in _BLOCK_TAGS or _has_block_descendant(child):
            return True
    return False


def _score_container(node: _Node, subtree: _Subtree, depth: int) -> float:
    link_ratio = (
        len(subtree.link_text) / len(subtree.text) if subtree.text else 0.0
    )
    score = len(subtree.text) + subtree.blocks * 40.0
    score *= _CONTAINER_WEIGHT_BY_TAG.get(node.tag, 1.0)
    if node.attrs.get("role", "").casefold() == "main":
        score *= 1.5
    score *= _hint_penalty(node)
    if node.tag in _LIST_STRUCTURE_TAGS:
        score *= 0.5
    if link_ratio > 0.5:
        score *= 0.35
    # 文本量相近时偏向更浅的容器（外层包裹层不抢正文容器的分）。
    score *= max(0.75, 1.0 - 0.01 * depth)
    return score


def _find_container(root: _Node) -> _Node:
    """整树打分，返回得分最高的候选容器；文本太少时退回根节点。"""
    best_node, best_score = root, 0.0
    stack: list[tuple[_Node, int]] = [(root, 0)]
    while stack:
        node, depth = stack.pop()
        subtree = _collect_subtree(node)
        if len(subtree.text) >= _MIN_CONTAINER_CHARS:
            score = _score_container(node, subtree, depth)
            if score > best_score:
                best_node, best_score = node, score
        for child in node.children:
            if not _is_noise(child):
                stack.append((child, depth + 1))
    return best_node


def _clean_text(value: str) -> str:
    return _WHITESPACE_RE.sub(" ", value)


def _paragraphs_under(node: _Node, *, collect: bool = False) -> list[str]:
    """先序收集 node 子树的段落；叶子块内部文本按 <br> 换行切分。"""
    if _is_noise(node):
        return []
    if collect and node.tag in _BLOCK_TAGS and not _has_block_descendant(node):
        paragraphs: list[str] = []
        for raw_line in node.own_text.split("\n"):
            cleaned = _clean_text(raw_line).strip()
            if cleaned:
                paragraphs.append(cleaned)
        return paragraphs
    paragraphs = []
    own_lines = [
        _clean_text(line).strip() for line in node.own_text.split("\n")
    ]
    for line in own_lines:
        if line:
            paragraphs.append(line)
    for child in node.children:
        paragraphs.extend(_paragraphs_under(child, collect=True))
    return paragraphs


def _extract_title(root: _Node, container: _Node, builder: _TreeBuilder) -> str:
    headings = _headings_under(container)
    if not headings:
        headings = _headings_under(root)
    if headings:
        return headings[0][:_MAX_TITLE_CHARS]
    if builder.og_title.strip():
        return builder.og_title.strip()[:_MAX_TITLE_CHARS]
    return builder.title_tag_text.strip()[:_MAX_TITLE_CHARS]


def _headings_under(node: _Node) -> list[str]:
    headings: list[str] = []
    if _is_noise(node):
        return headings
    if node.tag in {"h1", "h2"} and node.own_text.strip():
        headings.append(_clean_text(node.own_text).strip())
    for child in node.children:
        headings.extend(_headings_under(child))
    return headings


def _deduplicate(paragraphs: list[str]) -> tuple[str, ...]:
    """去掉相邻重复段落（模板元素常在不同容器层级重复出现）。"""
    unique: list[str] = []
    for paragraph in paragraphs:
        if not unique or unique[-1] != paragraph:
            unique.append(paragraph)
    return tuple(unique)


def extract_article(html: str) -> ExtractedArticle:
    """从 HTML 字符串提取标题与正文段落；无有效正文时返回空段落元组。"""
    builder = _TreeBuilder()
    try:
        builder.feed(html)
        builder.close()
    except Exception:  # 真实网页的坏 HTML 不能拖垮收藏流程
        return ExtractedArticle(title="", paragraphs=())
    container = _find_container(builder.root)
    title = _extract_title(builder.root, container, builder)
    paragraphs = _deduplicate(_paragraphs_under(container))
    # 标题已单独返回（md 首行 # 标题），正文里再出现同文本的标题段是冗余。
    if paragraphs and title and paragraphs[0] == title:
        paragraphs = paragraphs[1:]
    return ExtractedArticle(title=title, paragraphs=paragraphs)
