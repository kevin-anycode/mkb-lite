"""重复文档扫描服务测试：纯函数内核/四类分组/暂停取消状态流/只读硬约束守卫。

硬约束守卫（设计 §2.3）：断言扫描前后 fixture 目录文件数量与逐文件 SHA-256
完全不变——扫描是只读发现，任何情况下不得删除/移动/改写用户文件。
"""

import hashlib
import time
from pathlib import Path

import pytest

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.duplicate_scan import (
    DuplicateScanService,
    ScanEntry,
    ScanFile,
    TextDocument,
    group_snapshots,
)

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "duplicates"


# ------------------------------------------------------------------ 工具


def _make_service(tmp_path: Path) -> tuple[DuplicateScanService, ApplicationDatabase]:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    return DuplicateScanService(database), database


def _add_index_root(database: ApplicationDatabase, root: Path) -> None:
    database.execute(
        """
        INSERT INTO file_index_roots(id, label, source_path, normalized_path, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        ("root-1", root.name, str(root), str(root).casefold(), "2026-10-09T00:00:00+00:00"),
    )


def _index_file(database: ApplicationDatabase, path: Path) -> None:
    stat = path.stat()
    database.execute(
        """
        INSERT OR REPLACE INTO file_index_files(
            normalized_path, source_path, name, name_lc, parent_path,
            extension, size_bytes, modified_ns, pinyin_full, pinyin_initials
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(path).casefold(),
            str(path),
            path.name,
            path.name.casefold(),
            str(path.parent),
            path.suffix.lower(),
            max(stat.st_size, 0),
            max(stat.st_mtime_ns, 0),
            "",
            "",
        ),
    )


