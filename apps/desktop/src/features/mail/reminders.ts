import type { MailTodoItem } from "../../api/types";

const STORAGE_PREFIX = "mkb.mail.notified.";

export interface DueReminder {
  todo: MailTodoItem;
  kind: "advance" | "due-today" | "overdue";
}

/**
 * Pick confirmed todos that deserve a toast right now.
 *
 * Reminder policy (spec §2.4): notify one day before the deadline and on the
 * day itself; overdue items keep reminding once per app day. Message bodies
 * never enter notifications — only the todo title is returned.
 */
export function pickDueReminders(
  todos: MailTodoItem[],
  now: Date,
  alreadyNotified: (todoId: string, key: string) => boolean,
): DueReminder[] {
  const reminders: DueReminder[] = [];
  for (const todo of todos) {
    if (todo.status !== "CONFIRMED" || !todo.due_at) continue;
    const due = new Date(todo.due_at);
    if (Number.isNaN(due.getTime())) continue;

    let reminder: DueReminder | null = null;
    let key = "";
    if (due < startOfDay(now) && !alreadyNotified(todo.id, `overdue-${dueDate(due)}`)) {
      reminder = { todo, kind: "overdue" };
      key = `overdue-${dueDate(due)}`;
    } else if (isSameDay(due, now) && !alreadyNotified(todo.id, `today-${dueDate(due)}`)) {
      reminder = { todo, kind: "due-today" };
      key = `today-${dueDate(due)}`;
    } else if (isSameDay(due, addDays(now, 1)) && !alreadyNotified(todo.id, `advance-${dueDate(due)}`)) {
      reminder = { todo, kind: "advance" };
      key = `advance-${dueDate(due)}`;
    }
    if (reminder && key) {
      reminders.push(reminder);
    }
  }
  return reminders;
}

export function reminderNotificationKey(reminder: DueReminder): string {
  const due = new Date(reminder.todo.due_at ?? "");
  return `${reminder.kind}-${dueDate(due)}`;
}

export function notifiedKey(todoId: string, key: string): string {
  return `${STORAGE_PREFIX}${todoId}.${key}`;
}

function startOfDay(date: Date): Date {
  const copy = new Date(date);
  copy.setHours(0, 0, 0, 0);
  return copy;
}

function addDays(date: Date, days: number): Date {
  const copy = new Date(date);
  copy.setDate(copy.getDate() + days);
  return copy;
}

function dueDate(date: Date): string {
  const year = date.getFullYear();
  const month = `${date.getMonth() + 1}`.padStart(2, "0");
  const day = `${date.getDate()}`.padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function isSameDay(left: Date, right: Date): boolean {
  return dueDate(left) === dueDate(right);
}
