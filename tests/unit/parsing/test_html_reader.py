"""html_reader 提取器：以 tests/fixtures/webclips 的五个 HTML fixture 锁行为。"""

from pathlib import Path

from mkb_core.parsing.html_reader import extract_article

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "webclips"


def _load(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _paragraph_index(paragraphs: tuple[str, ...], needle: str) -> int:
    for index, paragraph in enumerate(paragraphs):
        if needle in paragraph:
            return index
    raise AssertionError(f"paragraph not found: {needle}")


def test_article_fixture_keeps_body_and_drops_chrome() -> None:
    article = extract_article(_load("article.html"))
    assert article.title == "本地知识库选型指南"
    joined = "\n".join(article.paragraphs)
    # 正文三段全部保留，且保持文档顺序
    assert "数据是否留在本机" in joined
    assert "双通道并行" in joined
    assert "开箱即用形态最省心" in joined
    assert _paragraph_index(article.paragraphs, "数据是否留在本机") < _paragraph_index(
        article.paragraphs, "双通道并行"
    )
    # 导航/页眉/页脚/广告文案绝不出现
    for noise in ("首页", "产品", "关于我们", "广告位招租", "版权所有", "示例科技"):
        assert noise not in joined


def test_wechat_fixture_prefers_h1_and_splits_br_lines() -> None:
    article = extract_article(_load("wechat.html"))
    assert article.title == "复盘：一次跨时区协作翻车之后"
    joined = "\n".join(article.paragraphs)
    assert "慕尼黑的同事把配置推错了环境" in joined
    assert "改进措施很朴素" in joined
    # 标题不再重复出现在正文段落里
    assert all(paragraph != article.title for paragraph in article.paragraphs)
    # <br> 切开的硬换行各自成段，段落顺序保持
    first = _paragraph_index(article.paragraphs, "上周三凌晨两点")
    assert "复盘会上没有人互相指责" in article.paragraphs[first + 1]
    # 工具栏按钮文案（javascript: 链接）不属于正文
    assert "点赞" not in joined
    assert "在看" not in joined


def test_noisy_fixture_script_style_and_link_farms_never_leak() -> None:
    article = extract_article(_load("noisy.html"))
    joined = "\n".join(article.paragraphs)
    # script/style 内的混淆文本绝不出现
    assert "混淆脚本内容绝不上正文" not in joined
    assert "混淆文本绝不上正文" not in joined
    # 正文两段保留
    assert "历史命令一秒回溯" in joined
    assert "省掉一半 cd" in joined
    # 纯链接区块（related-posts/ad-banner）与页脚被链接占比惩罚/噪音规则拦下
    assert "终端美化指南" not in joined
    assert "限时优惠" not in joined
    assert "每周五更新" not in joined


def test_empty_fixture_yields_no_paragraphs() -> None:
    article = extract_article(_load("empty.html"))
    assert article.paragraphs == ()
    assert article.title == "空白页面"  # 标题仍可回退到 <title>


def test_minimal_fixture_has_no_container_but_still_extracts() -> None:
    article = extract_article(_load("minimal.html"))
    assert article.paragraphs == ("只有一段话的极简页面。",)


def test_title_priority_is_h1_then_og_title_then_title_tag() -> None:
    # 无 h1 时回退 og:title
    og_only = """
    <html><head><title>站点名</title>
    <meta property="og:title" content="OG 标题优先于站点名"></head>
    <body><main><p>这一段足够长，长到超过候选容器的最小文本门槛，让正文容器被选中。</p></main></body></html>
    """
    assert extract_article(og_only).title == "OG 标题优先于站点名"

    # 连 og:title 都没有时回退 <title>
    bare = """
    <html><head><title>最后的标题</title></head>
    <body><p>这一段也足够长，用来触发正文容器的最小文本门槛判定逻辑。</p></body></html>
    """
    assert extract_article(bare).title == "最后的标题"
