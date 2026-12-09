import { useCallback, useEffect, useMemo, useState } from "react";
import type { CSSProperties, ReactNode } from "react";
import {
  BellRing,
  CalendarDays,
  CalendarPlus,
  Check,
  CheckCircle2,
  Clock,
  Timer,
  Circle,
  Download,
  FileText,
  LoaderCircle,
  History,
  Paperclip,
  Pencil,
  Trash2,
  XCircle,
} from "lucide-react";

import { ConfirmDialog } from "../../components/ConfirmDialog";
import type {
  ReminderHistoryList,
  ReminderList,
  WorklogEntry,
  WorklogStatus,
  WorklogWeeklyReport,
} from "../../api/types";
import type { ReminderApi } from "../settings/ReminderPanel";

function defaultReminderTime(): string {
  const now = new Date();
  now.setMinutes(now.getMinutes() + 5);
  return `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
}

export interface WorklogApi {
  listWorklogs(date: string): Promise<{ date: string; items: WorklogEntry[] }>;
  listWorklogsMonth(
    month: string,
  ): Promise<{ month: string; items: WorklogEntry[] }>;
  createWorklog(entry: {
    entry_date: string;
    title: string;
    hours: number;
    start_time?: string | null;
    end_time?: string | null;
    status: WorklogStatus;
  }): Promise<WorklogEntry>;
  updateWorklog(
    entryId: string,
    patch: {
      title?: string;
      hours?: number;
      start_time?: string | null;
      end_time?: string | null;
      entry_date?: string;
      status?: WorklogStatus;
    },
  ): Promise<WorklogEntry>;
  deleteWorklog(entryId: string): Promise<void>;
  uploadWorklogAttachments(
    entryId: string,
    files: File[],
  ): Promise<{ attachments: Array<{ name: string; path: string }> }>;
  openWorklogAttachment(entryId: string, index: number): Promise<void>;
  getWorklogWeeklyReport(until?: string): Promise<WorklogWeeklyReport>;
  exportWorklogReport(format: "html" | "pdf", until?: string): Promise<void>;
}

const iso = (value: Date): string => {
  const year = value.getFullYear();
  const month = String(value.getMonth() + 1).padStart(2, "0");
  const day = String(value.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
};

const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"] as const;

const STATUS_META: Record<WorklogStatus, { label: string }> = {
  planned: { label: "新建" },
  in_progress: { label: "进行中" },
  done: { label: "完成" },
  cancelled: { label: "取消" },
};

const STATUS_ORDER = Object.keys(STATUS_META) as WorklogStatus[];

const CUSTOM_REMINDER_TIME = /^\d{2}:\d{2}$/;

function statusLabel(status: WorklogStatus): string {
  return STATUS_META[status].label;
}

function StatusGlyph({
  status,
  size = 16,
}: {
  status: WorklogStatus;
  size?: number;
}) {
  if (status === "planned")
    return <Circle aria-hidden="true" size={size} />;
  if (status === "in_progress")
    return <Timer aria-hidden="true" size={size} />;
  if (status === "done")
    return <CheckCircle2 aria-hidden="true" size={size} />;
  return <XCircle aria-hidden="true" size={size} />;
}

const STATUS_COLORS: Record<WorklogStatus, string> = {
  planned: "#8e8e93",
  in_progress: "#ff9f0a",
  done: "#34c759",
  cancelled: "#ff3b30",
};

function ReportCard({
  tone,
  icon,
  value,
  label,
}: {
  tone: string;
  icon: ReactNode;
  value: string;
  label: string;
}) {
  return (
    <div className={`report-card report-card-${tone}`}>
      <span className="report-card-icon">{icon}</span>
      <div className="report-card-text">
        <b>{value}</b>
        <span>{label}</span>
      </div>
    </div>
  );
}

function formatCreated(isoUtc: string): string {
  const d = new Date(isoUtc);
  if (Number.isNaN(d.getTime())) return "--";
  const today = iso(new Date());
  const entryDay = iso(d);
  const hm = `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  return entryDay === today ? hm : `${entryDay.slice(5)} ${hm}`;
}

