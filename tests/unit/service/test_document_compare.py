"""多文档对比服务测试：四态判定/阈值/降级/编码回退/fixture 回归/历史落库。

核心断言之一是硬约束守卫：对比前后源文件逐字节不变（只读承诺）。
"""

import hashlib
from pathlib import Path

import pytest

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.document_compare import DocumentCompareService

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "compare"


@pytest.fixture
def service(tmp_path: Path) -> DocumentCompareService:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    return DocumentCompareService(database)


def _diff(left: list[str], right: list[str], **kwargs) -> tuple:
    return DocumentCompareService._diff_paragraphs(left, right, **kwargs)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def kinds(items) -> list[str]:
    return [item.kind for item in items]


# ------------------------------------------------------------------ 四态判定


def test_four_states_basic_classification() -> None:
    items = _diff(
        ["共享开头", "旧的一段结论", "将被删除的段落"],
        ["共享开头", "新的一段结论", "末尾新增的段落"],
    )
    by_kind = {item.kind: item for item in items}
    assert set(by_kind) == {"same", "modified", "removed", "added"}
    assert by_kind["same"].left_text == "共享开头"
    assert by_kind["modified"].left_text == "旧的一段结论"
    assert by_kind["modified"].right_text == "新的一段结论"
    assert by_kind["modified"].similarity >= 0.55
    assert by_kind["removed"].left_text == "将被删除的段落"
    assert by_kind["added"].right_text == "末尾新增的段落"


def test_identical_documents_are_all_same() -> None:
    paragraphs = ["第一条 内容一致。", "第二条 内容也一致。"]
    items = _diff(paragraphs, list(paragraphs))
    assert kinds(items) == ["same", "same"]
    assert [item.left_index for item in items] == [1, 2]
    assert [item.right_index for item in items] == [1, 2]


def test_autojunk_repeated_boilerplate_still_aligned() -> None:
    # autojunk=True 会把出现超过 1% 的高频段落当垃圾元素吞掉对齐机会，
    # 这里用 50 次重复条款验证 autojunk=False 后对齐不被破坏。
    boilerplate = ["本条款在任何情况下均适用。"] * 50
    items = _diff(
        [*boilerplate, "左侧独有的结论段落"],
        [*boilerplate, "右侧独有的结论段落"],
    )
    counts = {kind: kinds(items).count(kind) for kind in set(kinds(items))}
    assert counts == {"same": 50, "modified": 1}
    modified = next(item for item in items if item.kind == "modified")
    assert modified.left_text == "左侧独有的结论段落"
    assert modified.right_text == "右侧独有的结论段落"


def test_similarity_threshold_boundary_splits_pair() -> None:
    # 相似度 0.5（10 字符共享 5）低于阈值 → 拆成纯删除 + 纯新增。
    below = _diff(["abcdeXXXXX"], ["abcdeYYYYY"])
    assert sorted(kinds(below)) == ["added", "removed"]
    # 相似度 0.6 高于阈值 → 判修改。
    above = _diff(["abcdefXXXX"], ["abcdefYYYY"])
    assert kinds(above) == ["modified"]
    assert above[0].similarity == pytest.approx(0.6, abs=0.01)


def test_large_replace_block_falls_back_to_ordered_pairing() -> None:
    # >200 段的极端 replace 块：不跑 O(n²) 评分，按阅读顺序就近配对。
    left = [f"甲{i:03d}乙丙丁" for i in range(250)]
    right = [f"子{i:03d}丑寅卯" for i in range(250)]
    items = _diff(left, right)
    # 相似度 6/14≈0.43 低于阈值：每对拆成一条删除 + 一条新增。
    counts = {kind: kinds(items).count(kind) for kind in set(kinds(items))}
    assert counts == {"removed": 250, "added": 250}


def test_reading_order_is_monotonic_on_both_sides() -> None:
    left = ["共享一", "改前甲", "删一", "删二", "共享二", "改前乙"]
    right = ["共享一", "改后甲", "增一", "共享二", "改后乙", "增二", "增三"]
    items = _diff(left, right)
    left_indices = [item.left_index for item in items if item.left_index is not None]
    right_indices = [item.right_index for item in items if item.right_index is not None]
    assert left_indices == sorted(left_indices)
    assert right_indices == sorted(right_indices)
    # 输出顺序与阅读顺序一致（无相等段落时两段之间是同一个大 replace 块，
    # 修改对最先出现，删除按左序，新增锚定在右侧相邻位置）。
    assert [
        (item.kind, item.left_text, item.right_text)
        for item in items
        if item.kind != "same"
    ] == [
        ("modified", "改前甲", "改后甲"),
        ("removed", "删一", None),
        ("removed", "删二", None),
        ("added", None, "增一"),
        ("modified", "改前乙", "改后乙"),
        ("added", None, "增二"),
        ("added", None, "增三"),
    ]


# ------------------------------------------------------------------ 提取与编码


