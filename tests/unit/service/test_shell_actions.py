"""ShellActionService：自动建库 + enqueue、多选合并窗口、RUNNING 后新 job、consume。"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.service.catalog import Catalog
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.jobs import JobService
from mkb_core.service.shell_actions import (
    DEFAULT_LIBRARY_NAME,
    ShellActionService,
)


class _Context:
    """一个测试一套装配：database/catalog/jobs 同库。"""

    def __init__(self, tmp_path: Path, *, merge_window_seconds: float = 60.0) -> None:
        self.database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
        self.catalog = Catalog(self.database)
        self.jobs = JobService(self.database)
        self.now = datetime.now(UTC)
        self.service = ShellActionService(
            self.database,
            self.catalog,
            self.jobs,
            merge_window_seconds=merge_window_seconds,
            now_provider=lambda: self.now,
        )

    def advance(self, seconds: float) -> None:
        self.now = self.now + timedelta(seconds=seconds)

    def job_status(self, job_id: str) -> str:
        row = self.database.execute(
            "SELECT status FROM jobs WHERE id = ?", (job_id,)
        ).fetchone()
        return str(row["status"])

    def close(self) -> None:
        self.database.close()


def test_import_targets_quick_collection_library(tmp_path: Path) -> None:
    context = _Context(tmp_path)
    try:
        # 已有的正式库不应成为右键导入的目标
        context.catalog.create_knowledge_base("已有库", "blue")
        context.catalog.create_knowledge_base("第二个库", "teal")

        action = context.service.create("import", ["C:/docs/合同.pdf"])

        assert action.kind == "import"
        assert action.status == "pending"
        job = context.jobs.get(action.job_id or "")
        kb = context.catalog.get_knowledge_base(job.knowledge_base_id)
        assert kb.name == DEFAULT_LIBRARY_NAME  # 独立「快速收藏」库
        assert [str(p) for p in job.request.paths] == ["C:\\docs\\合同.pdf"]
        assert job.request.recursive is True

        # 第二次导入复用同一个「快速收藏」库，不会重复建库
        action2 = context.service.create("import", ["C:/docs/方案.pdf"])
        job2 = context.jobs.get(action2.job_id or "")
        assert job2.knowledge_base_id == job.knowledge_base_id
        assert len(context.catalog.list_knowledge_bases()) == 3
    finally:
        context.close()


def test_import_without_knowledge_base_creates_default(tmp_path: Path) -> None:
    context = _Context(tmp_path)
    try:
        action = context.service.create("import", ["C:/docs/a.txt"])

        libraries = context.catalog.list_knowledge_bases()
        assert [lib.name for lib in libraries] == [DEFAULT_LIBRARY_NAME]
        job = context.jobs.get(action.job_id or "")
        assert job.knowledge_base_id == libraries[0].id
    finally:
        context.close()


def test_multi_select_merges_into_one_pending_job(tmp_path: Path) -> None:
    context = _Context(tmp_path)
    try:
        first = context.service.create("import", ["C:/docs/a.txt"])
        context.advance(2)
        second = context.service.create("import", ["C:/docs/b.txt"])
        context.advance(2)
        third = context.service.create("import", ["C:/docs/A.txt"])  # 仅大小写不同

        assert second.id == first.id
        assert third.id == first.id
        job = context.jobs.get(first.job_id or "")
        assert len(job.request.paths) == 1  # 合并只追加 items，不改原请求
        items = context.jobs.list_items(job.id)
        # INSERT OR IGNORE 幂等：A.txt 与 a.txt 归一化后同路径，只剩一条。
        assert sorted(item.source_path.name for item in items) == ["a.txt", "b.txt"]
        # paths_json 记录脚本原样送来的路径（不做 resolve，供排查回显）。
        assert [str(p) for p in third.paths] == ["C:/docs/a.txt", "C:/docs/b.txt", "C:/docs/A.txt"]
    finally:
        context.close()


def test_merge_window_expiry_creates_new_job(tmp_path: Path) -> None:
    context = _Context(tmp_path)
    try:
        first = context.service.create("import", ["C:/docs/a.txt"])
        context.advance(61)  # 默认 60s 窗口之外

        second = context.service.create("import", ["C:/docs/b.txt"])

        assert second.id != first.id
        assert second.job_id != first.job_id
        assert len(context.jobs.list_items(first.job_id or "")) == 1
        assert len(context.jobs.list_items(second.job_id or "")) == 1
    finally:
        context.close()


def test_running_job_creates_new_action(tmp_path: Path) -> None:
    context = _Context(tmp_path)
    try:
        first = context.service.create("import", ["C:/docs/a.txt"])
        # ImportWorkerLoop 已认领：PENDING → RUNNING。
        context.database.execute(
            "UPDATE jobs SET status = 'RUNNING' WHERE id = ?", (first.job_id,)
        )
        context.advance(1)

        second = context.service.create("import", ["C:/docs/b.txt"])

        assert second.id != first.id
        assert second.job_id != first.job_id
        assert context.job_status(second.job_id or "") == "PENDING"
    finally:
        context.close()


def test_consumed_import_action_does_not_merge(tmp_path: Path) -> None:
    context = _Context(tmp_path)
    try:
        first = context.service.create("import", ["C:/docs/a.txt"])
        context.service.consume(first.id)

        second = context.service.create("import", ["C:/docs/b.txt"])

        assert second.id != first.id
    finally:
        context.close()


def test_search_action_keeps_one_action_per_call(tmp_path: Path) -> None:
    context = _Context(tmp_path)
    try:
        first = context.service.create("search", ["C:/docs/季度报告 final.pdf"])
        second = context.service.create("search", ["C:/docs/季度报告 final.pdf"])

        assert first.id != second.id
        assert first.query == "季度报告 final"
        assert second.query == "季度报告 final"
        assert first.job_id is None
        assert first.status == "pending"
    finally:
        context.close()


def test_search_action_uses_folder_name_for_directory(tmp_path: Path) -> None:
    context = _Context(tmp_path)
    try:
        action = context.service.create("search", ["C:/projects/项目资料库"])
        assert action.query == "项目资料库"
    finally:
        context.close()


def test_consume_is_idempotent_and_get_missing_raises(tmp_path: Path) -> None:
    context = _Context(tmp_path)
    try:
        action = context.service.create("search", ["C:/docs/a.txt"])
        consumed = context.service.consume(action.id)
        again = context.service.consume(action.id)
        assert consumed.status == "consumed"
        assert again.status == "consumed"
        assert context.service.get(action.id).status == "consumed"

        with pytest.raises(MkbError) as error:
            context.service.get("missing-id")
        assert error.value.code is ErrorCode.SHELL_ACTION_NOT_FOUND
    finally:
        context.close()


def test_create_rejects_empty_paths(tmp_path: Path) -> None:
    context = _Context(tmp_path)
    try:
        with pytest.raises(ValueError):
            context.service.create("import", ["   "])
        with pytest.raises(ValueError):
            context.service.create("search", [])
    finally:
        context.close()


def test_duplicate_paths_in_single_request_dedupe(tmp_path: Path) -> None:
    context = _Context(tmp_path)
    try:
        action = context.service.create("import", ["C:/docs/a.txt", "C:/docs/a.txt"])
        job = context.jobs.get(action.job_id or "")
        assert [str(p) for p in job.request.paths] == ["C:\\docs\\a.txt"]
    finally:
        context.close()
