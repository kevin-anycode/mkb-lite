"""待办提醒 API：鉴权、列表、新增校验、删除不存在。"""

from fastapi.testclient import TestClient

from mkb_core.api.app import ApiServices, create_app
from mkb_core.service.reminders import ReminderItem


class FakeReminders:
    def __init__(self) -> None:
        self.entries: list[ReminderItem] = []

    def items(self) -> list[ReminderItem]:
        return list(self.entries)

    def history(self, query: str | None = None, limit: int = 100) -> list["ReminderHistoryItem"]:
        from mkb_core.service.reminders import ReminderHistoryItem

        items = [
            ReminderHistoryItem(
                id="reminder-1", date="2026-11-04", time="15:00", text="开会", fired=True
            ),
            ReminderHistoryItem(
                id="reminder-2", date="2026-11-03", time="09:00", text="晨会", fired=False
            ),
        ]
        needle = (query or "").strip().casefold()
        if needle:
            items = [item for item in items if needle in item.text.casefold()]
        return items[: max(1, limit)]

    def add_custom(self, time: str, text: str, *, now=None, date=None) -> ReminderItem:
        if time != "15:00":
            raise ValueError("时间格式应为 HH:mm。")
        item = ReminderItem(
            id="reminder-1",
            kind="custom",
            kind_label="自定义",
            title=text,
            detail="定时提醒",
            time=time,
            view="settings",
        )
        self.entries.append(item)
        return item

    def delete_custom(self, reminder_id: str) -> bool:
        before = len(self.entries)
        self.entries = [item for item in self.entries if item.id != reminder_id]
        return len(self.entries) != before


def _client(reminders: FakeReminders) -> TestClient:
    services = ApiServices(
        catalog=None,  # type: ignore[arg-type]
        jobs=None,  # type: ignore[arg-type]
        search=None,  # type: ignore[arg-type]
        ask=None,  # type: ignore[arg-type]
        conversations=None,  # type: ignore[arg-type]
        sources=None,  # type: ignore[arg-type]
        reminders=reminders,  # type: ignore[arg-type]
    )
    return TestClient(create_app(services, install_token="local-secret"))


def test_reminders_require_authorization() -> None:
    client = _client(FakeReminders())
    try:
        assert client.get("/v1/reminders").status_code == 401
        assert (
            client.post(
                "/v1/reminders", json={"time": "15:00", "text": "开会"}
            ).status_code
            == 401
        )
    finally:
        client.close()


def test_create_list_and_delete_reminder() -> None:
    client = _client(FakeReminders())
    headers = {"Authorization": "Bearer local-secret"}
    try:
        created = client.post(
            "/v1/reminders", json={"time": "15:00", "text": "开会"}, headers=headers
        )
        assert created.status_code == 200
        assert created.json()["data"]["title"] == "开会"

        listed = client.get("/v1/reminders", headers=headers).json()["data"]
        assert listed["count"] == 1
        assert listed["items"][0]["time"] == "15:00"

        deleted = client.delete("/v1/reminders/reminder-1", headers=headers)
        assert deleted.status_code == 200

        missing = client.delete("/v1/reminders/reminder-1", headers=headers)
        assert missing.status_code == 404
        assert missing.json()["error"]["code"] == "REMINDER_NOT_FOUND"
    finally:
        client.close()


def test_reminder_history_requires_authorization_and_lists() -> None:
    client = _client(FakeReminders())
    try:
        # 未带令牌 → 401
        assert client.get("/v1/reminders/history").status_code == 401

        headers = {"Authorization": "Bearer local-secret"}
        listed = client.get("/v1/reminders/history", headers=headers).json()["data"]
        assert listed["count"] == 2
        assert listed["items"][0]["text"] == "开会"
        assert listed["items"][0]["fired"] is True

        # 按内容搜索
        matched = client.get(
            "/v1/reminders/history", params={"query": "晨会"}, headers=headers
        ).json()["data"]
        assert [item["text"] for item in matched["items"]] == ["晨会"]

        # limit 生效
        limited = client.get(
            "/v1/reminders/history", params={"limit": 1}, headers=headers
        ).json()["data"]
        assert limited["count"] == 1
    finally:
        client.close()


def test_invalid_reminder_time_returns_400() -> None:
    client = _client(FakeReminders())
    headers = {"Authorization": "Bearer local-secret"}
    try:
        response = client.post(
            "/v1/reminders", json={"time": "9:00", "text": "开会"}, headers=headers
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "REMINDER_INVALID"
    finally:
        client.close()
