"""待办提醒聚合：工作日志 + 自定义定时提醒。"""

from __future__ import annotations

from datetime import datetime

import pytest

from mkb_core.service.reminders import ReminderService


class FakeWorklogs:
    def __init__(self, entries: list[dict[str, object]]) -> None:
        self.entries = entries

    def list_by_date(self, entry_date: str) -> list[dict[str, object]]:
        return [entry for entry in self.entries if entry["entry_date"] == entry_date]


def _service(tmp_path) -> ReminderService:
    worklogs = FakeWorklogs(
        [
            {
                "id": "w1",
                "entry_date": "2026-11-04",
                "title": "完成客户导入联调",
                "status": "in_progress",
                "start_time": "09:30",
                "created_at": "2026-11-04T01:00:00+00:00",
            },
            {
                "id": "w2",
                "entry_date": "2026-11-04",
                "title": "已经完成的事",
                "status": "done",
                "start_time": "08:00",
                "created_at": "2026-11-04T00:00:00+00:00",
            },
        ]
    )
    return ReminderService(worklogs, tmp_path / "config" / "reminders.json")


def test_custom_reminder_persists_and_validates(tmp_path) -> None:
    service = _service(tmp_path)
    item = service.add_custom("9:05", "喝水", date="2026-11-04")
    assert item.time == "09:05"

    with pytest.raises(ValueError, match="时间格式"):
        service.add_custom("25:00", "不可能的时间")
    with pytest.raises(ValueError, match="提醒内容"):
        service.add_custom("10:00", "   ")

    reloaded = _service(tmp_path)
    reloaded_items = reloaded.items(datetime(2026, 11, 4, 9, 0).astimezone())
    assert [entry.title for entry in reloaded_items if entry.kind == "custom"] == ["喝水"]


def test_due_custom_fires_once_at_or_after_time(tmp_path) -> None:
    service = _service(tmp_path)
    service.add_custom("15:00", "开会", date="2026-11-04")

    before = datetime(2026, 11, 4, 14, 59).astimezone()
    assert service.due_custom(before) == []

    at_time = datetime(2026, 11, 4, 15, 0).astimezone()
    due = service.due_custom(at_time)
    assert [item.title for item in due] == ["开会"]
    assert due[0].view == "settings"
    # 同一天同一分钟只提醒一次
    assert service.due_custom(datetime(2026, 11, 4, 15, 1).astimezone()) == []


def test_custom_reminder_leaves_todo_list_once_time_passed(tmp_path) -> None:
    """过点的自定义提醒不再挂在待办里（用户反馈：不能一直显示到午夜）。"""
    service = _service(tmp_path)
    service.add_custom("15:00", "开会", date="2026-11-04")

    before = service.items(datetime(2026, 11, 4, 14, 59).astimezone())
    assert [item.kind for item in before if item.kind == "custom"] == ["custom"]

    after = service.items(datetime(2026, 11, 4, 15, 0).astimezone())
    assert [item for item in after if item.kind == "custom"] == []

    # 待办里消失了，到点弹卡照样触发一次
    due = service.due_custom(datetime(2026, 11, 4, 15, 1).astimezone())
    assert [item.title for item in due] == ["开会"]


def test_history_records_and_searches_past_reminders(tmp_path) -> None:
    """过点提醒离开待办后进历史，可搜索回查（用户要求历史可查）。"""
    service = _service(tmp_path)
    service.add_custom("09:00", "晨会", date="2026-11-03")
    service.add_custom("15:00", "开会", date="2026-11-04")
    service.add_custom("17:30", "交周报", date="2026-11-04")
    # 15:00 那条已到点弹卡
    service.due_custom(datetime(2026, 11, 4, 15, 0).astimezone())

    history = service.history()
    assert [item.text for item in history] == ["交周报", "开会", "晨会"]  # 新→旧
    assert history[1].fired is True
    assert history[0].fired is False

    matched = service.history(query="开会")
    assert [item.text for item in matched] == ["开会"]

    # 历史里查得到 ≠ 待办里还挂着：15:00 过点后待办里只剩 17:30
    todo = service.items(datetime(2026, 11, 4, 16, 0).astimezone())
    assert [item.title for item in todo if item.kind == "custom"] == ["交周报"]

    # 重启（重新加载文件）后历史仍在
    reloaded = _service(tmp_path)
    assert [item.text for item in reloaded.history()] == ["交周报", "开会", "晨会"]


def test_history_limit_and_empty_query(tmp_path) -> None:
    service = _service(tmp_path)
    for minute in range(5):
        service.add_custom(f"0{minute}:00", f"提醒{minute}", date="2026-11-04")
    limited = service.history(limit=2)
    assert len(limited) == 2
    assert [item.text for item in limited] == ["提醒4", "提醒3"]


def test_delete_custom(tmp_path) -> None:
    service = _service(tmp_path)
    item = service.add_custom("15:00", "开会", date="2026-11-04")
    assert service.delete_custom(item.id) is True
    assert service.delete_custom(item.id) is False
    remaining = service.items(datetime(2026, 11, 4, 9, 0).astimezone())
    assert [entry for entry in remaining if entry.kind == "custom"] == []


def test_add_custom_past_time_never_becomes_due(tmp_path) -> None:
    """建提醒那一刻已过点的（比如 23 点补建 09:30 的会），不能再触发到点提醒。"""
    service = _service(tmp_path)
    service.add_custom("09:30", "团队站会", now=datetime(2026, 11, 4, 23, 40).astimezone())

    # 创建瞬间与当天内都不算「到点」——昨晚实测补建白天提醒会立刻弹粘性卡挂一夜
    assert service.due_custom(datetime(2026, 11, 4, 23, 41).astimezone()) == []
    assert service.due_custom(datetime(2026, 11, 4, 23, 59).astimezone()) == []


def test_future_time_still_fires_at_due_moment(tmp_path) -> None:
    service = _service(tmp_path)
    service.add_custom("23:58", "提交周报", now=datetime(2026, 11, 4, 21, 0).astimezone())
    due = service.due_custom(datetime(2026, 11, 4, 23, 58).astimezone())
    assert [item.title for item in due] == ["提交周报"]


def test_still_valid_filters_deleted_and_stale_dates(tmp_path) -> None:
    """粘性卡的时效自查：删除、跨天后 id 不再有效。"""
    service = _service(tmp_path)
    kept = service.add_custom("15:00", "开会", date="2026-11-04")
    gone = service.add_custom("16:00", "复盘", date="2026-11-04")
    service.delete_custom(gone.id)

    assert service.still_valid(
        [kept.id, gone.id, "ghost"], now=datetime(2026, 11, 4, 12, 0).astimezone()
    ) == {kept.id}
    # 跨天（date 不再是今天）→ 全部失效
    assert service.still_valid(
        [kept.id], now=datetime(2026, 11, 5, 12, 0).astimezone()
    ) == set()
    assert service.still_valid([], now=datetime(2026, 11, 4, 12, 0).astimezone()) == set()