def test_gbk_encoded_txt_falls_back_and_compares(
    service: DocumentCompareService, tmp_path: Path
) -> None:
    gbk_path = tmp_path / "gbk旧稿.txt"
    gbk_path.write_bytes("第一段 中文旧稿。\n\n第二段 保持不变。".encode("gbk"))
    utf8_path = tmp_path / "utf8新稿.txt"
    utf8_path.write_text("第一段 中文新稿。\n\n第二段 保持不变。", encoding="utf-8")

    result = service.compare_paths(gbk_path, utf8_path)

    assert result.left_paragraphs == 2
    assert result.right_paragraphs == 2
    assert result.modified_count == 1
    modified = next(item for item in result.items if item.kind == "modified")
    assert modified.left_text == "第一段 中文旧稿。"


def test_undecodable_txt_raises_source_unreadable(
    service: DocumentCompareService, tmp_path: Path
) -> None:
    broken = tmp_path / "broken.txt"
    broken.write_bytes(b"\xff\xff\xff\xff\xff")
    other = tmp_path / "other.txt"
    other.write_text("正常内容", encoding="utf-8")
    with pytest.raises(MkbError) as details:
        service.compare_paths(broken, other)
    assert details.value.code is ErrorCode.SOURCE_UNREADABLE


def test_dangling_gbk_lead_byte_raises_source_unreadable(
    service: DocumentCompareService, tmp_path: Path
) -> None:
    # “你好中文” 的 GBK 字节 + 末尾悬空前导字节：utf-8 与 gbk 都解不了。
    weird = tmp_path / "weird.txt"
    weird.write_bytes("你好中文".encode("gbk") + b"\x81")
    good = tmp_path / "good.txt"
    good.write_text("你好中文", encoding="utf-8")
    with pytest.raises(MkbError) as details:
        service.compare_paths(weird, good)
    assert details.value.code is ErrorCode.SOURCE_UNREADABLE


def test_scanned_pdf_reports_friendly_error(
    service: DocumentCompareService, tmp_path: Path
) -> None:
    from pypdf import PdfWriter

    empty_pdf = tmp_path / "scanned.pdf"
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    with empty_pdf.open("wb") as handle:
        writer.write(handle)
    text_pdf = tmp_path / "text.pdf"
    text_pdf.write_bytes(b"%PDF-1.4 broken-for-test")

    with pytest.raises(MkbError) as details:
        service.compare_paths(empty_pdf, text_pdf)
    assert details.value.code is ErrorCode.SOURCE_UNREADABLE
    assert "扫描件" in str(details.value)


def test_extract_pdf_merges_wrapped_short_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakePage:
        def __init__(self, text: str) -> None:
            self._text = text

        def extract_text(self) -> str:
            return self._text

    class _FakeReader:
        def __init__(self, _path: object) -> None:
            self.pages = [
                _FakePage("甲方应在合同签订后十个\n工作日内支付首期款项，\n余款在验收合格后一次性付清。"),
                _FakePage(""),  # 扫描页/空页不产生段落
            ]

    monkeypatch.setattr("pypdf.PdfReader", _FakeReader)
    paragraphs = DocumentCompareService._extract_pdf(Path("dummy.pdf"), "dummy.pdf")
    # 页内按换行切分 + 短行合并：三个物理行归并为一个完整句子段落。
    assert paragraphs == [
        "甲方应在合同签订后十个工作日内支付首期款项，余款在验收合格后一次性付清。"
    ]


def test_extract_txt_merges_paragraphs_by_blank_lines(
    service: DocumentCompareService, tmp_path: Path
) -> None:
    document = tmp_path / "doc.txt"
    document.write_text(
        "# 标题行\n\n第一段被硬换行拆成两半，\n拼回同一段落。\n\n另一段。",
        encoding="utf-8",
    )
    paragraphs = service._load_paragraphs(document)
    assert paragraphs == [
        "# 标题行",
        "第一段被硬换行拆成两半，拼回同一段落。",
        "另一段。",
    ]


# ------------------------------------------------------------------ fixture 回归 + 只读守卫


def test_docx_fixture_pair_full_pipeline(service: DocumentCompareService) -> None:
    left = FIXTURES / "contract_v1.docx"
    right = FIXTURES / "contract_v2.docx"
    digests = (_digest(left), _digest(right))
    stats_before = (left.stat().st_mtime_ns, right.stat().st_mtime_ns)

    result = service.compare_paths(left, right)

    assert (
        result.modified_count, result.added_count, result.removed_count, result.same_count
    ) == (3, 1, 0, 3)
    modified = [item for item in result.items if item.kind == "modified"]
    assert modified[0].left_text == "第一条 合同金额为人民币伍拾万元整。"
    assert modified[0].right_text == "第一条 合同金额为人民币陆拾万元整。"
    added = [item for item in result.items if item.kind == "added"]
    assert added[0].right_text == "第四条 本合同一式两份，双方各执一份。"
    assert added[0].left_index is None
    # 硬约束守卫：源文件逐字节不变、时间戳未动。
    assert (_digest(left), _digest(right)) == digests
    assert (left.stat().st_mtime_ns, right.stat().st_mtime_ns) == stats_before


