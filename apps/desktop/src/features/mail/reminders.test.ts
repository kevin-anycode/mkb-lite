import { describe, expect, it } from "vitest";

import { notifiedKey, pickDueReminders, reminderNotificationKey } from "./reminders";
import type { MailTodoItem } from "../../api/types";

function todo(overrides: Partial<MailTodoItem>): MailTodoItem {
  return {
    id: "todo-1",
    account_id: "acc-1",
    thread_key: "t1",
    message_id: "m1",
    title: "确认报价",
    owner: "me",
    due_at: null,
    priority: "normal",
    confidence: 0.9,
    evidence_ids: [],
    status: "CONFIRMED",
    created_at: "2026-09-20T00:00:00Z",
    updated_at: "2026-09-20T00:00:00Z",
    completed_at: null,
    reminder_at: null,
    ...overrides,
  };
}

const NOW = new Date("2026-09-24T10:00:00");

describe("pickDueReminders", () => {
  it("reminds one day ahead, on the due day, and when overdue", () => {
    const none = pickDueReminders(
      [todo({ due_at: "2026-09-28T10:00:00" })],
      NOW,
      () => false,
    );
    expect(none).toHaveLength(0);

    const advance = pickDueReminders(
      [todo({ id: "a", due_at: "2026-09-25T18:00:00" })],
      NOW,
      () => false,
    );
    expect(advance.map((item) => item.kind)).toEqual(["advance"]);

    const today = pickDueReminders(
      [todo({ id: "b", due_at: "2026-09-24T23:00:00" })],
      NOW,
      () => false,
    );
    expect(today.map((item) => item.kind)).toEqual(["due-today"]);

    const overdue = pickDueReminders(
      [todo({ id: "c", due_at: "2026-09-23T09:00:00" })],
      NOW,
      () => false,
    );
    expect(overdue.map((item) => item.kind)).toEqual(["overdue"]);
  });

  it("skips non-confirmed todos and already notified reminders", () => {
    const suggested = pickDueReminders(
      [todo({ id: "s", status: "SUGGESTED", due_at: "2026-09-24T23:00:00" })],
      NOW,
      () => false,
    );
    expect(suggested).toHaveLength(0);

    const notified = pickDueReminders(
      [todo({ id: "b", due_at: "2026-09-24T23:00:00" })],
      NOW,
      (todoId, key) => todoId === "b" && key.startsWith("today-"),
    );
    expect(notified).toHaveLength(0);
  });

  it("exposes a stable storage key per reminder day", () => {
    const [reminder] = pickDueReminders(
      [todo({ due_at: "2026-09-25T18:00:00" })],
      NOW,
      () => false,
    );
    expect(reminder).toBeDefined();
    const key = reminderNotificationKey(reminder);
    expect(key).toBe("advance-2026-09-25");
    expect(notifiedKey("todo-1", key)).toBe("mkb.mail.notified.todo-1.advance-2026-09-25");
  });
});
