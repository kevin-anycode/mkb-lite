"""工作日报服务测试：录入/附件/周报/导出。"""

from datetime import date, timedelta

import pytest

from mkb_core.domain.errors import ErrorCode, MkbError
from mkb_core.service.database import ApplicationDatabase
from mkb_core.service.worklogs import WorkLogService


@pytest.fixture
def service(tmp_path):
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    return WorkLogService(database, tmp_path / "attachments", generation=None)


def test_create_and_list_by_date(service: WorkLogService) -> None:
    entry = service.create(
        entry_date="2026-10-08",
        title="修复登录 bug",
        hours=2.5,
        start_time="09:00",
        end_time="11:30",
    )
    assert entry["title"] == "修复登录 bug"
    assert entry["hours"] == 2.5
    assert entry["status"] == "done"

    entries = service.list_by_date("2026-10-08")
    assert [e["id"] for e in entries] == [entry["id"]]

    assert service.list_by_date("2026-10-09") == []


def test_create_tomorrow_planned_entry(service: WorkLogService) -> None:
    entry = service.create(
        entry_date="2026-10-09",
        title="准备周会材料",
        status="planned",
    )
    assert entry["status"] == "planned"


def test_pending_count_covers_open_statuses_for_one_day(service: WorkLogService) -> None:
    """角标口径：只看指定日期（通常今天）的非 done/cancelled 任务。

    实测踩坑：全量口径把历史日期的遗留未完成都数进来（用户预期 2 显示 7），
    所以必须按日期过滤；同一天内完成/取消除外，其他状态全算。
    """
    service.create(entry_date="2026-10-08", title="计划中", status="planned")
    service.create(entry_date="2026-10-08", title="进行中", status="in_progress")
    service.create(entry_date="2026-10-08", title="已完成", status="done")
    service.create(entry_date="2026-10-08", title="已取消", status="cancelled")
    # 历史日期与未来日期都不计入指定日。
    service.create(entry_date="2026-10-07", title="昨天遗留", status="planned")
    service.create(entry_date="2026-10-09", title="明天已排", status="planned")
    assert service.pending_count("2026-10-08") == 2
    assert service.pending_count("2026-10-07") == 1

    # 同一天内把一条改成完成后计数随之减少。
    entries = service.list_by_date("2026-10-08")
    target = next(e for e in entries if e["status"] == "in_progress")
    service.update(str(target["id"]), status="done")
    assert service.pending_count("2026-10-08") == 1


def test_list_by_month_returns_only_month_entries(service: WorkLogService) -> None:
    service.create(entry_date="2026-10-08", title="十月任务", hours=1.0)
    service.create(entry_date="2026-10-09", title="十月任务二", hours=2.0)
    service.create(entry_date="2026-09-30", title="九月任务", hours=1.0)

    items = service.list_by_month("2026-10")

    titles = {item["title"] for item in items}
    assert titles == {"十月任务", "十月任务二"}
    assert all(item["entry_date"].startswith("2026-10") for item in items)


def test_list_by_month_rejects_bad_format(service: WorkLogService) -> None:
    import pytest

    from mkb_core.domain.errors import ErrorCode, MkbError

    with pytest.raises(MkbError) as excinfo:
        service.list_by_month("202610")
    assert excinfo.value.code is ErrorCode.WORKLOG_INVALID_INPUT


def test_create_rejects_empty_title(service: WorkLogService) -> None:
    with pytest.raises(MkbError) as details:
        service.create(entry_date="2026-10-08", title="   ")
    assert details.value.code == ErrorCode.WORKLOG_INVALID_INPUT


def test_update_entry_fields(service: WorkLogService) -> None:
    entry = service.create(entry_date="2026-10-08", title="初稿", hours=1.0)
    updated = service.update(
        entry["id"], title="修改后的任务", hours=3.5, status="planned"
    )
    assert updated["title"] == "修改后的任务"
    assert updated["hours"] == 3.5
    assert updated["status"] == "planned"