def test_md_fixture_pair_full_pipeline(service: DocumentCompareService) -> None:
    result = service.compare_paths(FIXTURES / "clause_v1.md", FIXTURES / "clause_v2.md")

    assert (
        result.modified_count, result.added_count, result.removed_count, result.same_count
    ) == (2, 1, 0, 3)
    modified = [item for item in result.items if item.kind == "modified"]
    assert modified[0].left_text == "第二条 服务期限为十二个月。"
    assert modified[0].right_text == "第二条 服务期限为二十四个月。"
    assert modified[1].similarity >= 0.55


def test_compare_uploads_matches_path_pipeline(service: DocumentCompareService) -> None:
    left = (FIXTURES / "clause_v1.md").read_bytes()
    right = (FIXTURES / "clause_v2.md").read_bytes()
    result = service.compare_uploads([("clause_v1.md", left), ("clause_v2.md", right)])
    assert (result.modified_count, result.added_count, result.same_count) == (2, 1, 3)
    assert result.left_name == "clause_v1.md"


# ------------------------------------------------------------------ 输入校验


def test_unsupported_extension_rejected(service: DocumentCompareService, tmp_path: Path) -> None:
    doc = tmp_path / "a.doc"
    doc.write_bytes(b"legacy")
    other = tmp_path / "b.docx"
    other.write_bytes(b"whatever")
    with pytest.raises(MkbError) as details:
        service.compare_paths(doc, other)
    assert details.value.code is ErrorCode.UNSUPPORTED_FORMAT


def test_missing_file_raises_file_not_found(
    service: DocumentCompareService, tmp_path: Path
) -> None:
    existing = tmp_path / "existing.txt"
    existing.write_text("内容", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        service.compare_paths(tmp_path / "missing.txt", existing)


def test_same_path_rejected(service: DocumentCompareService, tmp_path: Path) -> None:
    same = tmp_path / "same.txt"
    same.write_text("内容", encoding="utf-8")
    with pytest.raises(MkbError) as details:
        service.compare_paths(same, same)
    assert details.value.code is ErrorCode.COMPARE_INVALID_INPUT


def test_oversized_file_rejected(
    service: DocumentCompareService, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import mkb_core.service.document_compare as module

    monkeypatch.setattr(module, "_MAX_FILE_BYTES", 8)
    big = tmp_path / "big.txt"
    big.write_text("超出上限的内容", encoding="utf-8")
    small = tmp_path / "small.txt"
    small.write_text("短内容", encoding="utf-8")
    with pytest.raises(MkbError) as details:
        service.compare_paths(big, small)
    assert details.value.code is ErrorCode.COMPARE_INVALID_INPUT
    assert "上限" in str(details.value)


def test_uploads_must_be_exactly_two(service: DocumentCompareService) -> None:
    payload = [("a.txt", b"one"), ("b.txt", b"two"), ("c.txt", b"three")]
    for files in ([("a.txt", b"only")], payload):
        with pytest.raises(MkbError) as details:
            service.compare_uploads(files)
        assert details.value.code is ErrorCode.COMPARE_INVALID_INPUT


def test_identical_uploads_rejected(service: DocumentCompareService) -> None:
    with pytest.raises(MkbError) as details:
        service.compare_uploads([("a.txt", b"same-bytes"), ("b.txt", b"same-bytes")])
    assert details.value.code is ErrorCode.COMPARE_INVALID_INPUT


# ------------------------------------------------------------------ 历史


def test_history_persisted_listed_and_retrievable(
    service: DocumentCompareService, tmp_path: Path
) -> None:
    left = tmp_path / "v1.txt"
    right = tmp_path / "v2.txt"
    left.write_text("第一段 旧结论。\n\n第二段 不变。", encoding="utf-8")
    right.write_text("第一段 新结论。\n\n第二段 不变。", encoding="utf-8")

    first = service.compare_paths(left, right)
    second = service.compare_uploads(
        [("u1.txt", left.read_bytes()), ("u2.txt", right.read_bytes())]
    )

    page = service.list_history(page=1, page_size=10)
    assert page["total"] == 2
    ids = [item["id"] for item in page["items"]]
    assert set(ids) == {first.id, second.id}  # created_at 同秒内顺序可能并列
    assert "items" not in page["items"][0]  # 列表不携带大结果

    payload = service.get(first.id)
    assert payload is not None
    assert payload["modified_count"] == first.modified_count
    assert len(payload["items"]) == len(first.items)
    assert payload["items"][0]["kind"] in {"same", "modified"}

    assert service.get("missing-id") is None


def test_history_pagination(service: DocumentCompareService, tmp_path: Path) -> None:
    base = tmp_path / "base.txt"
    base.write_text("段落甲。", encoding="utf-8")
    for index in range(3):
        other = tmp_path / f"v{index}.txt"
        other.write_text(f"段落乙{index}。", encoding="utf-8")
        service.compare_paths(base, other)

    first_page = service.list_history(page=1, page_size=2)
    second_page = service.list_history(page=2, page_size=2)
    assert (first_page["total"], len(first_page["items"])) == (3, 2)
    assert len(second_page["items"]) == 1
    assert {item["id"] for item in first_page["items"]} & {
        item["id"] for item in second_page["items"]
    } == set()