function formatBytes(bytes: number): string {
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

export function WorkLogPage({
  api,
  reminderApi,
}: {
  api: WorklogApi;
  reminderApi?: ReminderApi;
}) {
  const today = useMemo(() => iso(new Date()), []);
  const tomorrow = useMemo(() => iso(new Date(Date.now() + 86_400_000)), []);
  const [selectedDate, setSelectedDate] = useState(today);
  const [entries, setEntries] = useState<WorklogEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [title, setTitle] = useState("");
  const [hours, setHours] = useState("");
  const [startTime, setStartTime] = useState("");
  const [endTime, setEndTime] = useState("");
  const [status, setStatus] = useState<WorklogStatus>("planned");
  const [adding, setAdding] = useState(false);
  const [statusMenuId, setStatusMenuId] = useState<string | null>(null);
  const [statusMenuStyle, setStatusMenuStyle] = useState<CSSProperties | null>(null);

  function toggleStatusMenu(entryId: string, event: React.MouseEvent<HTMLButtonElement>) {
    if (statusMenuId === entryId) {
      setStatusMenuId(null);
      return;
    }
    // 菜单用 fixed 定位贴着按钮弹：absolute 版会被条目卡/滚动容器的
    // overflow 裁掉——条目靠底部时「完成」一项直接看不见（用户截图）。
    // 按钮下方放不下就向上翻。
    const rect = event.currentTarget.getBoundingClientRect();
    const menuHeight = 132;
    const openUp =
      window.innerHeight - rect.bottom < menuHeight + 12 && rect.top > menuHeight + 12;
    setStatusMenuStyle(
      openUp
        ? {
            position: "fixed",
            left: rect.left,
            top: "auto",
            bottom: window.innerHeight - rect.top + 6,
          }
        : { position: "fixed", left: rect.left, top: rect.bottom + 6, bottom: "auto" },
    );
    setStatusMenuId(entryId);
  }
  const [todoCounts, setTodoCounts] = useState({ today: 0, tomorrow: 0 });
  const [view, setView] = useState<"list" | "calendar">("list");
  const [calMonth, setCalMonth] = useState(today.slice(0, 7));
  const [monthItems, setMonthItems] = useState<WorklogEntry[]>([]);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState<{ title: string; hours: string }>({
    title: "",
    hours: "",
  });
  const [pendingDelete, setPendingDelete] = useState<WorklogEntry | null>(null);
  const [report, setReport] = useState<WorklogWeeklyReport | null>(null);
  const [reportBusy, setReportBusy] = useState(false);
  // 定时提醒：归到工作日志页管理（当天 HH:mm，到点海豚晃头弹卡）
  const [reminders, setReminders] = useState<ReminderList | null>(null);
  const [reminderTime, setReminderTime] = useState(defaultReminderTime);
  const [reminderText, setReminderText] = useState("");
  const [reminderBusy, setReminderBusy] = useState(false);
  const [reminderNotice, setReminderNotice] = useState("");
  const customReminders = useMemo(
    () =>
      (reminders?.items ?? []).filter(
        (item) => item.kind === "custom" && CUSTOM_REMINDER_TIME.test(item.time),
      ),
    [reminders],
  );

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const page = await api.listWorklogs(selectedDate);
      setEntries(page.items);
      setError("");
    } catch {
      setError("工作记录暂时无法读取，请稍后重试。");
    } finally {
      setLoading(false);
    }
    try {
      const [todayPage, tomorrowPage] = await Promise.all([
        api.listWorklogs(today),
        api.listWorklogs(tomorrow),
      ]);
      const pendingCount = (items: WorklogEntry[]) =>
        items.filter(
          (item) => item.status === "planned" || item.status === "in_progress",
        ).length;
      setTodoCounts({
        today: pendingCount(todayPage.items),
        tomorrow: pendingCount(tomorrowPage.items),
      });
    } catch {
      // 角标是辅助信息，刷新失败不影响主列表
    }
  }, [api, selectedDate, today, tomorrow]);

  const loadMonth = useCallback(async () => {
    try {
      const page = await api.listWorklogsMonth(calMonth);
      setMonthItems(page.items);
    } catch {
      setError("日程数据暂时无法读取，请稍后重试。");
    }
  }, [api, calMonth]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (view === "calendar") {
      void loadMonth();
    }
  }, [view, loadMonth]);

  const loadReminders = useCallback(async () => {
    if (!reminderApi?.getReminders) return;
    try {
      setReminders(await reminderApi.getReminders());
    } catch {
      setReminders(null);
    }
  }, [reminderApi]);

  // 历史提醒：展开时才拉取，搜索去抖 300ms。
  const [historyOpen, setHistoryOpen] = useState(false);
  const [history, setHistory] = useState<ReminderHistoryList | null>(null);
  const [historyQuery, setHistoryQuery] = useState("");
  const [historyLoading, setHistoryLoading] = useState(false);

  const loadHistory = useCallback(
    async (query: string) => {
      if (!reminderApi?.getReminderHistory) return;
      setHistoryLoading(true);
      try {
        setHistory(await reminderApi.getReminderHistory(query, 100));
      } catch {
        setHistory(null);
      } finally {
        setHistoryLoading(false);
      }
    },
    [reminderApi],
  );

  useEffect(() => {
    if (!historyOpen) return;
    const timer = setTimeout(() => void loadHistory(historyQuery), 300);
    return () => clearTimeout(timer);
  }, [historyOpen, historyQuery, loadHistory]);

  useEffect(() => {
    void loadReminders();
  }, [loadReminders]);

  async function addReminder() {
    if (!reminderApi?.addReminder) return;
    const content = reminderText.trim();
    if (!content) return;
    setReminderBusy(true);
    setReminderNotice("");
    try {
      await reminderApi.addReminder({ time: reminderTime, text: content });
      setReminderText("");
      setReminderNotice(`已添加：${reminderTime} 会提醒你「${content}」`);
      await loadReminders();
    } catch {
      setReminderNotice("添加失败，请检查时间格式后再试。");
    } finally {
      setReminderBusy(false);
    }
  }

  async function removeReminder(id: string, label: string) {
    if (!reminderApi?.deleteReminder) return;
    setReminderBusy(true);
    setReminderNotice("");
    try {
      await reminderApi.deleteReminder(id);
      setReminderNotice(`已删除「${label}」`);
      await loadReminders();
    } catch {
      setReminderNotice("删除失败，请稍后重试。");
    } finally {
      setReminderBusy(false);
    }
  }

  async function addEntry() {
    if (!title.trim()) return;
    setAdding(true);
    try {
      await api.createWorklog({
        entry_date: selectedDate,
        title: title.trim(),
        hours: Number(hours) || 0,
        start_time: startTime || null,
        end_time: endTime || null,
        status,
      });
      setTitle("");
      setHours("");
      setStartTime("");
      setEndTime("");
      await load();
    } catch {
      setError("工作记录保存失败，请稍后重试。");
    } finally {
      setAdding(false);
    }
  }

  async function changeStatus(entryId: string, next: WorklogStatus) {
    try {
      await api.updateWorklog(entryId, { status: next });
      await load();
    } catch {
      setError("状态更新失败，请稍后重试。");
    }
  }

  function requestRemove(entry: WorklogEntry) {
    setPendingDelete(entry);
  }

  async function removeEntry(entry: WorklogEntry) {
    try {
      await api.deleteWorklog(entry.id);
      setPendingDelete((current) => (current?.id === entry.id ? null : current));
      await load();
    } catch {
      setError("删除失败，请稍后重试。");
    }
  }

  async function saveEdit(entryId: string) {
    try {
      await api.updateWorklog(entryId, {
        title: editDraft.title,
        hours: Number(editDraft.hours) || 0,
      });
      setEditingId(null);
      await load();
    } catch {
      setError("保存失败，请稍后重试。");
    }
  }

  function pickAndUpload(entryId: string) {
    const fileInput = document.createElement("input");
    fileInput.type = "file";
    fileInput.multiple = true;
    fileInput.onchange = async () => {
      const picked = Array.from(fileInput.files ?? []);
      if (picked.length === 0) return;
      try {
        await api.uploadWorklogAttachments(entryId, picked);
        await load();
      } catch {
        setError("附件上传失败，请稍后重试。");
      }
    };
    fileInput.click();
  }

  async function generateReport() {
    setReportBusy(true);
    try {
      setReport(await api.getWorklogWeeklyReport());
    } catch {
      setError("周报生成失败，请稍后重试。");
    } finally {
      setReportBusy(false);
    }
  }

  function downloadReport(format: "html" | "pdf") {
    void api.exportWorklogReport(format);
  }

  function shiftMonth(delta: number) {
    const [year, month] = calMonth.split("-").map(Number);
    const next = new Date(year, month - 1 + delta, 1);
    setCalMonth(
      `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, "0")}`,
    );
  }

  const eventsByDate = useMemo(() => {
    const map: Record<string, WorklogEntry[]> = {};
    for (const entry of monthItems) {
      (map[entry.entry_date] ??= []).push(entry);
    }
    return map;
  }, [monthItems]);

  const calendarCells = useMemo(() => {
    const [year, month] = calMonth.split("-").map(Number);
    const firstDay = new Date(year, month - 1, 1);
    const daysInMonth = new Date(year, month, 0).getDate();
    const leading = (firstDay.getDay() + 6) % 7; // 周一为第一列
    const cells: Array<string | null> = Array.from({ length: leading }, () => null);
    for (let day = 1; day <= daysInMonth; day += 1) {
      cells.push(`${calMonth}-${String(day).padStart(2, "0")}`);
    }
    while (cells.length % 7 !== 0) {
      cells.push(null);
    }
    return cells;
  }, [calMonth]);

  const selectedLabel =
    selectedDate === today ? "今天" : selectedDate === tomorrow ? "明天" : selectedDate;
  const weekdayLabel = WEEKDAYS[new Date(selectedDate.replace(/-/g, "/")).getDay()];
  const totalHours = entries.reduce((sum, entry) => sum + entry.hours, 0);

  return (
    <div className="page-stack">
      <header className="workspace-header">
        <div>
          <p className="eyebrow">工作日志</p>
          <h1>工作日志</h1>
        </div>
        <span className="status-pill">
          {selectedLabel} {entries.length} 条 · {totalHours.toFixed(1)} 小时
        </span>
      </header>

      {error && (
        <p className="inline-message error-message" role="alert">
          {error}
        </p>
      )}

      <section aria-label="日期选择" className="worklog-date-tabs">
        <button
          className="worklog-date-tab"
          data-active={selectedDate === today}
          onClick={() => setSelectedDate(today)}
          type="button"
        >
          <CalendarDays aria-hidden="true" size={15} /> 今天
          {todoCounts.today > 0 && (
            <span className="worklog-tab-badge">{todoCounts.today}</span>
          )}
        </button>
        <button
          className="worklog-date-tab"
          data-active={selectedDate === tomorrow}
          onClick={() => setSelectedDate(tomorrow)}
          type="button"
        >
          <CalendarPlus aria-hidden="true" size={15} /> 明天
          {todoCounts.tomorrow > 0 && (
            <span className="worklog-tab-badge">{todoCounts.tomorrow}</span>
          )}
        </button>
        <input
          aria-label="选择日期"
          className="worklog-date-input"
          type="date"
          value={selectedDate}
          onChange={(event) => setSelectedDate(event.target.value || today)}
        />
        <div className="worklog-view-switch" role="tablist">
          <button
            aria-label="列表视图"
            data-active={view === "list"}
            onClick={() => setView("list")}
            role="tab"
            type="button"
          >
            列表
          </button>
          <button
            aria-label="日程视图"
            data-active={view === "calendar"}
            onClick={() => setView("calendar")}
            role="tab"
            type="button"
          >
            日程
          </button>
        </div>
      </section>

      <section aria-label="快速录入" className="task-panel worklog-composer">
        <div className="worklog-composer-row">
          <label className="worklog-field worklog-field-grow">
            <span className="worklog-field-label">任务</span>
            <input
              className="worklog-title-input"
              placeholder="记录今天做的一件事…"
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") void addEntry();
              }}
            />
          </label>
          <label className="worklog-field">
            <span className="worklog-field-label">开始</span>
            <input
              className="worklog-time-input"
              type="time"
              value={startTime}
              onChange={(event) => setStartTime(event.target.value)}
            />
          </label>
          <span className="worklog-time-sep">–</span>
          <label className="worklog-field">
            <span className="worklog-field-label">完成</span>
            <input
              className="worklog-time-input"
              type="time"
              value={endTime}
              onChange={(event) => setEndTime(event.target.value)}
            />
          </label>
          <label className="worklog-field">
            <span className="worklog-field-label">工时 h</span>
            <input
              className="worklog-hours-input"
              inputMode="decimal"
              placeholder="0.0"
              value={hours}
              onChange={(event) => setHours(event.target.value)}
            />
          </label>
          <label className="worklog-field">
            <span className="worklog-field-label">状态</span>
            <select
              className="worklog-status-select"
              value={status}
              onChange={(event) => setStatus(event.target.value as WorklogStatus)}
            >
              {STATUS_ORDER.map((value) => (
                <option key={value} value={value}>
                  {STATUS_META[value].label}
                </option>
              ))}
            </select>
          </label>
          <button
            className="primary-button compact-button"
            disabled={adding || !title.trim()}
            onClick={() => void addEntry()}
            type="button"
          >
            {adding ? (
              <LoaderCircle aria-hidden="true" className="spin" size={15} />
            ) : (
              <CalendarPlus aria-hidden="true" size={15} />
            )}
            添加
          </button>
        </div>
        <p className="worklog-composer-hint">
          回车快速添加 · 工时单位为小时 · 状态可随时在列表里点击修改
        </p>
      </section>

      {view === "calendar" ? (
        <section aria-label="日程月历" className="task-panel worklog-calendar-panel">
          <div className="calendar-header">
            <div className="calendar-nav">
              <button
                aria-label="上个月"
                className="icon-button"
                onClick={() => shiftMonth(-1)}
                type="button"
              >
                ‹
              </button>
              <b>{calMonth.replace("-", " 年 ")} 月</b>
              <button
                aria-label="下个月"
                className="icon-button"
                onClick={() => shiftMonth(1)}
                type="button"
              >
                ›
              </button>
            </div>
            <button
              className="secondary-button compact-button"
              onClick={() => setCalMonth(today.slice(0, 7))}
              type="button"
            >
              本月
            </button>
          </div>
          <div className="calendar-grid">
            {["周一", "周二", "周三", "周四", "周五", "周六", "周日"].map((name) => (
              <div className="calendar-dow" key={name}>
                {name}
              </div>
            ))}
            {calendarCells.map((cell) => {
              if (cell === null) {
                return <div className="calendar-cell is-blank" key={`blank-${Math.random()}`} />;
              }
              const dayEvents = eventsByDate[cell] ?? [];
              const dayNumber = Number(cell.slice(8));
              return (
                <button
                  className={`calendar-cell${cell === today ? " is-today" : ""}`}
                  key={cell}
                  onClick={() => {
                    setSelectedDate(cell);
                    setView("list");
                  }}
                  title={`${cell} · ${dayEvents.length} 项任务，点击查看`}
                  type="button"
                >
                  <span className="calendar-daynum">
                    {cell === today ? "今天" : dayNumber}
                  </span>
                  <span className="calendar-events">
                    {dayEvents.slice(0, 3).map((entry) => (
                      <span
                        className={`calendar-event event-${entry.status}`}
                        key={entry.id}
                        title={entry.title}
                      >
                        {entry.title}
                      </span>
                    ))}
                    {dayEvents.length > 3 && (
                      <span className="calendar-more">还有 {dayEvents.length - 3} 项…</span>
                    )}
                  </span>
                </button>
              );
            })}
          </div>
        </section>
      ) : (
        <>
      <section aria-label="工作记录" className="task-panel">
        <div className="panel-heading">
          <h2>
            {selectedLabel} · {weekdayLabel}（{selectedDate}）
          </h2>
        </div>
        {loading ? (
          <div className="detail-empty">
            <LoaderCircle aria-hidden="true" className="spin" size={22} />
            <p>正在读取…</p>
          </div>
        ) : entries.length === 0 ? (
          <div className="detail-empty">
            <FileText aria-hidden="true" size={22} />
            <p>这一天还没有记录，在上方输入第一条吧。</p>
          </div>
        ) : (
          <div className="worklog-entry-list">
            {entries.map((entry) => (
              <article className="worklog-entry-row" data-status={entry.status} key={entry.id}>
                <div className="worklog-status-picker">
                  <button
                    aria-label={`状态：${statusLabel(entry.status)}，点击修改`}
                    className={`worklog-status-chip chip-${entry.status}`}
                    onClick={(event) => toggleStatusMenu(entry.id, event)}
                    title="点击修改状态"
                    type="button"
                  >
                    <StatusGlyph size={14} status={entry.status} />
                    {statusLabel(entry.status)}
                  </button>
                  {statusMenuId === entry.id && (
                    <>
                      <button
                        aria-label="关闭状态菜单"
                        className="worklog-menu-backdrop"
                        onClick={() => setStatusMenuId(null)}
                        type="button"
                      />
                      <div className="worklog-status-menu" role="menu" style={statusMenuStyle ?? undefined}>
                        {STATUS_ORDER.map((value) => (
                          <button
                            className={`worklog-status-option${
                              value === entry.status ? " is-current" : ""
                            }`}
                            key={value}
                            onClick={() => {
                              setStatusMenuId(null);
                              if (value !== entry.status) {
                                void changeStatus(entry.id, value);
                              }
                            }}
                            role="menuitem"
                            type="button"
                          >
                            <StatusGlyph size={14} status={value} />
                            {STATUS_META[value].label}
                            {value === entry.status && (
                              <Check aria-hidden="true" size={13} />
                            )}
                          </button>
                        ))}
                      </div>
                    </>
                  )}
                </div>
                <div className="worklog-entry-main">
                  {editingId === entry.id ? (
                    <div className="worklog-edit-row">
                      <input
                        aria-label="编辑任务内容"
                        value={editDraft.title}
                        onChange={(event) =>
                          setEditDraft((draft) => ({ ...draft, title: event.target.value }))
                        }
                        onKeyDown={(event) => {
                          if (event.key === "Enter") void saveEdit(entry.id);
                        }}
                      />
                      <input
                        aria-label="工时"
                        className="worklog-hours-input"
                        inputMode="decimal"
                        value={editDraft.hours}
                        onChange={(event) =>
                          setEditDraft((draft) => ({ ...draft, hours: event.target.value }))
                        }
                      />
                      <button
                        className="primary-button compact-button"
                        onClick={() => void saveEdit(entry.id)}
                        type="button"
                      >
                        保存
                      </button>
                      <button
                        className="secondary-button"
                        onClick={() => setEditingId(null)}
                        type="button"
                      >
                        取消
                      </button>
                    </div>
                  ) : (
                    <button
                      className="worklog-entry-title"
                      onClick={() => {
                        setEditingId(entry.id);
                        setEditDraft({ title: entry.title, hours: String(entry.hours) });
                      }}
                      title="点击编辑这条记录"
                      type="button"
                    >
                      {entry.title}
                    </button>
                  )}
                  <small>
                    {entry.start_time || entry.end_time
                      ? `${entry.start_time ?? "--:--"} – ${entry.end_time ?? "--:--"} · `
                      : ""}
                    {entry.hours} 小时 · {statusLabel(entry.status)} · 创建于{" "}
                    {formatCreated(entry.created_at)}
                  </small>
                  {entry.attachments.length > 0 && (
                    <div className="worklog-attachment-chips">
                      {entry.attachments.map((attachment, index) => (
                        <button
                          aria-label={`打开附件 ${attachment.name}`}
                          className="attachment-chip"
                          key={`${attachment.path}-${index}`}
                          onClick={() => void api.openWorklogAttachment(entry.id, index)}
                          title="点击打开附件"
                          type="button"
                        >
                          <Paperclip aria-hidden="true" size={12} />
                          {attachment.name}
                        </button>
                      ))}
                      <button
                        aria-label={`上传附件到 ${entry.title}`}
                        className="attachment-chip attachment-upload"
                        onClick={() => pickAndUpload(entry.id)}
                        type="button"
                      >
                        + 附件
                      </button>
                    </div>
                  )}
                </div>
                <div className="toolbar-actions">
                  <button
                    aria-label="上传附件"
                    className="icon-button"
                    onClick={() => pickAndUpload(entry.id)}
                    title="上传附件"
                    type="button"
                  >
                    <Paperclip aria-hidden="true" size={16} />
                  </button>
                  <button
                    aria-label={`编辑 ${entry.title}`}
                    className="icon-button"
                    onClick={() => {
                      setEditingId(entry.id);
                      setEditDraft({ title: entry.title, hours: String(entry.hours) });
                    }}
                    title="编辑"
                    type="button"
                  >
                    <Pencil aria-hidden="true" size={16} />
                  </button>
                  <button
                    aria-label={`删除 ${entry.title}`}
                    className="icon-button danger-button"
                    onClick={() => setPendingDelete(entry)}
                    title="删除"
                    type="button"
                  >
                    <Trash2 aria-hidden="true" size={16} />
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      {reminderApi?.addReminder && (
        <section aria-label="定时提醒" className="task-panel worklog-reminders">
          <div className="panel-heading">
            <div>
              <h2>
                <BellRing aria-hidden="true" size={17} /> 定时提醒
              </h2>
              <p>今天几点提醒你做什么；到点海豚会转身晃头弹出提醒卡片，过点后自动从待办里消失。</p>
            </div>
          </div>
          <div className="worklog-reminder-body">
            <div className="worklog-reminder-row">
              <input
                aria-label="提醒时间"
                className="worklog-time-input"
                disabled={reminderBusy}
                onChange={(event) => setReminderTime(event.target.value)}
                type="time"
                value={reminderTime}
              />
              <input
                aria-label="提醒内容"
                className="worklog-title-input"
                disabled={reminderBusy}
                maxLength={80}
                onChange={(event) => setReminderText(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    void addReminder();
                  }
                }}
                placeholder="例如：15:00 开会 / 17:30 交周报"
                type="text"
                value={reminderText}
              />
              <button
                className="primary-button compact-button"
                disabled={reminderBusy || !reminderText.trim()}
                onClick={() => void addReminder()}
                type="button"
              >
                <BellRing aria-hidden="true" size={15} /> 添加提醒
              </button>
            </div>
            {reminderNotice && (
              <p className="worklog-composer-hint" role="status">{reminderNotice}</p>
            )}
            {customReminders.length > 0 && (
              <ul className="worklog-reminder-list" aria-label="今天的定时提醒">
                {customReminders.map((item) => (
                  <li key={item.id}>
                    <time>{item.time}</time>
                    <span>{item.title}</span>
                    <button
                      aria-label={`删除提醒 ${item.time} ${item.title}`}
                      className="icon-button danger-button"
                      disabled={reminderBusy}
                      onClick={() => void removeReminder(item.id, `${item.time} ${item.title}`)}
                      title="删除这条提醒"
                      type="button"
                    >
                      <Trash2 aria-hidden="true" size={15} />
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {reminderApi?.getReminderHistory && (
              <div className="worklog-reminder-history">
                <button
                  aria-expanded={historyOpen}
                  className="text-button"
                  onClick={() => setHistoryOpen((open) => !open)}
                  type="button"
                >
                  <History aria-hidden="true" size={15} />
                  {historyOpen ? "收起历史提醒" : "历史提醒"}
                  {history?.count ? `（${history.count} 条）` : ""}
                </button>
                {historyOpen && (
                  <>
                    <input
                      aria-label="搜索历史提醒"
                      className="worklog-title-input"
                      onChange={(event) => setHistoryQuery(event.target.value)}
                      placeholder="搜内容关键字，例如：开会"
                      type="search"
                      value={historyQuery}
                    />
                    {historyLoading && !history ? (
                      <p className="worklog-composer-hint" role="status">正在读取历史提醒…</p>
                    ) : !history || history.items.length === 0 ? (
                      <p className="worklog-composer-hint">
                        {historyQuery
                          ? "没有匹配的历史提醒。"
                          : "还没有历史提醒；添加过的定时提醒过点后会记在这里。"}
                      </p>
                    ) : (
                      <ul className="worklog-reminder-list" aria-label="历史提醒">
                        {history.items.map((item) => (
                          <li key={item.id}>
                            <time>{item.date.slice(5)} {item.time}</time>
                            <span>{item.text}</span>
                            <small className={item.fired ? "reminder-fired" : "reminder-missed"}>
                              {item.fired ? "已提醒" : "未触发"}
                            </small>
                          </li>
                        ))}
                      </ul>
                    )}
                  </>
                )}
              </div>
            )}
          </div>
        </section>
      )}
        </>
      )}

      <section aria-label="本周周报" className="task-panel worklog-report">
        <div className="panel-heading">
          <div>
            <h2>本周周报（截至今天）</h2>
            <p>AI 汇总本周工作记录，可下载 HTML 或 PDF。</p>
          </div>
          <div className="toolbar-actions">
            <button
              className="primary-button compact-button"
              disabled={reportBusy}
              onClick={() => void generateReport()}
              type="button"
            >
              {reportBusy ? (
                <LoaderCircle aria-hidden="true" className="spin" size={15} />
              ) : (
                <FileText aria-hidden="true" size={15} />
              )}
              生成周报
            </button>
          </div>
        </div>
        {report && (
          <div className="worklog-report-body">
            <div className="report-cards">
              <ReportCard
                icon={<Clock aria-hidden="true" size={16} />}
                label="总工时（小时）"
                tone="blue"
                value={String(report.total_hours)}
              />
              <ReportCard
                icon={<Timer aria-hidden="true" size={16} />}
                label="日均工时（小时）"
                tone="teal"
                value={String(report.avg_hours)}
              />
              <ReportCard
                icon={<CheckCircle2 aria-hidden="true" size={16} />}
                label="已完成任务"
                tone="green"
                value={String(report.done_count)}
              />
              <ReportCard
                icon={<CalendarDays aria-hidden="true" size={16} />}
                label="进行中/待办"
                tone="orange"
                value={String(report.planned_count)}
              />
            </div>

            <div className="report-panel">
              <h3>每日工时</h3>
              <div className="report-chart">
                {(() => {
                  const maxDay = Math.max(...report.days.map((d) => d.hours), 0) || 1;
                  return report.days.map((day) => {
                    const dayDate = new Date(`${day.date}T00:00:00`);
                    const label = `周${"日一二三四五六"[dayDate.getDay()]}`;
                    const isBest = day.hours === maxDay && day.hours > 0;
                    return (
                      <div
                        className="report-chart-col"
                        key={day.date}
                        title={`${day.date} · ${day.hours} 小时${
                          day.tasks.length > 0 ? ` · ${day.tasks.length} 项任务` : ""
                        }`}
                      >
                        <span className="report-chart-val">
                          {day.hours > 0 ? day.hours : ""}
                        </span>
                        <i
                          className={`report-chart-bar${isBest ? " best" : ""}`}
                          style={{
                            height: `${Math.max(6, Math.round((day.hours / maxDay) * 110))}px`,
                          }}
                        />
                        <b>{label}</b>
                        <small>{day.date.slice(5)}</small>
                      </div>
                    );
                  });
                })()}
              </div>
            </div>

            <div className="report-panel">
              <h3>任务状态分布</h3>
              {(() => {
                const entries = (Object.keys(STATUS_COLORS) as WorklogStatus[])
                  .map((key) => [key, report.status_counts?.[key] ?? 0] as const)
                  .filter(([, count]) => count > 0);
                const total = entries.reduce((sum, [, count]) => sum + count, 0) || 1;
                if (entries.length === 0) {
                  return <p className="report-empty">本周暂无任务记录。</p>;
                }
                return (
                  <>
                    <div className="report-track">
                      {entries.map(([key, count]) => (
                        <i
                          key={key}
                          style={{
                            width: `${(count / total) * 100}%`,
                            background: STATUS_COLORS[key],
                          }}
                        />
                      ))}
                    </div>
                    <div className="report-legend">
                      {entries.map(([key, count]) => (
                        <span key={key}>
                          <i style={{ background: STATUS_COLORS[key] }} />
                          {statusLabel(key)}·{count}
                        </span>
                      ))}
                    </div>
                  </>
                );
              })()}
            </div>

            <div className="report-panel">
              <h3>工作概述</h3>
              <p className="report-overview">{report.overview || "（本周暂无概述）"}</p>
              {!report.model_available && (
                <p className="report-fallback">本地 AI 暂不可用，已生成统计版周报。</p>
              )}
            </div>

            {(report.highlights.length > 0 || report.suggestions.length > 0) && (
              <div className="report-panel report-panel-split">
                {report.highlights.length > 0 && (
                  <div>
                    <h3>工作亮点</h3>
                    <ul>
                      {report.highlights.map((highlight) => (
                        <li key={highlight}>
                          <span className="report-dot report-dot-green">
                            <Check aria-hidden="true" size={12} />
                          </span>
                          {highlight}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {report.suggestions.length > 0 && (
                  <div>
                    <h3>改进建议</h3>
                    <ul>
                      {report.suggestions.map((suggestion) => (
                        <li key={suggestion}>
                          <span className="report-dot report-dot-orange">!</span>
                          {suggestion}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}

            <div className="toolbar-actions report-actions">
              <button
                className="secondary-button"
                onClick={() => downloadReport("html")}
                type="button"
              >
                <Download aria-hidden="true" size={15} /> 下载 HTML
              </button>
              <button
                className="secondary-button"
                onClick={() => downloadReport("pdf")}
                type="button"
              >
                <Download aria-hidden="true" size={15} /> 下载 PDF
              </button>
            </div>
          </div>
        )}
      </section>

      {pendingDelete && (
        <ConfirmDialog
          title={`删除工作记录「${pendingDelete.title}」？`}
          message="将删除这条记录及其附件；已完成的分析不受影响。"
          onCancel={() => setPendingDelete(null)}
          onConfirm={() => {
            const entry = pendingDelete;
            setPendingDelete(null);
            void removeEntry(entry);
          }}
        />
      )}
    </div>
  );
}