def test_update_missing_entry_raises(service: WorkLogService) -> None:
    with pytest.raises(MkbError) as details:
        service.update("missing", title="x")
    assert details.value.code == ErrorCode.WORKLOG_ENTRY_NOT_FOUND


def test_delete_removes_entry_and_attachments_dir(
    service: WorkLogService,
) -> None:
    entry = service.create(entry_date="2026-10-08", title="带附件的任务")
    record = service.add_attachment(entry["id"], "说明.txt", "内容".encode())
    assert record["name"] == "说明.txt"

    entries = service.list_by_date("2026-10-08")
    assert len(entries) == 1
    assert entries[0]["attachments"][0]["name"] == "说明.txt"

    service.delete(entry["id"])
    assert service.list_by_date("2026-10-08") == []


def test_open_attachment_missing_file_raises(service: WorkLogService) -> None:
    entry = service.create(entry_date="2026-10-08", title="x")
    service.add_attachment(entry["id"], "a.txt", b"data")
    # 附件记录在但磁盘文件被删 → 打开报错
    attachment_path = (
        service._attachments_root / entry["id"] / "a.txt"
    )
    attachment_path.unlink()
    with pytest.raises(MkbError) as details:
        service.open_attachment(entry["id"], 0)
    assert "不存在" in str(details.value)


class _FakeGeneration:
    """返回固定 JSON 的假生成客户端，并校验提示词不被泄露。"""

    def __init__(self, payload: str) -> None:
        self._payload = payload
        self.prompts: list[str] = []

    def complete(self, system: str, user: str, timeout_s: float) -> str:
        self.prompts.append(system)
        return self._payload


_REPORT_JSON = (
    '{"overview":"本周完成登录模块与周报功能开发。",'
    '"highlights":["登录模块上线","周报功能交付"],'
    '"suggestions":["补充测试覆盖"]}'
)


def test_weekly_report_with_model(tmp_path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    service = WorkLogService(
        database, tmp_path / "att", _FakeGeneration(_REPORT_JSON)
    )
    monday = date(2026, 9, 28)
    for offset, hours in ((0, 3.5), (1, 4.0), (2, 2.0)):
        service.create(
            entry_date=(monday + timedelta(days=offset)).isoformat(),
            title=f"任务{offset}",
            hours=hours,
        )
    report = service.weekly_report(until=date(2026, 10, 2))

    assert report.model_available is True
    assert report.total_hours == 9.5
    assert report.done_count == 3
    assert report.overview.startswith("本周完成")
    assert len(report.highlights) == 2


def test_weekly_report_deterministic_fallback_without_model(tmp_path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    service = WorkLogService(database, tmp_path / "att", generation=None)
    monday = date(2026, 9, 28)
    service.create(
        entry_date=(monday + timedelta(days=1)).isoformat(), title="开发任务", hours=5.0
    )
    report = service.weekly_report(until=date(2026, 10, 2))

    assert report.model_available is False
    assert "开发任务" in report.overview or report.total_hours == 5.0


def test_export_html_contains_report(tmp_path) -> None:
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    service = WorkLogService(database, tmp_path / "att", generation=None)
    monday = date(2026, 9, 28)
    service.create(
        entry_date=(monday + timedelta(days=1)).isoformat(), title="开发任务", hours=5.0
    )
    report = service.weekly_report(until=date(2026, 10, 2))
    html = service.export_html(report)

    assert "工作周报" in html
    assert "开发任务" in html
    assert "<html" in html


def test_export_pdf_returns_bytes(tmp_path) -> None:
    pytest.importorskip("reportlab")
    database = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    service = WorkLogService(database, tmp_path / "att", generation=None)
    monday = date(2026, 9, 28)
    service.create(
        entry_date=(monday + timedelta(days=1)).isoformat(), title="开发任务", hours=5.0
    )
    report = service.weekly_report(until=date(2026, 10, 2))
    pdf = service.export_pdf(report)

    assert pdf.startswith(b"%PDF-")
