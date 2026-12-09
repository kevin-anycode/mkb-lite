"""待办提醒：把今天的工作日志、邮件待办和用户自定义提醒汇总到一处。

- 工作日志：今天状态为 planned / in_progress 的记录；
- 邮件待办：overdue / today / next7 / waiting / needs_review 里的活跃项；
- 自定义提醒：今天 HH:mm 的一次性提醒，到点后由宠物触发一次；
  过点即视为完成，不再挂在待办列表（今日总览/托盘/宠物同步消失），
  但记录进历史（history），供用户回查自己设过哪些提醒。
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from mkb_core.service.worklogs import WorkLogService

_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")

# 历史提醒最多保留条数：超出后丢弃最旧的，防止 reminders.json 无限增长。
_MAX_HISTORY = 500

_WORKLOG_STATUS = {"planned": "计划中", "in_progress": "进行中"}


class ReminderItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    kind: Literal["worklog", "mail", "custom"]
    kind_label: str
    title: str
    detail: str = ""
    time: str
    view: Literal["worklog", "mail", "settings"]


class ReminderHistoryItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    date: str
    time: str
    text: str
    fired: bool


def _normalize_time(value: str | None) -> str | None:
    if not value:
        return None
    match = _TIME_RE.match(value.strip())
    if not match:
        return None
    return f"{int(match.group(1)):02d}:{match.group(2)}"


def _local_hhmm(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone().strftime("%H:%M")


class ReminderService:
    """聚合提醒 + 自定义提醒持久化（线程安全，宠物/托盘/API 共用）。"""

    def __init__(
        self,
        worklogs: WorkLogService,
        path: Path,
    ) -> None:
        self._worklogs = worklogs
        self._path = path
        self._lock = threading.RLock()
        self._custom: list[dict[str, object]] = []
        self._cache_at = 0.0
        self._cache_items: list[ReminderItem] = []
        self._load()

    # ------------------------------------------------------------------ 查询

    def items(self, now: datetime | None = None) -> list[ReminderItem]:
        reference = now or datetime.now().astimezone()
        # 宠物每跳一次、托盘每 1.8s 都会来取：实时调用缓 3 秒，避免重复查库。
        cacheable = now is None
        stamp = reference.timestamp()
        if cacheable and self._cache_items and stamp - self._cache_at < 3.0:
            return list(self._cache_items)
        today = reference.date().isoformat()
        items: list[ReminderItem] = []
        items.extend(self._worklog_items(today))
        items.extend(self._custom_items(today, reference.strftime("%H:%M")))
        # 工作日志排最上面（用户要求），其次自定义定时提醒，邮件待办随后；
        # 同组内按时间升序，没定时间的沉底。
        kind_order = {"worklog": 0, "custom": 1, "mail": 2}
        items.sort(
            key=lambda item: (
                kind_order.get(item.kind, 3),
                item.time == "待定",
                item.time,
                item.kind,
            )
        )
        if cacheable:
            self._cache_at = stamp
            self._cache_items = items
        return items

    def count(self, now: datetime | None = None) -> int:
        return len(self.items(now))

    def _worklog_items(self, today: str) -> list[ReminderItem]:
        result: list[ReminderItem] = []
        try:
            entries = self._worklogs.list_by_date(today)
        except Exception:
            return result
        for entry in entries:
            status = str(entry.get("status", ""))
            if status not in _WORKLOG_STATUS:
                continue
            start = _normalize_time(
                str(entry["start_time"]) if entry.get("start_time") else None
            )
            if start is None:
                created = entry.get("created_at")
                start = _local_hhmm(datetime.fromisoformat(str(created))) if created else None
            result.append(
                ReminderItem(
                    id=f"worklog:{entry['id']}",
                    kind="worklog",
                    kind_label="工作日志",
                    title=str(entry.get("title", "")).strip() or "未命名工作",
                    detail=_WORKLOG_STATUS[status],
                    time=start or "待定",
                    view="worklog",
                )
            )
        return result

    def _custom_items(self, today: str, current: str) -> list[ReminderItem]:
        with self._lock:
            custom = [dict(item) for item in self._custom]
        return [
            ReminderItem(
                id=str(item["id"]),
                kind="custom",
                kind_label="自定义",
                title=str(item["text"]),
                detail="定时提醒",
                time=str(item["time"]),
                view="settings",
            )
            for item in custom
            if item.get("date") == today
            and item.get("enabled", True)
            # 过点即完成：到点弹过卡后，提醒不该在待办里挂一整天。
            and str(item["time"]) > current
        ]

    def history(self, query: str | None = None, limit: int = 100) -> list[ReminderHistoryItem]:
        """历史提醒（含今天），新→旧排序；query 按内容模糊过滤。"""
        needle = (query or "").strip().casefold()
        with self._lock:
            custom = [dict(item) for item in self._custom]
        items = [
            ReminderHistoryItem(
                id=str(item["id"]),
                date=str(item.get("date", "")),
                time=str(item["time"]),
                text=str(item["text"]),
                fired=item.get("last_shown") == item.get("date"),
            )
            for item in custom
            if item.get("date")
        ]
        items.sort(key=lambda item: (item.date, item.time), reverse=True)
        if needle:
            items = [item for item in items if needle in item.text.casefold()]
        return items[: max(1, min(limit, 500))]

    # ------------------------------------------------------------------ 自定义提醒

    def add_custom(
        self,
        time: str,
        text: str,
        *,
        now: datetime | None = None,
        date: str | None = None,
    ) -> ReminderItem:
        normalized = _normalize_time(time)
        if normalized is None:
            raise ValueError("时间格式应为 HH:mm。")
        content = text.strip()
        if not content:
            raise ValueError("提醒内容不能为空。")
        if len(content) > 80:
            raise ValueError("提醒内容不能超过 80 个字。")
        reference = now or datetime.now().astimezone()
        item_date = date or reference.date().isoformat()
        item = {
            "id": str(uuid.uuid4()),
            "date": item_date,
            "time": normalized,
            "text": content,
            "enabled": True,
            "last_shown": None,
        }
        # 过点即完成：建提醒时那一刻已经过了当天的 HH:mm（比如 23 点补建
        # 09:30 的站会），直接标记已提醒——绝不能在创建瞬间把「到点提醒」
        # 补报出来（2026-11-12 实测：晚间补建白天时间的提醒，宠物立刻弹
        # 粘性卡并挂到第二天）。
        if item_date == reference.date().isoformat() and normalized <= reference.strftime("%H:%M"):
            item["last_shown"] = item_date
        with self._lock:
            self._custom.append(item)
            self._cache_items = []
            self._save_locked()
        return ReminderItem(
            id=str(item["id"]),
            kind="custom",
            kind_label="自定义",
            title=content,
            detail="定时提醒",
            time=normalized,
            view="settings",
        )

    def still_valid(self, reminder_ids: list[str], now: datetime | None = None) -> set[str]:
        """粘性「到点提醒」卡的时效自查：这些 id 里还有哪些今天仍然有效。

        粘性卡设计为点一下才消失，但提醒「过点即完成」——条目被删除、
        停用或跨天（date 不再是今天）后卡必须自动收起，不能把昨天的卡
        挂到今天（2026-11-13 用户实测）。返回仍有效的 id 集合，空集即
        表示该收卡了。
        """
        wanted = {str(i) for i in reminder_ids}
        if not wanted:
            return set()
        reference = now or datetime.now().astimezone()
        today = reference.date().isoformat()
        with self._lock:
            return {
                str(item["id"])
                for item in self._custom
                if str(item.get("id")) in wanted
                and item.get("enabled", True)
                and item.get("date") == today
            }

    def delete_custom(self, reminder_id: str) -> bool:
        with self._lock:
            before = len(self._custom)
            self._custom = [item for item in self._custom if item.get("id") != reminder_id]
            if len(self._custom) == before:
                return False
            self._cache_items = []
            self._save_locked()
            return True

    def due_custom(self, now: datetime | None = None) -> list[ReminderItem]:
        """到点且今天还没提醒过的自定义提醒；调用即标记为已提醒。"""
        reference = now or datetime.now().astimezone()
        today = reference.date().isoformat()
        current = reference.strftime("%H:%M")
        due: list[dict[str, object]] = []
        with self._lock:
            for item in self._custom:
                if not item.get("enabled", True):
                    continue
                if item.get("date") != today:
                    continue
                if str(item.get("time")) > current:
                    continue
                if item.get("last_shown") == today:
                    continue
                item["last_shown"] = today
                due.append(dict(item))
            if due:
                self._save_locked()
        return [
            ReminderItem(
                id=str(item["id"]),
                kind="custom",
                kind_label="自定义",
                title=str(item["text"]),
                detail="定时提醒",
                time=str(item["time"]),
                view="settings",
            )
            for item in due
        ]

    # ------------------------------------------------------------------ 持久化

    def _load(self) -> None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        raw = data.get("items")
        if not isinstance(raw, list):
            return
        for item in raw:
            if not isinstance(item, dict):
                continue
            if not item.get("id") or not item.get("text"):
                continue
            if _normalize_time(str(item.get("time"))) is None:
                continue
            self._custom.append(item)
        # 历史要保留供用户回查（用户要求），只裁剪到上限，不丢最近的记录。
        if len(self._custom) > _MAX_HISTORY:
            self._custom.sort(key=lambda item: str(item.get("date", "")))
            self._custom = self._custom[-_MAX_HISTORY:]

    def _save_locked(self) -> None:
        payload = {"items": self._custom}
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass