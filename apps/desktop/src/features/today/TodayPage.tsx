import {
  ArrowRight,
  BellRing,
  CalendarDays,
  Check,
  CheckCircle2,
  Clock3,
  FileText,
  FolderOpen,
  HardDrive,
  Inbox,
  LoaderCircle,
  Mail,
  RefreshCw,
  Sparkles,
  Star,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import type {
  BriefingTodayItem,
  Favorite,
  LocalFileHit,
  MailOverview,
  MailTodoBuckets,
  MailTodoItem,
  MeetingAction,
  ReminderList,
  WorklogWeeklyReport,
} from "../../api/types";

export interface TodayApi {
  getMailOverview?(): Promise<MailOverview>;
  getMailTodoBuckets?(): Promise<MailTodoBuckets>;
  actMailTodo?(id: string, action: "confirm" | "complete" | "ignore" | "reopen"): Promise<MailTodoItem>;
  getBriefingToday?(): Promise<{ items: BriefingTodayItem[] }>;
  getWorklogWeeklyReport?(): Promise<WorklogWeeklyReport>;
  listFavorites?(query?: string, page?: number, pageSize?: number): Promise<{ items: Favorite[]; total: number }>;
  listRecentLocalFiles?(limit?: number): Promise<LocalFileHit[]>;
  openLocalFile?(path: string): Promise<void>;
  revealInExplorer?(path: string): Promise<void>;
  listMeetingActions?(limit?: number, pending?: boolean): Promise<MeetingAction[]>;
  toggleMeetingAction?(id: string, done: boolean): Promise<MeetingAction>;
  getReminders?(): Promise<ReminderList>;
}

interface TodaySnapshot {
  overview: MailOverview | null;
  todos: MailTodoBuckets | null;
  briefing: BriefingTodayItem[];
  weekly: WorklogWeeklyReport | null;
  favorites: Favorite[];
  recent: LocalFileHit[];
  meetingActions: MeetingAction[];
}

const EMPTY: TodaySnapshot = {
  overview: null,
  todos: null,
  briefing: [],
  weekly: null,
  favorites: [],
  recent: [],
  meetingActions: [],
};

function greeting(): string {
  const hour = new Date().getHours();
  if (hour < 6) return "夜深了";
  if (hour < 11) return "早上好";
  if (hour < 14) return "中午好";
  if (hour < 18) return "下午好";
  return "晚上好";
}

function dateText(): string {
  return new Intl.DateTimeFormat("zh-CN", {
    month: "long",
    day: "numeric",
    weekday: "long",
  }).format(new Date());
}

function formatDue(value: string | null): string {
  if (!value) return "未定时间";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const now = new Date();
  const sameDay = date.toDateString() === now.toDateString();
  return new Intl.DateTimeFormat("zh-CN", {
    month: sameDay ? undefined : "numeric",
    day: sameDay ? undefined : "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

function compactNumber(value: number): string {
  return value.toLocaleString("zh-CN");
}

export function TodayPage({
  api,
  onNavigate,
}: {
  api: TodayApi;
  onNavigate: (destination: "search" | "mail" | "meetings" | "tools" | "briefing" | "worklog" | "favorites" | "tasks" | "settings") => void;
}) {
  const [data, setData] = useState<TodaySnapshot>(EMPTY);
  const [reminders, setReminders] = useState<ReminderList | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [acting, setActing] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    const [overview, todos, briefing, weekly, favorites, recent, meetingActions, reminderList] =
      await Promise.allSettled([
        api.getMailOverview?.(),
        api.getMailTodoBuckets?.(),
        api.getBriefingToday?.(),
        api.getWorklogWeeklyReport?.(),
        api.listFavorites?.("", 1, 4),
        api.listRecentLocalFiles?.(6),
        api.listMeetingActions?.(20, true),
        api.getReminders?.(),
      ]);
    setData({
      overview: overview.status === "fulfilled" ? overview.value ?? null : null,
      todos: todos.status === "fulfilled" ? todos.value ?? null : null,
      briefing: briefing.status === "fulfilled" ? briefing.value?.items ?? [] : [],
      weekly: weekly.status === "fulfilled" ? weekly.value ?? null : null,
      favorites: favorites.status === "fulfilled" ? favorites.value?.items ?? [] : [],
      recent: recent.status === "fulfilled" ? recent.value ?? [] : [],
      meetingActions:
        meetingActions.status === "fulfilled" ? meetingActions.value ?? [] : [],
    });
    setReminders(
      reminderList.status === "fulfilled" ? reminderList.value ?? null : null,
    );
    setError(
      [overview, todos, meetingActions].some(
        (item) =>
          item.status === "rejected" &&
          (item.reason as { code?: string } | undefined)?.code !== "LICENSE_REQUIRED",
      )
        ? "部分数据暂时读不到，已显示能读到的内容。"
        : "",
    );
    setLoading(false);
  }, [api]);

  useEffect(() => {
    void load();
  }, [load]);

  const todayTasks: MailTodoItem[] = [
    ...(data.todos?.overdue ?? []),
    ...(data.todos?.today ?? []),
  ];
  const waiting = data.todos?.waiting ?? [];
  const needsReview = data.todos?.needs_review ?? [];
  const taskCount = todayTasks.length + data.meetingActions.length;
  const briefingItems = data.briefing.slice(0, 3);
  const digestThreads = data.weekly?.highlights ?? [];

  async function completeTodo(item: MailTodoItem) {
    if (!api.actMailTodo) return;
    setActing(item.id);
    try {
      await api.actMailTodo(item.id, "complete");
      await load();
    } finally {
      setActing(null);
    }
  }

  async function completeMeetingAction(action: MeetingAction) {
    if (!api.toggleMeetingAction) return;
    setActing(action.id);
    try {
      await api.toggleMeetingAction(action.id, true);
      await load();
    } finally {
      setActing(null);
    }
  }

  function openFile(file: LocalFileHit) {
    void api.openLocalFile?.(file.path);
  }

  return (
    <div className="page-stack today-page">
      <header className="workspace-header">
        <div>
          <p className="eyebrow">今天</p>
          <h1>今日总览</h1>
        </div>
        <div className="today-header-actions">
          <span className="status-pill">本地运行</span>
          <button
            aria-label="刷新今日总览"
            className="icon-button"
            disabled={loading}
            onClick={() => void load()}
            type="button"
          >
            <RefreshCw aria-hidden="true" className={loading ? "spin" : ""} size={17} />
          </button>
        </div>
      </header>

      {error && (
        <p className="inline-message error-message" role="status">
          {error}
        </p>
      )}

      <section className="today-hero">
        <div className="today-hero-copy">
          <p className="today-greeting">{greeting()}，这是 {dateText()}</p>
          <h2>
            {loading ? "正在整理今天的事情…" : taskCount > 0 ? `今天还有 ${taskCount} 件事` : "今天暂时没有紧急的事"}
          </h2>
          <p>
            {taskCount > 0
              ? `其中 ${todayTasks.length} 件来自邮件，${data.meetingActions.length} 件来自会议纪要。`
              : "可以搜一份文件、整理会议纪要，或者看看本周工作日志。"}
          </p>
          <div className="today-hero-actions">
            <button className="primary-button" onClick={() => onNavigate("mail")} type="button">
              <Inbox aria-hidden="true" size={16} /> 看待办
            </button>
            <button className="secondary-button" onClick={() => onNavigate("search")} type="button">
              <HardDrive aria-hidden="true" size={16} /> 搜本机文件
            </button>
            <button className="secondary-button" onClick={() => onNavigate("meetings")} type="button">
              <CalendarDays aria-hidden="true" size={16} /> 整理会议
            </button>
          </div>
        </div>
        <div className="today-hero-metrics" aria-label="今日概览">
          <div>
            <strong>{loading ? "—" : compactNumber(todayTasks.length)}</strong>
            <span>邮件待办</span>
          </div>
          <div>
            <strong>{loading ? "—" : compactNumber(data.meetingActions.length)}</strong>
            <span>会议待办</span>
          </div>
          <div>
            <strong>{loading ? "—" : compactNumber(waiting.length)}</strong>
            <span>等你回复</span>
          </div>
          <div>
            <strong>{loading ? "—" : compactNumber(data.overview?.pending_analysis ?? 0)}</strong>
            <span>待分析邮件</span>
          </div>
        </div>
      </section>

      <div className="today-grid">
        <section className="task-panel today-card today-card-wide" aria-labelledby="today-tasks-title">
          <div className="panel-heading">
            <div>
              <h2 id="today-tasks-title">今天要做</h2>
              <p>邮件和会议里明确需要你处理的事。</p>
            </div>
            <button className="text-button" onClick={() => onNavigate("tasks")} type="button">
              全部任务 <ArrowRight aria-hidden="true" size={14} />
            </button>
          </div>
          {loading ? (
            <div className="today-loading" role="status">
              <LoaderCircle aria-hidden="true" className="spin" size={18} /> 正在整理…
            </div>
          ) : todayTasks.length === 0 && data.meetingActions.length === 0 ? (
            <div className="today-empty">
              <CheckCircle2 aria-hidden="true" size={22} />
              <p>没有识别到今天到期的待办。你可以主动看看邮件，或整理一场会议。</p>
            </div>
          ) : (
            <ul className="today-task-list">
              {todayTasks.slice(0, 6).map((item) => (
                <li key={`mail-${item.id}`}>
                  <span className="today-task-source mail">
                    <Mail aria-hidden="true" size={14} /> 邮件
                  </span>
                  <button className="today-task-main" onClick={() => onNavigate("mail")} type="button">
                    <strong>{item.title}</strong>
                    <small>
                      {formatDue(item.due_at)}
                      {item.owner === "me" ? " · 需要你处理" : ""}
                    </small>
                  </button>
                  {api.actMailTodo && (
                    <button
                      aria-label={`完成 ${item.title}`}
                      className="icon-button today-complete"
                      disabled={acting === item.id}
                      onClick={() => void completeTodo(item)}
                      title="标记完成（只改 MKB 记录，不动原邮件）"
                      type="button"
                    >
                      <Check aria-hidden="true" size={16} />
                    </button>
                  )}
                </li>
              ))}
              {data.meetingActions.slice(0, 6).map((action) => (
                <li key={`meeting-${action.id}`}>
                  <span className="today-task-source meeting">
                    <CalendarDays aria-hidden="true" size={14} /> 会议
                  </span>
                  <button className="today-task-main" onClick={() => onNavigate("meetings")} type="button">
                    <strong>{action.title}</strong>
                    <small>
                      {action.owner || "未指定负责人"}
                      {action.due_text ? ` · ${action.due_text}` : ""}
                    </small>
                  </button>
                  {api.toggleMeetingAction && (
                    <button
                      aria-label={`完成 ${action.title}`}
                      className="icon-button today-complete"
                      disabled={acting === action.id}
                      onClick={() => void completeMeetingAction(action)}
                      title="标记完成"
                      type="button"
                    >
                      <Check aria-hidden="true" size={16} />
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>

        <div className="today-column">
          <section className="task-panel today-card" aria-labelledby="today-waiting-title">
            <div className="panel-heading">
              <div>
                <h2 id="today-waiting-title">等你回复</h2>
                <p>别人在等你的邮件。</p>
              </div>
            </div>
            {waiting.length === 0 ? (
              <div className="today-empty compact">
                <CheckCircle2 aria-hidden="true" size={20} />
                <p>暂时没有等你回复的邮件。</p>
              </div>
            ) : (
              <ul className="mini-task-list">
                {waiting.slice(0, 4).map((item) => (
                  <li key={item.id}>
                    <button onClick={() => onNavigate("mail")} type="button">
                      <strong>{item.title}</strong>
                      <small>{item.due_at ? formatDue(item.due_at) : "未定时间"}</small>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {needsReview.length > 0 && (
              <p className="today-footnote">还有 {needsReview.length} 封邮件需要你确认分类。</p>
            )}
          </section>

          <section className="task-panel today-card" aria-labelledby="today-reminder-title">
            <div className="panel-heading">
              <div>
                <h2 id="today-reminder-title">
                  <BellRing aria-hidden="true" size={17} /> 待办提醒
                </h2>
                <p>今天的工作日志、邮件待办和定时提醒。</p>
              </div>
              <button className="text-button" onClick={() => onNavigate("settings")} type="button">
                管理 <ArrowRight aria-hidden="true" size={14} />
              </button>
            </div>
            {!reminders || reminders.items.length === 0 ? (
              <div className="today-empty compact">
                <BellRing aria-hidden="true" size={20} />
                <p>今天还没有待办，海豚会照常送你每日一句。</p>
              </div>
            ) : (
              <ul className="mini-task-list reminder-today-list">
                {reminders.items.slice(0, 6).map((item) => (
                  <li key={`${item.kind}-${item.id}`}>
                    <button
                      onClick={() => {
                        if (item.view === "worklog") onNavigate("worklog");
                        else if (item.view === "settings") onNavigate("settings");
                        else onNavigate("mail");
                      }}
                      type="button"
                    >
                      <span className={`today-task-source ${item.kind}`}>{item.kind_label}</span>
                      <strong>{item.title}</strong>
                      <small>{item.time}</small>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {reminders && reminders.items.length > 6 && (
              <p className="today-footnote">还有 {reminders.items.length - 6} 条，托盘里能看到全部。</p>
            )}
          </section>

          <section className="task-panel today-card" aria-labelledby="today-recent-title">
            <div className="panel-heading">
              <div>
                <h2 id="today-recent-title">最近文件</h2>
                <p>本机索引里最近修改的文件。</p>
              </div>
              <button className="text-button" onClick={() => onNavigate("search")} type="button">
                去搜索 <ArrowRight aria-hidden="true" size={14} />
              </button>
            </div>
            {data.recent.length === 0 ? (
              <div className="today-empty compact">
                <HardDrive aria-hidden="true" size={20} />
                <p>索引还在建立，或还没有最近文件。</p>
              </div>
            ) : (
              <ul className="today-file-list">
                {data.recent.slice(0, 5).map((file) => (
                  <li key={file.path}>
                    <button onClick={() => openFile(file)} title={file.path} type="button">
                      <FolderOpen aria-hidden="true" size={15} />
                      <span>
                        <strong>{file.name}</strong>
                        <small>{file.parent_path}</small>
                      </span>
                    </button>
                    {api.revealInExplorer && (
                      <button
                        aria-label={`打开 ${file.name} 所在文件夹`}
                        className="text-button"
                        onClick={() => void api.revealInExplorer!(file.path)}
                        type="button"
                      >
                        浏览
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>

        <div className="today-column">
          <section className="task-panel today-card" aria-labelledby="today-ai-title">
            <div className="panel-heading">
              <div>
                <h2 id="today-ai-title">
                  <Sparkles aria-hidden="true" size={17} /> AI 已准备
                </h2>
                <p>周报、简报和会议纪要草稿。</p>
              </div>
            </div>
            <div className="today-ai-list">
              <button onClick={() => onNavigate("worklog")} type="button">
                <span className="today-ai-icon"><FileText aria-hidden="true" size={16} /></span>
                <span>
                  <strong>本周周报草稿</strong>
                  <small>
                    {data.weekly
                      ? `${data.weekly.done_count} 项完成 · ${data.weekly.total_hours.toFixed(1)} 小时`
                      : "还没有本周记录"}
                  </small>
                </span>
                <ArrowRight aria-hidden="true" size={15} />
              </button>
              <button onClick={() => onNavigate("briefing")} type="button">
                <span className="today-ai-icon"><Sparkles aria-hidden="true" size={16} /></span>
                <span>
                  <strong>今日简报</strong>
                  <small>
                    {briefingItems.length > 0
                      ? briefingItems[0].title
                      : "添加研究主题后，每天自动整理"}
                  </small>
                </span>
                <ArrowRight aria-hidden="true" size={15} />
              </button>
              <button onClick={() => onNavigate("meetings")} type="button">
                <span className="today-ai-icon"><CalendarDays aria-hidden="true" size={16} /></span>
                <span>
                  <strong>会议纪要</strong>
                  <small>{data.meetingActions.length > 0 ? "有待办等你确认" : "粘贴转写文本即可生成"}</small>
                </span>
                <ArrowRight aria-hidden="true" size={15} />
              </button>
              {digestThreads.length > 0 && (
                <button onClick={() => onNavigate("worklog")} type="button">
                  <span className="today-ai-icon"><Clock3 aria-hidden="true" size={16} /></span>
                  <span>
                    <strong>周报亮点</strong>
                    <small>{digestThreads[0]}</small>
                  </span>
                  <ArrowRight aria-hidden="true" size={15} />
                </button>
              )}
            </div>
          </section>

          <section className="task-panel today-card" aria-labelledby="today-favorites-title">
            <div className="panel-heading">
              <div>
                <h2 id="today-favorites-title">
                  <Star aria-hidden="true" size={16} /> 收藏
                </h2>
                <p>你标记的重要回答和原文。</p>
              </div>
              <button className="text-button" onClick={() => onNavigate("favorites")} type="button">
                全部 <ArrowRight aria-hidden="true" size={14} />
              </button>
            </div>
            {data.favorites.length === 0 ? (
              <div className="today-empty compact">
                <Star aria-hidden="true" size={20} />
                <p>还没有收藏。看到重要内容时点星标即可。</p>
              </div>
            ) : (
              <ul className="mini-task-list">
                {data.favorites.map((favorite) => (
                  <li key={favorite.id}>
                    <button onClick={() => onNavigate("favorites")} type="button">
                      <strong>{favorite.title}</strong>
                      <small>{favorite.kind === "answer" ? "回答" : "原文"}</small>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