def _index_ghost(database: ApplicationDatabase, path: Path) -> None:
    """插入一条磁盘上已不存在的索引行（模拟索引滞后），不需要 stat。"""
    database.execute(
        """
        INSERT OR REPLACE INTO file_index_files(
            normalized_path, source_path, name, name_lc, parent_path,
            extension, size_bytes, modified_ns, pinyin_full, pinyin_initials
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(path).casefold(),
            str(path),
            path.name,
            path.name.casefold(),
            str(path.parent),
            path.suffix.lower(),
            123,
            1,
            "",
            "",
        ),
    )


def _index_tree(database: ApplicationDatabase, root: Path) -> int:
    count = 0
    for path in sorted(root.rglob("*")):
        if path.is_file():
            _index_file(database, path)
            count += 1
    return count


def _tree_manifest(root: Path) -> dict[str, str]:
    """目录清单：相对路径 → SHA-256（只读守卫断言用）。"""
    manifest: dict[str, str] = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            manifest[str(path.relative_to(root))] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return manifest


def _wait_for_state(
    service: DuplicateScanService,
    state: str,
    *,
    timeout: float = 10.0,
) -> object:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = service.status()
        if status.state == state:
            return status
        time.sleep(0.02)
    raise AssertionError(
        f"扫描未在 {timeout}s 内到达状态 {state}，当前 {service.status().state}"
    )


def _stop_thread(service: DuplicateScanService) -> None:
    """测试收尾：确保扫描线程退出，避免悬挂线程影响其他用例。"""
    service.progress_hook = None
    service._cancel_event.set()
    service._pause_event.clear()
    thread = service._thread
    if thread is not None and thread.is_alive():
        thread.join(timeout=5.0)


def _file(name: str, parent: str, extension: str, size: int, modified: int) -> ScanFile:
    return ScanFile(
        path=f"{parent}\\{name}",
        name=name,
        parent_path=parent,
        extension=extension,
        size_bytes=size,
        modified_ns=modified,
    )


def _entry(
    file: ScanFile, *, sha: str | None = None, doc: TextDocument | None = None
) -> ScanEntry:
    return ScanEntry(file=file, sha256=sha, document=doc)


def _doc(text: str) -> TextDocument:
    compact = "".join(text.split()).casefold()
    paragraphs = frozenset(
        hashlib.sha256("".join(p.split()).casefold().encode()).hexdigest()
        for p in text.split("\n")
        if p.strip()
    )
    return TextDocument(
        text_hash=hashlib.sha256(compact.encode()).hexdigest(),
        text=text,
        paragraph_hashes=paragraphs,
    )


def _doc_without_text(doc: TextDocument, distinct_hash: str) -> TextDocument:
    """超过 30 万字符比较上限的文档形态：有段落指纹，无全文。"""
    return TextDocument(
        text_hash=distinct_hash, text=None, paragraph_hashes=doc.paragraph_hashes
    )


# ------------------------------------------------------------------ 纯函数内核


def test_kernel_groups_same_stem_across_extensions_and_directories() -> None:
    entries = [
        _entry(_file("报告.txt", "C:/a", ".txt", 10, 1)),
        _entry(_file("报告.docx", "C:/b", ".docx", 20, 2)),
        _entry(_file("其他.txt", "C:/a", ".txt", 30, 3)),
    ]
    groups = group_snapshots(entries, kinds=("NAME",))
    assert len(groups) == 1
    assert groups[0].kind == "NAME"
    assert {member.name for member in groups[0].members} == {"报告.txt", "报告.docx"}


def test_kernel_exact_only_when_sha_matches() -> None:
    entries = [
        _entry(_file("a.txt", "C:/a", ".txt", 5, 1), sha="sha-1"),
        _entry(_file("b.txt", "C:/b", ".txt", 5, 2), sha="sha-1"),
        _entry(_file("c.txt", "C:/c", ".txt", 5, 3), sha="sha-2"),
        _entry(_file("d.txt", "C:/d", ".txt", 9, 4), sha=None),
    ]
    groups = group_snapshots(entries, kinds=("EXACT",))
    assert len(groups) == 1
    assert groups[0].kind == "EXACT"
    assert {member.name for member in groups[0].members} == {"a.txt", "b.txt"}


def test_kernel_text_same_hashes_equal_even_when_bytes_differ() -> None:
    # CRLF 语义：字节不同（SHA 不同）、归一化文本相同 → TEXT_SAME 而非 EXACT。
    doc = _doc("第一段内容\n第二段内容")
    entries = [
        _entry(_file("a.txt", "C:/a", ".txt", 20, 1), sha="sha-lf", doc=doc),
        _entry(_file("b.txt", "C:/b", ".txt", 22, 2), sha="sha-crlf", doc=doc),
    ]
    exact = group_snapshots(entries, kinds=("EXACT",))
    text = group_snapshots(entries, kinds=("TEXT_SAME",))
    assert exact == ()
    assert len(text) == 1
    assert text[0].kind == "TEXT_SAME"
    assert {member.name for member in text[0].members} == {"a.txt", "b.txt"}


def test_kernel_similar_requires_jaccard_and_ratio_thresholds() -> None:
    base = "\n".join(f"这是第{i}段的公共内容，用于构造相似文档。" for i in range(10))
    near = "\n".join(
        f"这是第{i}段的公共内容，用于构造相似文档。" if i != 5 else "这一段被微调过数值 128。"
        for i in range(10)
    )
    far = "\n".join(f"完全不同的主题句子编号{i}，与前面毫无关联。" for i in range(10))
    # 超限文档：段落指纹与 v2 相同（Jaccard 必过预筛），但全文为 None → 不确认。
    oversized = _doc_without_text(_doc(near), distinct_hash="oversized-hash")
    entries = [
        _entry(_file("v1.txt", "C:/a", ".txt", 100, 1), doc=_doc(base)),
        _entry(_file("v2.txt", "C:/a", ".txt", 101, 2), doc=_doc(near)),
        _entry(_file("far.txt", "C:/a", ".txt", 100, 3), doc=_doc(far)),
        _entry(_file("huge.txt", "C:/a", ".txt", 400_000, 4), doc=oversized),
    ]
    groups = group_snapshots(entries, kinds=("SIMILAR",))
    assert len(groups) == 1
    assert groups[0].kind == "SIMILAR"
    assert {member.name for member in groups[0].members} == {"v1.txt", "v2.txt"}
    assert groups[0].similarity is not None and groups[0].similarity >= 0.85


def test_kernel_similar_skips_below_prefilter() -> None:
    left = "\n".join(f"甲文档第{i}段：知识库本地化部署要点。" for i in range(6))
    right = "\n".join(f"乙文档第{i}段：年度预算编制说明。" for i in range(6))
    groups = group_snapshots(
        [
            _entry(_file("a.txt", "C:/a", ".txt", 10, 1), doc=_doc(left)),
            _entry(_file("b.txt", "C:/a", ".txt", 10, 2), doc=_doc(right)),
        ],
        kinds=("SIMILAR",),
    )
    assert groups == ()


def test_kernel_orders_groups_by_member_count_times_bytes() -> None:
    entries = [
        _entry(_file("同文.txt", "C:/a", ".txt", 100, 1), sha="s1"),
        _entry(_file("同文2.txt", "C:/a", ".txt", 100, 1), sha="s1"),
        _entry(_file("报告.txt", "C:/a", ".txt", 10, 1)),
        _entry(_file("报告.docx", "C:/b", ".docx", 10, 1)),
    ]
    groups = group_snapshots(entries)
    assert [group.kind for group in groups] == ["EXACT", "NAME"]
    assert len(groups[0].members) == 2 and groups[0].total_bytes == 200
    assert groups[1].total_bytes == 20


def test_kernel_text_pools_split_by_size_slack_and_cap() -> None:
    def make(path: str, size: int) -> ScanEntry:
        return _entry(_file(path, "C:/a", ".txt", size, 1))

    near = [make(f"n{i}.txt", 1000 + i) for i in range(5)]
    far = [make(f"f{i}.txt", 500_000 + i) for i in range(3)]
    pools = DuplicateScanService._text_pools(near + far)
    assert len(pools) == 2
    assert {entry.file.size_bytes for entry in pools[0]} <= {1000, 1001, 1002, 1003, 1004}
    # 池上限 2000：超出部分切开。
    big_pool = [make(f"b{i}.txt", 10_000 + i % 50) for i in range(2_050)]
    capped = DuplicateScanService._text_pools(big_pool)
    assert len(capped) == 2
    assert all(len(pool) <= 2_000 for pool in capped)


# ------------------------------------------------------------------ 服务端到端


def test_service_scan_fixture_finds_four_kinds_and_never_touches_files(
    tmp_path: Path,
) -> None:
    work = tmp_path / "资料"
    work.mkdir()
    for path in FIXTURES.rglob("*"):
        if path.is_file():
            target = work / path.relative_to(FIXTURES)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())

    service, database = _make_service(tmp_path)
    try:
        _add_index_root(database, work)
        assert _index_tree(database, work) == 9
        before = _tree_manifest(work)

        service.start()
        status = _wait_for_state(service, "COMPLETED")

        # 只读硬约束守卫：扫描前后文件数量与逐文件 SHA-256 完全不变。
        assert _tree_manifest(work) == before
        assert len(before) == 9
        assert status.state == "COMPLETED"
        assert status.processed_files == status.total_files
        assert status.skipped_files == 0

        page = service.list_groups()
        by_kind: dict[str, list] = {}
        for group in page.items:
            by_kind.setdefault(group.kind, []).append(group)
        assert set(by_kind) == {"NAME", "EXACT", "TEXT_SAME", "SIMILAR"}
        assert len(by_kind["EXACT"]) == 2  # 计划复制对 + 报告改名对
        assert len(by_kind["NAME"]) == 1  # 计划_v1.md 分布在两个目录
        assert len(by_kind["TEXT_SAME"]) == 1  # 纪要 LF/CRLF 对
        assert len(by_kind["SIMILAR"]) == 1  # 合同微改 docx 对

        name_group = by_kind["NAME"][0]
        assert {member.name for member in name_group.members} == {"计划_v1.md"}

        exact_paths = {
            frozenset(member.path for member in group.members)
            for group in by_kind["EXACT"]
        }
        assert (
            frozenset({str(work / "计划_v1.md"), str(work / "backup" / "计划_v1.md")})
            in exact_paths
        )
        assert (
            frozenset({str(work / "报告_final.txt"), str(work / "报告_draft.txt")})
            in exact_paths
        )

        text_group = by_kind["TEXT_SAME"][0]
        assert {member.name for member in text_group.members} == {
            "纪要_lf.txt",
            "纪要_crlf.txt",
        }

        similar_group = by_kind["SIMILAR"][0]
        assert {member.name for member in similar_group.members} == {
            "合同_v1.docx",
            "合同_v2.docx",
        }
        assert similar_group.similarity is not None
        assert 0.85 <= similar_group.similarity <= 1.0

        # 组排序：member_count × total_bytes 倒序 → docx 对（体积最大）第一。
        assert page.items[0].kind == "SIMILAR"
        # 组内成员按 modified_ns 倒序。
        members = similar_group.members
        assert members[0].modified_ns >= members[1].modified_ns

        # 新扫描清上一轮结果，重扫结果一致。
        service.start()
        _wait_for_state(service, "COMPLETED")
        assert service.list_groups().total == len(page.items)
    finally:
        _stop_thread(service)
        database.close()


def test_service_kind_filter_and_pagination(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    try:
        _add_index_root(database, FIXTURES)
        _index_tree(database, FIXTURES)
        service.start()
        _wait_for_state(service, "COMPLETED")
        exact_page = service.list_groups(kind="EXACT")
        assert exact_page.total == 2
        assert {group.kind for group in exact_page.items} == {"EXACT"}
        first_page = service.list_groups(page=1, page_size=3)
        second_page = service.list_groups(page=2, page_size=3)
        assert first_page.total == 5
        assert len(first_page.items) == 3
        assert len(second_page.items) == 2
        assert {group.id for group in first_page.items}.isdisjoint(
            {group.id for group in second_page.items}
        )
    finally:
        _stop_thread(service)
        database.close()


def test_service_pause_resume_then_complete(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    try:
        _add_index_root(database, FIXTURES)
        _index_tree(database, FIXTURES)
        paused = [False]

        def hook(phase: str, processed: int) -> None:
            if not paused[0]:
                paused[0] = True
                service.pause()

        service.progress_hook = hook
        service.start()
        paused_status = _wait_for_state(service, "PAUSED")
        assert paused_status.state == "PAUSED"
        assert paused_status.processed_files < paused_status.total_files

        # 暂停期间重复 start → 409（服务层为 ALREADY_RUNNING 错误）。
        with pytest.raises(MkbError) as conflict:
            service.start()
        assert conflict.value.code is ErrorCode.DUPLICATE_SCAN_ALREADY_RUNNING

        service.resume()
        final = _wait_for_state(service, "COMPLETED")
        assert final.processed_files == final.total_files
    finally:
        _stop_thread(service)
        database.close()


def test_service_cancel_keeps_partial_results(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    try:
        _add_index_root(database, FIXTURES)
        _index_tree(database, FIXTURES)
        cancelled = [False]

        def hook(phase: str, processed: int) -> None:
            if not cancelled[0]:
                cancelled[0] = True
                service.cancel()

        service.progress_hook = hook
        service.start()
        status = _wait_for_state(service, "CANCELLED")
        assert status.state == "CANCELLED"
        assert status.finished_at is not None

        # 取消保留部分结果（决策点 ⑪ A）：NAME 组已在第一阶段落库可查。
        page = service.list_groups()
        assert page.run_state == "CANCELLED"
        assert {group.kind for group in page.items} == {"NAME"}

        # 取消后再次取消/暂停 → 400 INVALID_STATE。
        with pytest.raises(MkbError) as state_error:
            service.cancel()
        assert state_error.value.code is ErrorCode.DUPLICATE_SCAN_INVALID_STATE
    finally:
        _stop_thread(service)
        database.close()


def test_service_rejects_roots_outside_index(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    try:
        _add_index_root(database, FIXTURES)
        _index_tree(database, FIXTURES)
        outside = tmp_path / "外面"
        outside.mkdir()
        with pytest.raises(MkbError) as error:
            service.start([str(outside)])
        assert error.value.code is ErrorCode.DUPLICATE_SCAN_INVALID_ROOT
    finally:
        _stop_thread(service)
        database.close()


def test_service_scans_only_requested_subtree(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    try:
        _add_index_root(database, FIXTURES)
        _index_tree(database, FIXTURES)
        status = service.start([str(FIXTURES / "backup")])
        assert status.state == "SCANNING"
        final = _wait_for_state(service, "COMPLETED")
        # 只扫子目录：同名+字节两阶段各计 1，.md 可解析文本阶段再计 1。
        assert final.total_files == 3
        assert final.processed_files == 3
        assert final.roots == (str(FIXTURES / "backup"),)
        assert service.list_groups().total == 0  # 单个文件不构成重复组
    finally:
        _stop_thread(service)
        database.close()


def test_service_skips_stale_files_missing_on_disk(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    try:
        _add_index_root(database, FIXTURES)
        _index_tree(database, FIXTURES)
        _index_ghost(database, tmp_path / "已消失.txt")  # 索引里有、磁盘上没有
        service.start()
        final = _wait_for_state(service, "COMPLETED")
        assert final.state == "COMPLETED"
        assert final.skipped_files >= 1
        # ghost 无内容可读 → 不产生文本层分组；其余分组照常。
        kinds = {group.kind for group in service.list_groups().items}
        assert "TEXT_SAME" in kinds
    finally:
        _stop_thread(service)
        database.close()


def test_recover_interrupted_marks_stale_runs_cancelled(tmp_path: Path) -> None:
    service, database = _make_service(tmp_path)
    try:
        now = "2026-10-09T00:00:00+00:00"
        database.execute(
            """
            INSERT INTO duplicate_scan_runs(id, state, phase, roots_json, started_at, updated_at)
            VALUES ('run-a', 'SCANNING', 'exact', '[]', ?, ?),
                   ('run-b', 'PAUSED', 'text', '[]', ?, ?),
                   ('run-c', 'COMPLETED', 'done', '[]', ?, ?)
            """,
            (now, now, now, now, now, now),
        )
        assert service.recover_interrupted() == 2
        states = {
            str(row["id"]): str(row["state"])
            for row in database.execute("SELECT id, state FROM duplicate_scan_runs")
        }
        assert states == {"run-a": "CANCELLED", "run-b": "CANCELLED", "run-c": "COMPLETED"}
        # 再次恢复：无可恢复项。
        assert service.recover_interrupted() == 0
    finally:
        database.close()
