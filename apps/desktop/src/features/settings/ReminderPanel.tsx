import { BellRing, Plus, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import type { ReminderHistoryList, ReminderItem, ReminderList } from "../../api/types";

export interface ReminderApi {
  getReminders?(): Promise<ReminderList>;
  addReminder?(input: { time: string; text: string }): Promise<ReminderItem>;
  deleteReminder?(id: string): Promise<void>;
  getReminderHistory?(query?: string, limit?: number): Promise<ReminderHistoryList>;
}

function defaultTime(): string {
  const now = new Date();
  now.setMinutes(now.getMinutes() + 5);
  return `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
}

/** 设置页里的待办提醒：今天的工作日志 + 邮件待办自动汇总，另可加一条定时提醒。 */
export function ReminderPanel({ api }: { api: ReminderApi }) {
  const [list, setList] = useState<ReminderList | null>(null);
  const [time, setTime] = useState(defaultTime);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    if (!api.getReminders) return;
    try {
      setList(await api.getReminders());
    } catch {
      setList(null);
    }
  }, [api]);

  useEffect(() => {
    void load();
  }, [load]);

  async function add() {
    if (!api.addReminder) return;
    const content = text.trim();
    if (!content) {
      setError("先写一句提醒内容，例如「15:00 开会」。");
      return;
    }
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api.addReminder({ time, text: content });
      setText("");
      setNotice(`已添加：${time} 提醒你「${content}」。到点桌面宠物会转身晃头，并弹出这条提醒。`);
      await load();
    } catch (addError) {
      setError(
        addError instanceof Error && addError.message
          ? addError.message
          : "添加失败，请检查时间格式后再试。",
      );
    } finally {
      setBusy(false);
    }
  }

  async function remove(item: ReminderItem) {
    if (!api.deleteReminder) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api.deleteReminder(item.id);
      setNotice(`已删除「${item.time} ${item.title}」。`);
      await load();
    } catch {
      setError("删除失败，请稍后重试。");
    } finally {
      setBusy(false);
    }
  }

  if (!api.getReminders && !api.addReminder) return null;

  const items = list?.items ?? [];
  const custom = items.filter((item) => item.kind === "custom");
  const worklogCount = items.filter((item) => item.kind === "worklog").length;
  const mailCount = items.filter((item) => item.kind === "mail").length;

  return <section className="settings-section" aria-label="待办提醒">
    <div className="settings-heading"><BellRing aria-hidden="true" /><div>
      <h2>待办提醒</h2>
      <p>今天的工作日志和邮件待办会自动出现在托盘与桌面宠物头顶：有待办时托盘图标闪烁，鼠标放上去能看到列表；宠物跳跃时也会改成显示待办卡，点某一条直接打开对应页面。也可以在这里加一条到点提醒。</p>
    </div></div>
    {error && <p className="inline-message error-message" role="alert">{error}</p>}
    {notice && <p className="inline-message success-message" role="status">{notice}</p>}
    <div className="reminder-summary" aria-label="当前提醒">
      <span><strong>{items.length}</strong> 条待办</span>
      <small>工作日志 {worklogCount} · 邮件 {mailCount} · 定时 {custom.length}</small>
    </div>
    <fieldset className="setting-field reminder-form">
      <legend>新增定时提醒</legend>
      <div className="reminder-form-row">
        <input
          aria-label="提醒时间"
          disabled={busy}
          onChange={(event) => setTime(event.target.value)}
          type="time"
          value={time}
        />
        <input
          aria-label="提醒内容"
          disabled={busy}
          maxLength={80}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              void add();
            }
          }}
          placeholder="例如：开会 / 回复客户邮件 / 交周报"
          type="text"
          value={text}
        />
        <button
          className="secondary-button compact-button"
          disabled={busy || !text.trim()}
          onClick={() => void add()}
          type="button"
        >
          <Plus aria-hidden="true" size={15} /> 添加提醒
        </button>
      </div>
      <p className="setting-note">只在今天生效，到点提醒一次；过点后自动从待办列表消失，无需手动删除。</p>
    </fieldset>
    {custom.length > 0 && (
      <ul className="reminder-list" aria-label="今天的定时提醒">
        {custom.map((item) => (
          <li key={item.id}>
            <time>{item.time}</time>
            <span>{item.title}</span>
            <button
              aria-label={`删除 ${item.time} 的提醒 ${item.title}`}
              className="icon-button reminder-delete"
              disabled={busy}
              onClick={() => void remove(item)}
              title="删除这条提醒"
              type="button"
            >
              <Trash2 aria-hidden="true" size={15} />
            </button>
          </li>
        ))}
      </ul>
    )}
  </section>;
}
