import {
  CalendarClock,
  CheckCircle2,
  Clock3,
  History,
  Inbox,
  Paperclip,
  LoaderCircle,
  Mail,
  MailPlus,
  RefreshCw,
  Trash2,
  TriangleAlert,
  Users,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Pagination } from "../../components/Pagination";
import { DialogBackdrop } from "../../components/DialogBackdrop";
import { ApiError } from "../../api/client";

import { notifyUser } from "../../notify";
import {
  notifiedKey,
  pickDueReminders,
  reminderNotificationKey,
} from "./reminders";
import type {
  MailAccount,
  MailSyncSettings,
  MailMessageDetail,
  MailMessageItem,
  MailMessagePage,
  MailOverview,
  MailReplyDraft,
  MailSyncSummary,
  MailTodoBuckets,
  MailTodoItem,
  MailWeeklyDigest,
  LocalFileHit,
  LocalFileSearchResult,
} from "../../api/types";

const reminderText: Record<"advance" | "due-today" | "overdue", string> = {
  advance: "明天到期",
  "due-today": "今天到期",
  overdue: "已逾期",
};

async function sendReminderToasts(buckets: MailTodoBuckets, accountNames: Map<string, string>) {
  const all = [
    ...buckets.overdue,
    ...buckets.today,
    ...buckets.next7,
    ...buckets.waiting,
  ];
  const reminders = pickDueReminders(all, new Date(), (todoId, key) =>
    localStorage.getItem(notifiedKey(todoId, key)) === "1",
  );
  for (const reminder of reminders) {
    const account = accountNames.get(reminder.todo.account_id) ?? "邮件账户";
    const delivered = await notifyUser(
      `【${reminderText[reminder.kind]}】${reminder.todo.title}`,
      `来自账户「${account}」的邮件待办`,
    );
    if (!delivered) continue;
    localStorage.setItem(
      notifiedKey(reminder.todo.id, reminderNotificationKey(reminder)),
      "1",
    );
  }
}

export interface MailApi {
  listMailAccounts(): Promise<MailAccount[]>;
  connectMailDirectory(displayName: string, directory: string): Promise<MailAccount>;
  connectMailImap(input: {
    displayName: string;
    address: string;
    host: string;
    password: string;
    port?: number;
  }): Promise<MailAccount>;
  removeMailAccount(id: string): Promise<void>;
  syncMailAccount(id: string): Promise<MailSyncSummary>;
  listMailMessages(page?: number, pageSize?: number): Promise<MailMessagePage>;
  getMailMessage(id: string): Promise<MailMessageDetail>;
  getMailTodoBuckets(): Promise<MailTodoBuckets>;
  actMailTodo(
    id: string,
    action: "confirm" | "complete" | "ignore" | "reopen",
  ): Promise<MailTodoItem>;
  getMailOverview(): Promise<MailOverview>;
  getLatestMailDigest(): Promise<MailWeeklyDigest | null>;
  generateMailDigest(): Promise<MailWeeklyDigest>;
  getMailSyncSettings?(): Promise<MailSyncSettings>;
  updateMailSyncSettings?(settings: MailSyncSettings): Promise<MailSyncSettings>;
  draftMailReply?(
    messageId: string,
    tone: "concise" | "friendly" | "formal",
    instruction?: string,
  ): Promise<MailReplyDraft>;
  searchLocalFiles?(query: string, limit?: number): Promise<LocalFileSearchResult>;
  openLocalFile?(path: string): Promise<void>;
  revealInExplorer?(path: string): Promise<void>;
}

type TabId = "overview" | "todos" | "messages" | "digest";

const tabs: { id: TabId; label: string }[] = [
  { id: "overview", label: "概览" },
  { id: "todos", label: "待办" },
  { id: "messages", label: "邮件" },
  { id: "digest", label: "周报" },
];

function formatBadge(count: number): string {
  return count > 99 ? "99+" : String(count);
}

const bucketLabels: { key: keyof MailTodoBuckets; label: string; hint: string }[] = [
  { key: "overdue", label: "已逾期", hint: "超过截止时间的已确认待办" },
  { key: "today", label: "今天到期", hint: "今天需要完成的待办" },
  { key: "next7", label: "未来七天", hint: "近期需要处理的待办" },
  { key: "waiting", label: "等待他人", hint: "对方负责、等待回复的事项" },
  { key: "needs_review", label: "待确认", hint: "助手发现的建议，等你确认" },
];

function formatDateTime(value: string | null): string {
  if (!value) return "无时间";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "无时间";
  return date.toLocaleString("zh-CN", { dateStyle: "medium", timeStyle: "short" });
}

// 后端只返回错误码（存进 last_sync_error），这里翻译成用户能行动的提示。
export function syncErrorText(code: string): string {
  if (code === "MAIL_AUTH_FAILED") return "邮箱服务器拒绝了登录，请改用授权码（客户端专用密码）重新连接。";
  if (code === "MAIL_CREDENTIALS_UNAVAILABLE") return "本机没有保存该邮箱的密码，请删除账户后重新连接。";
  if (code === "MAIL_CONNECT_FAILED") return "无法连接邮箱服务器，请检查网络或服务器地址。";
  return "上次同步失败，请重试。";
}

function syncErrorMessage(error: unknown): string {
  if (error instanceof ApiError) return syncErrorText(error.code);
  return "邮件同步失败，请检查网络或重新授权。";
}

export function MailPage({
  api,
  onPickDirectory,
}: {
  api: MailApi;
  onPickDirectory?: () => Promise<string | null>;
}) {
  const [tab, setTab] = useState<TabId>("overview");
  const [todoFocus, setTodoFocus] = useState<string | null>(null);
  const [todoHighlight, setTodoHighlight] = useState<string[]>([]);
  const [accounts, setAccounts] = useState<MailAccount[]>([]);
  const [overview, setOverview] = useState<MailOverview | null>(null);
  const [buckets, setBuckets] = useState<MailTodoBuckets | null>(null);
  const [messages, setMessages] = useState<MailMessageItem[]>([]);
  const [messageTotal, setMessageTotal] = useState(0);
  const [messagePage, setMessagePage] = useState(1);
  const [messageDetail, setMessageDetail] = useState<MailMessageDetail | null>(null);
  const [digest, setDigest] = useState<MailWeeklyDigest | null>(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [imapOpen, setImapOpen] = useState(false);
  const [syncSettings, setSyncSettings] = useState<MailSyncSettings | null>(null);
  const [syncSaving, setSyncSaving] = useState(false);
  const [pendingDeleteAccount, setPendingDeleteAccount] = useState<MailAccount | null>(null);

  function goTodos(focus: string, highlight: string[] = []) {
    setTodoHighlight(highlight);
    setTodoFocus(focus);
    setTab("todos");
  }

  const todosStackRef = useRef<HTMLDivElement | null>(null);
  const digestFocusRef = useRef<string | null>(null);
  const digestHighlightRef = useRef<string[]>([]);
  digestFocusRef.current = todoFocus;
  digestHighlightRef.current = todoHighlight;
  useEffect(() => {
    if (tab !== "todos") {
      return;
    }
    const focus = digestFocusRef.current;
    if (focus === null) {
      return;
    }
    setTodoFocus(null);
    const highlight = digestHighlightRef.current;
    requestAnimationFrame(() => {
      // 优先定位到具体那条待办（滚动居中更醒目），否则退回分组/顶部
      const item =
        highlight.length > 0
          ? document.querySelector<HTMLElement>(`[data-todo-id="${highlight[0]}"]`)
          : null;
      if (item) {
        item.scrollIntoView({ block: "center" });
        return;
      }
      const target =
        focus === ""
          ? todosStackRef.current
          : document.getElementById(`todo-section-${focus}`);
      target?.scrollIntoView({ block: "start" });
    });
  }, [tab]);

  useEffect(() => {
    api.getMailSyncSettings?.().then((settings) => setSyncSettings(settings)).catch(() => undefined);
  }, [api]);

  async function saveSyncSettings(next: MailSyncSettings) {
    setSyncSettings(next);
    if (!api.updateMailSyncSettings) return;
    setSyncSaving(true);
    try {
      setSyncSettings(await api.updateMailSyncSettings(next));
    } catch {
      setError("自动同步设置保存失败，请稍后重试。");
    } finally {
      setSyncSaving(false);
    }
  }

  // 标签角标：待办 = 需要我处理的三类；邮件 = 还没分析的排队数量。
  const todoBadge = buckets
    ? buckets.overdue.length + buckets.today.length + buckets.needs_review.length
    : 0;
  const mailBadge = overview?.pending_analysis ?? 0;
  const badgeFor: Partial<Record<TabId, number>> = {
    todos: todoBadge,
    messages: mailBadge,
  };

  const refresh = useCallback(async () => {
    try {
      const [accountList, overviewData, todoBuckets, messagePageResult] = await Promise.all([
        api.listMailAccounts(),
        api.getMailOverview(),
        api.getMailTodoBuckets(),
        api.listMailMessages(messagePage, 10),
      ]);
      setAccounts(accountList);
      setOverview(overviewData);
      setBuckets(todoBuckets);
      setMessages(messagePageResult.items);
      setMessageTotal(messagePageResult.total);
      setError("");
    } catch {
      setError("邮件数据暂时无法读取，请稍后重试。");
    }
  }, [api]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const accountNamesRef = useRef<Map<string, string>>(new Map());
  useEffect(() => {
    accountNamesRef.current = new Map(accounts.map((item) => [item.id, item.display_name]));
  }, [accounts]);

  useEffect(() => {
    let active = true;
    const check = async () => {
      if (!active) return;
      try {
        const buckets = await api.getMailTodoBuckets();
        if (active) await sendReminderToasts(buckets, accountNamesRef.current);
      } catch {
        // Reminders are best-effort; failures never disturb the page.
      }
    };
    void check();
    const timer = window.setInterval(() => void check(), 60_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [api, messagePage]);

  useEffect(() => {
    let active = true;
    if (!api.getLatestMailDigest) return () => undefined;
    api
      .getLatestMailDigest()
      .then((value) => {
        if (active) setDigest(value);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [api]);

  async function connectDirectory() {
    if (!onPickDirectory) return;
    setBusy("connecting");
    try {
      const directory = await onPickDirectory();
      if (!directory) return;
      await api.connectMailDirectory("本地邮件", directory);
      await refresh();
    } catch {
      setError("连接邮件文件夹失败。");
    } finally {
      setBusy("");
    }
  }

  async function sync(account: MailAccount) {
    setBusy(`sync-${account.id}`);
    try {
      await api.syncMailAccount(account.id);
      await refresh();
    } catch (error) {
      // 失败时后端已记录 last_sync_error，刷新账户行让具体原因可见。
      try {
        setAccounts(await api.listMailAccounts());
      } catch {
        // 列表刷新失败时保留旧数据，横幅里已有失败原因。
      }
      setError(syncErrorMessage(error));
    } finally {
      setBusy("");
    }
  }

  function requestRemove(account: MailAccount) {
    setPendingDeleteAccount(account);
  }

  async function remove(account: MailAccount) {
    setBusy(`remove-${account.id}`);
    try {
      await api.removeMailAccount(account.id);
      await refresh();
    } catch {
      setError("移除账户失败。");
    } finally {
      setBusy("");
    }
  }

  async function act(todo: MailTodoItem, action: "confirm" | "complete" | "ignore") {
    try {
      await api.actMailTodo(todo.id, action);
      await refresh();
    } catch {
      setError("待办操作失败，请稍后重试。");
    }
  }

  async function openMessage(message: MailMessageItem) {
    try {
      setMessageDetail(await api.getMailMessage(message.id));
    } catch {
      setError("邮件详情暂时无法打开。");
    }
  }

  async function generateDigest() {
    setBusy("digest");
    try {
      setDigest(await api.generateMailDigest());
    } catch {
      setError("周报生成失败，不影响邮件同步与待办。");
    } finally {
      setBusy("");
    }
  }

  return (
    <div className="page-stack">
      <header className="workspace-header">
        <div>
          <p className="eyebrow">本地邮件助手</p>
          <h1>邮件</h1>
        </div>
        <span className="status-pill">
          {accounts.length} 个账户 · {overview ? `${overview.messages} 封邮件` : "读取中"}
        </span>
      </header>

      {error && (
        <p className="inline-message error-message" role="alert">
          {error}
        </p>
      )}

      <section aria-label="邮件账户" className="task-panel">
        <div className="panel-heading">
          <div>
            <h2>邮箱账户</h2>
            <p>只读取邮件用于本机分析，不会发送、删除或修改服务器邮件。</p>
          </div>
          {syncSettings && api.updateMailSyncSettings && (
            <label className="mail-sync-config">
              <input
                checked={syncSettings.auto_sync_enabled}
                disabled={syncSaving}
                onChange={(event) =>
                  void saveSyncSettings({ ...syncSettings, auto_sync_enabled: event.target.checked })
                }
                type="checkbox"
              />
              自动同步
              <select
                disabled={syncSaving || !syncSettings.auto_sync_enabled}
                onChange={(event) =>
                  void saveSyncSettings({ ...syncSettings, interval_minutes: Number(event.target.value) })
                }
                value={syncSettings.interval_minutes}
              >
                <option value={1}>每 1 分钟</option>
                <option value={5}>每 5 分钟</option>
                <option value={15}>每 15 分钟</option>
                <option value={30}>每 30 分钟</option>
              </select>
            </label>
          )}
        </div>
        {pendingDeleteAccount && (
          <ConfirmDialog
            title={`移除邮箱账户「${pendingDeleteAccount.display_name}」？`}
            message="将删除本机的账户配置与同步记录；邮件服务器上的邮件不受影响。"
            confirmLabel="移除账户"
            onCancel={() => setPendingDeleteAccount(null)}
            onConfirm={() => {
              const account = pendingDeleteAccount;
              setPendingDeleteAccount(null);
              void remove(account);
            }}
          />
        )}
        <div className="mail-accounts">
          {accounts.length === 0 ? (
            <div className="mini-empty">
              <Inbox aria-hidden="true" size={22} />
              <p>还没有连接邮箱。可以导入本地 .eml 文件，或连接支持 IMAP 的邮箱。</p>
            </div>
          ) : (
            accounts.map((account) => (
              <article className="mail-account-row" key={account.id}>
                <span className="mode-icon" aria-hidden="true">
                  <Mail size={18} />
                </span>
                <div className="mail-account-main">
                  <strong>{account.display_name}</strong>
                  <small>
                    {account.kind === "imap"
                      ? `${account.address ?? ""} · ${account.server_host ?? ""}`
                      : "本地 .eml 文件夹"}
                    {account.last_sync_at ? ` · 上次同步 ${formatDateTime(account.last_sync_at)}` : ""}
                  </small>
                  {account.last_sync_error && (
                    <small className="mail-account-error">{syncErrorText(account.last_sync_error)}</small>
                  )}
                </div>
                <div className="toolbar-actions">
                  <button
                    className="secondary-button"
                    disabled={busy !== ""}
                    onClick={() => void sync(account)}
                    type="button"
                  >
                    {busy === `sync-${account.id}` ? (
                      <LoaderCircle aria-hidden="true" size={16} className="spin" />
                    ) : (
                      <RefreshCw aria-hidden="true" size={16} />
                    )}
                    同步
                  </button>
                  <button
                    aria-label={`移除账户 ${account.display_name}`}
                    className="icon-button danger-button"
                    disabled={busy !== ""}
                    onClick={() => requestRemove(account)}
                    type="button"
                  >
                    <Trash2 aria-hidden="true" size={16} />
                  </button>
                </div>
              </article>
            ))
          )}
          <div className="toolbar-actions mail-account-actions">
            <button
              className="secondary-button"
              disabled={busy !== "" || !onPickDirectory}
              onClick={() => void connectDirectory()}
              type="button"
            >
              <MailPlus aria-hidden="true" size={16} />
              导入 .eml 文件夹
            </button>
            <button
              className="secondary-button"
              disabled={busy !== ""}
              onClick={() => setImapOpen((open) => !open)}
              type="button"
            >
              <Mail aria-hidden="true" size={16} />
              连接 IMAP 邮箱
            </button>
          </div>
          {imapOpen && <ImapForm api={api} onConnected={async () => { setImapOpen(false); await refresh(); }} />}
        </div>
      </section>

      <div className="mail-tabs" role="tablist" aria-label="邮件功能区">
        {tabs.map((item) => (
          <button
            aria-selected={tab === item.id}
            className="mail-tab"
            data-active={tab === item.id}
            key={item.id}
            onClick={() => setTab(item.id)}
            role="tab"
            type="button"
          >
            {item.label}
            {typeof badgeFor[item.id] === "number" && badgeFor[item.id]! > 0 && (
              <span aria-label={`${badgeFor[item.id]} 项待处理`} className="tab-badge">
                {formatBadge(badgeFor[item.id]!)}
              </span>
            )}
          </button>
        ))}
      </div>

      {tab === "overview" && (
        <section aria-label="邮件概览" className="mail-overview">
          <div className="metric-grid">
            <MetricCard label="需要处理" value={overview ? overview.today + overview.overdue : 0} hint="今天与已逾期" />
            <MetricCard label="待确认建议" value={overview?.needs_review ?? 0} hint="等待你确认" />
            <MetricCard label="等待他人" value={overview?.waiting ?? 0} hint="对方负责" />
            <MetricCard label="待分析" value={overview?.pending_analysis ?? 0} hint="排队中的邮件" />
          </div>
          {(overview?.overdue ?? 0) > 0 && (
            <p className="inline-message error-message" role="status">
              有 {overview?.overdue} 项已逾期，建议优先处理。
            </p>
          )}
          {buckets && buckets.needs_review.length > 0 && (
            <TodoSection
              title="最需要关注"
              todos={buckets.needs_review.slice(0, 3)}
              onAct={act}
              onOpen={openMessage}
            />
          )}
        </section>
      )}

      {tab === "todos" && buckets && (
        <div className="page-stack" ref={todosStackRef}>
          {bucketLabels.map(({ key, label, hint }) => {
            const todos = buckets[key];
            if (todos.length === 0) return null;
            return (
              <TodoSection
                key={key}
                sectionId={`todo-section-${key}`}
                title={`${label} (${todos.length})`}
                hint={hint}
                todos={todos}
                onAct={act}
                onOpen={openMessage}
                highlightIds={todoHighlight}
              />
            );
          })}
          {buckets.done.length > 0 && (
            <section aria-label="已完成" className="task-panel" id="todo-section-done">
              <div className="panel-heading">
                <h2>已完成 ({buckets.done.length})</h2>
              </div>
              <div className="mail-todo-list">
                {buckets.done.map((todo) => (
                  <article className="mail-todo-row" data-done="true" key={todo.id}>
                    <CheckCircle2 aria-hidden="true" />
                    <button
                      className="mail-todo-open mail-todo-main"
                      onClick={() => void openMessage(todoMessage(todo))}
                      title="点击查看邮件原文与依据"
                      type="button"
                    >
                      <strong>{todo.title}</strong>
                      <small>完成于 {formatDateTime(todo.completed_at ?? todo.updated_at)}</small>
                    </button>
                  </article>
                ))}
              </div>
            </section>
          )}
        </div>
      )}

      {tab === "messages" && (
        <section aria-label="邮件列表" className="task-panel">
          <div className="panel-heading">
            <h2>邮件</h2>
            <p>点击邮件查看助手分析结果与依据。</p>
          </div>
          {messages.length === 0 ? (
            <div className="mini-empty">
              <Inbox aria-hidden="true" size={22} />
              <p>还没有邮件。同步账户或导入 .eml 文件后显示在这里。</p>
            </div>
          ) : (
            <div className="mail-message-list">
              {messages.map((message) => (
                <button
                  className="mail-message-row"
                  key={message.id}
                  onClick={() => void openMessage(message)}
                  type="button"
                >
                  <div className="mail-todo-main">
                    <strong>{message.subject || "(无主题)"}</strong>
                    <small>
                      {message.sender_display || message.sender_address || "未知发件人"} ·{" "}
                      {formatDateTime(message.sent_at)}
                    </small>
                  </div>
                  <span className="status-pill">{analysisStatusText(message.analysis_status)}</span>
                </button>
              ))}
            </div>
          )}
          <Pagination itemLabel="封邮件" page={messagePage} pageSize={10} total={messageTotal} onChange={setMessagePage} />
        </section>
      )}

      {tab === "digest" && (
        <section aria-label="每周邮件汇总" className="task-panel">
          <div className="detail-toolbar">
            <div>
              <h2>每周邮件汇总</h2>
              <p>
                {digest
                  ? `${digest.week_start} 至 ${digest.week_end}${digest.model_available ? "" : "（本机摘要暂不可用，显示确定性统计）"}`
                  : "还没有生成周报。"}
              </p>
            </div>
            <div className="toolbar-actions">
              <button
                className="primary-button"
                disabled={busy !== ""}
                onClick={() => void generateDigest()}
                type="button"
              >
                {busy === "digest" ? "生成中…" : "生成本周周报"}
              </button>
            </div>
          </div>
          {digest && (
            <div className="page-stack mail-digest">
              <div className="metric-grid">
                <MetricCard
                  hint={`较上周 ${digest.total_delta >= 0 ? "+" : ""}${digest.total_delta}`}
                  label="本周邮件"
                  onClick={() => setTab("messages")}
                  value={digest.stats.total}
                />
                <MetricCard
                  hint="识别出行动项"
                  label="需要行动"
                  onClick={() => goTodos("", digest.action_todo_ids ?? [])}
                  value={digest.stats.action_required}
                />
                <MetricCard
                  hint="本周完成待办"
                  label="已完成"
                  onClick={() => goTodos("done")}
                  value={digest.stats.completed}
                />
                <MetricCard
                  hint="等待他人"
                  label="等待回复"
                  onClick={() => goTodos("waiting")}
                  value={digest.stats.waiting}
                />
              </div>
              {digest.threads.length === 0 ? (
                <div className="mini-empty">
                  <CalendarClock aria-hidden="true" size={22} />
                  <p>上周没有邮件往来。</p>
                </div>
              ) : (
                <div className="mail-thread-list">
                  {digest.threads.map((thread) => (
                    <article className="mail-thread-card" key={thread.thread_key}>
                      <div className="mail-thread-head">
                        <strong>{thread.subject || "(无主题)"}</strong>
                        <small>
                          {thread.message_count} 封 · 最近 {formatDateTime(thread.latest_at)}
                        </small>
                      </div>
                      {thread.summary && <p className="mail-thread-summary">{thread.summary}</p>}
                      <small className="mail-thread-people">
                        <Users aria-hidden="true" size={14} /> {thread.participants.join("、") || "无参与者"}
                      </small>
                    </article>
                  ))}
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {messageDetail && (
        <MailMessageDialog api={api} detail={messageDetail} onClose={() => setMessageDetail(null)} />
      )}
    </div>
  );
}

function analysisStatusText(status: MailMessageItem["analysis_status"]): string {
  if (status === "PENDING") return "待分析";
  if (status === "ANALYZED") return "已分析";
  if (status === "NEEDS_MANUAL") return "需人工判断";
  return "已跳过";
}

function todoMessage(todo: MailTodoItem): MailMessageItem {
  return {
    id: todo.message_id,
    account_id: todo.account_id,
    thread_key: todo.thread_key,
    subject: todo.title,
    sender_address: "",
    sender_display: "",
    sent_at: null,
    paragraphs: [],
    analysis_status: "ANALYZED",
  };
}

// 常见邮箱的 IMAP 接入预设：点击自动填服务器并显示分步说明。
const MAIL_PROVIDER_GUIDES = [
  {
    id: "dingtalk",
    label: "钉钉邮箱",
    host: "imap.mxhichina.com",
    steps: [
      "登录网页版钉钉邮箱，进入「设置 → 邮箱绑定」，确认 IMAP/SMTP 服务已开启。",
      "若开启了安全登录，需在同页生成 16 位客户端专用密码（授权码）。",
      "服务器填 imap.mxhichina.com，端口使用默认的 993（SSL）。",
      "密码填授权码；未开启安全登录的账号直接填邮箱登录密码。",
    ],
  },
  {
    id: "qq",
    label: "QQ 邮箱",
    host: "imap.qq.com",
    steps: [
      "网页版 QQ 邮箱 →「设置 → 账号」。",
      "找到「POP3/IMAP/SMTP 服务」，开启「IMAP/SMTP 服务」。",
      "按提示用手机发送短信，获得 16 位授权码。",
      "服务器填 imap.qq.com，密码填授权码（不是 QQ 密码）。",
    ],
  },
  {
    id: "163",
    label: "163 邮箱",
    host: "imap.163.com",
    steps: [
      "网页版 163 邮箱 →「设置 → POP3/SMTP/IMAP」。",
      "开启「IMAP/SMTP 服务」，按提示获取授权码。",
      "服务器填 imap.163.com，密码填授权码。",
    ],
  },
  {
    id: "outlook",
    label: "Outlook",
    host: "outlook.office365.com",
    steps: [
      "服务器填 outlook.office365.com，密码填邮箱密码。",
      "若组织启用了现代验证，基本密码登录可能被拒绝，需联系管理员。",
    ],
  },
] as const;

function ImapForm({
  api,
  onConnected,
}: {
  api: MailApi;
  onConnected: () => Promise<void>;
}) {
  const [address, setAddress] = useState("");
  // 与默认选中的服务商保持一致，打开表单即是可用的服务器地址。
  const [host, setHost] = useState<string>(MAIL_PROVIDER_GUIDES[0].host);
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [guideId, setGuideId] = useState<string>(MAIL_PROVIDER_GUIDES[0].id);
  const guide = MAIL_PROVIDER_GUIDES.find((item) => item.id === guideId) ?? MAIL_PROVIDER_GUIDES[0];

  function pickProvider(id: string) {
    setGuideId(id);
    const preset = MAIL_PROVIDER_GUIDES.find((item) => item.id === id);
    if (preset) setHost(preset.host);
  }

  return (
    <form
      className="mail-imap-form"
      onSubmit={async (event) => {
        event.preventDefault();
        setBusy(true);
        try {
          await api.connectMailImap({
            displayName: address.split("@")[0] || "邮箱账户",
            address,
            host,
            password,
          });
          await onConnected();
        } catch (error) {
          // 连接接口现在会做真实登录校验，优先展示后端给出的具体原因。
          setError(
            error instanceof ApiError && error.message
              ? error.message
              : "连接失败，请检查服务器与应用密码。",
          );
        } finally {
          setBusy(false);
        }
      }}
    >
      <div className="mail-guide">
        <p className="mail-guide-title">接入步骤（点你的邮箱类型，服务器自动填好）</p>
        <div className="mail-guide-row" role="tablist" aria-label="邮箱服务商">
          {MAIL_PROVIDER_GUIDES.map((preset) => (
            <button
              aria-pressed={guideId === preset.id}
              className="history-chip"
              key={preset.id}
              onClick={() => pickProvider(preset.id)}
              type="button"
            >
              {preset.label}
            </button>
          ))}
        </div>
        <ol className="mail-guide-steps">
          {guide.steps.map((step) => <li key={step}>{step}</li>)}
        </ol>
      </div>
      <label>
        邮箱地址
        <input
          autoComplete="off"
          onChange={(event) => setAddress(event.target.value)}
          placeholder="you@example.com"
          required
          type="email"
          value={address}
        />
      </label>
      <label>
        服务器（IMAP）
        <input
          autoComplete="off"
          onChange={(event) => setHost(event.target.value)}
          placeholder="imap.example.com"
          required
          type="text"
          value={host}
        />
      </label>
      <label>
        应用密码
        <input
          autoComplete="off"
          onChange={(event) => setPassword(event.target.value)}
          placeholder="仅保存在 Windows 凭据管理器"
          required
          type="password"
          value={password}
        />
      </label>
      {error && (
        <p className="inline-message error-message" role="alert">
          {error}
        </p>
      )}
      <button className="primary-button" disabled={busy} type="submit">
        {busy ? "连接中…" : "连接"}
      </button>
    </form>
  );
}

function MetricCard({
  label,
  value,
  hint,
  onClick,
}: {
  label: string;
  value: number;
  hint: string;
  onClick?: () => void;
}) {
  const content = (
    <>
      <small>{label}</small>
      <strong>{value}</strong>
      <span>{hint}</span>
    </>
  );
  if (!onClick) {
    return (
      <article className="metric-card" aria-label={`${label} ${value}`}>
        {content}
      </article>
    );
  }
  return (
    <button
      aria-label={`${label} ${value}，点击查看`}
      className="metric-card metric-card-link"
      onClick={onClick}
      title="点击查看对应内容"
      type="button"
    >
      {content}
    </button>
  );
}

function TodoSection({
  title,
  hint,
  todos,
  onAct,
  onOpen,
  sectionId,
  highlightIds = [],
}: {
  title: string;
  hint?: string;
  todos: MailTodoItem[];
  onAct: (todo: MailTodoItem, action: "confirm" | "complete" | "ignore") => Promise<void>;
  onOpen: (message: MailMessageItem) => Promise<void>;
  sectionId?: string;
  highlightIds?: string[];
}) {
  // 每个分组独立分页（每页 10 条），操作只影响当前条目，不跳页。
  // 从周报「需要行动」跳入时，初始页直接落到被高亮条目所在页。
  const highlightIndex = todos.findIndex((todo) => highlightIds.includes(todo.id));
  const [page, setPage] = useState(
    highlightIndex >= 0 ? Math.floor(highlightIndex / TODO_PAGE_SIZE) + 1 : 1,
  );
  const pageCount = Math.max(1, Math.ceil(todos.length / TODO_PAGE_SIZE));
  const currentPage = Math.min(page, pageCount);
  const visible = todos.slice((currentPage - 1) * TODO_PAGE_SIZE, currentPage * TODO_PAGE_SIZE);
  return (
    <section aria-label={title} className="task-panel" id={sectionId}>
      <div className="panel-heading">
        <h2>{title}</h2>
        {hint && <p>{hint}</p>}
      </div>
      <div className="mail-todo-list">
        {visible.map((todo) => (
          <article
            className={`mail-todo-row${
              highlightIds.includes(todo.id) ? " is-highlighted" : ""
            }`}
            data-todo-id={todo.id}
            key={todo.id}
            data-priority={todo.priority}
          >
            <span className="mail-todo-icon" aria-hidden="true">
              {todo.status === "CONFIRMED" ? <CheckCircle2 size={18} /> : <Clock3 size={18} />}
            </span>
            <button
              className="mail-todo-open mail-todo-main"
              onClick={() => void onOpen(todoMessage(todo))}
              title="点击查看邮件原文与依据"
              type="button"
            >
              <strong>{todo.title}</strong>
              <small>
                {todo.due_at ? `截止 ${formatDateTime(todo.due_at)}` : "无明确截止时间"}
                {todo.owner === "other" ? " · 等待他人" : ""}
                {` · 依据 ${todo.evidence_ids.length} 处原文`}
              </small>
            </button>
            <div className="toolbar-actions">
              {todo.status === "SUGGESTED" && (
                <button className="secondary-button" onClick={() => void onAct(todo, "confirm")} type="button">
                  确认
                </button>
              )}
              {todo.status === "CONFIRMED" && (
                <button className="secondary-button" onClick={() => void onAct(todo, "complete")} type="button">
                  完成
                </button>
              )}
              {todo.status !== "DONE" && (
                <button className="text-button" onClick={() => void onAct(todo, "ignore")} type="button">
                  忽略
                </button>
              )}
            </div>
          </article>
        ))}
      </div>
      <Pagination
        itemLabel="项待办"
        onChange={setPage}
        page={currentPage}
        pageSize={TODO_PAGE_SIZE}
        total={todos.length}
      />
    </section>
  );
}

const TODO_PAGE_SIZE = 10;

// 把「----------发件人：…」这类引用历史从最新内容里拆出来，默认折叠展示。
export function splitQuoteHistory(paragraphs: string[]): {
  main: Array<{ text: string; index: number }>;
  history: Array<{ text: string; index: number }>;
} {
  const main: Array<{ text: string; index: number }> = [];
  const history: Array<{ text: string; index: number }> = [];
  let inHistory = false;
  paragraphs.forEach((paragraph, index) => {
    const isQuoteStart =
      /-{6,}/.test(paragraph) &&
      /发件人|收件人|主题|收件时间|发送时间|原始邮件|From:|Sent:|Subject:/i.test(paragraph);
    if (isQuoteStart) inHistory = true;
    if (!inHistory) {
      const text = paragraph.trim();
      if (text) main.push({ text, index });
      return;
    }
    // 引用历史：按「≥6 个连续减号」切块。用捕获分组保留分隔线，
    // 不能用前瞻切分——那会把一长串减号碎成一个个"-"。
    const chunks: string[] = [];
    let pendingDash = false;
    for (const part of paragraph.split(/(-{6,})/)) {
      const trimmed = part.trim();
      if (!trimmed) continue;
      if (/^-{6,}$/.test(trimmed)) {
        pendingDash = true;
        continue;
      }
      chunks.push((pendingDash ? "----------\n" : "") + trimmed);
      pendingDash = false;
    }
    if (chunks.length === 0 && pendingDash) chunks.push("----------");
    for (const text of chunks) history.push({ text, index });
  });
  // 整封邮件全是引用链时（常见于纯转发的回复），把第一段提出来当正文，避免正文空白。
  if (main.length === 0 && history.length > 0) {
    main.push(history.shift()!);
  }
  return { main, history };
}

function MailMessageDialog({
  api,
  detail,
  onClose,
}: {
  api: MailApi;
  detail: MailMessageDetail;
  onClose: () => void;
}) {
  const evidence = new Set(detail.analysis?.evidence_ids ?? []);
  const [attachHint, setAttachHint] = useState("");
  const [draft, setDraft] = useState<MailReplyDraft | null>(null);
  const [draftTone, setDraftTone] = useState<"concise" | "friendly" | "formal">("concise");
  const [draftInstruction, setDraftInstruction] = useState("");
  const [draftBusy, setDraftBusy] = useState(false);
  const [draftError, setDraftError] = useState("");
  const [draftCopied, setDraftCopied] = useState(false);
  const [relatedFiles, setRelatedFiles] = useState<LocalFileHit[]>([]);
  const [relatedLoading, setRelatedLoading] = useState(false);
  const attachments = detail.message.attachments ?? [];
  const { main, history } = useMemo(
    () => splitQuoteHistory(detail.message.paragraphs),
    [detail.message.paragraphs],
  );
  const [showHistory, setShowHistory] = useState(false);

  useEffect(() => {
    if (!api.searchLocalFiles) return;
    const term = (detail.message.subject || detail.message.sender_display || "").trim().slice(0, 60);
    if (!term) return;
    let active = true;
    setRelatedLoading(true);
    api
      .searchLocalFiles(term, 4)
      .then((page) => {
        if (active) setRelatedFiles(page.items);
      })
      .catch(() => {
        if (active) setRelatedFiles([]);
      })
      .finally(() => {
        if (active) setRelatedLoading(false);
      });
    return () => {
      active = false;
    };
  }, [api, detail.message.subject, detail.message.sender_display]);

  async function generateDraft() {
    if (!api.draftMailReply) return;
    setDraftBusy(true);
    setDraftError("");
    setDraftCopied(false);
    try {
      setDraft(await api.draftMailReply(detail.message.id, draftTone, draftInstruction));
    } catch {
      setDraftError("草稿生成失败，请稍后重试。");
    } finally {
      setDraftBusy(false);
    }
  }

  async function copyDraft() {
    if (!draft) return;
    try {
      await navigator.clipboard.writeText(`主题：${draft.subject}\n\n${draft.body}`);
      setDraftCopied(true);
      window.setTimeout(() => setDraftCopied(false), 2_000);
    } catch {
      setDraftError("复制失败，请手动选择文字复制。");
    }
  }

  const renderParagraph = (text: string, index: number) => {
    const evidenceId = `${detail.message.id}:paragraph-${index}`;
    return (
      <p data-evidence={evidence.has(evidenceId)} key={evidenceId}>
        {text}
      </p>
    );
  };
  return (
    <DialogBackdrop
      cardClassName="dialog-card mail-detail-card"
      label={`邮件详情 ${detail.message.subject}`}
      onClose={onClose}
    >
        <div className="detail-toolbar">
          <div>
            <h2>{detail.message.subject || "(无主题)"}</h2>
            <p>
              {detail.message.sender_display || detail.message.sender_address} ·{" "}
              {formatDateTime(detail.message.sent_at)}
            </p>
          </div>
          <button className="secondary-button" onClick={onClose} type="button">
            关闭
          </button>
        </div>
        {detail.analysis && (
          <div className="mail-analysis-card">
            <strong>助手分析</strong>
            <p>{detail.analysis.summary}</p>
            {detail.analysis.due_text && (
              <small>
                <CalendarClock aria-hidden="true" size={14} /> 原文时间表述：{detail.analysis.due_text}
                {detail.analysis.due_at ? `（${formatDateTime(detail.analysis.due_at)}）` : ""}
              </small>
            )}
            {detail.analysis.risks.length > 0 && (
              <small>
                <TriangleAlert aria-hidden="true" size={14} /> {detail.analysis.risks.join("；")}
              </small>
            )}
          </div>
        )}
        {attachments.length > 0 && (
          <div className="mail-attachments">
            <span className="mail-attachments-label">
              <Paperclip aria-hidden="true" size={14} />
              附件（{attachments.length}）
            </span>
            <div className="mail-attachments-list">
              {attachments.map((name) => (
                <button
                  className="attachment-chip"
                  key={name}
                  onClick={() => setAttachHint("附件保存在邮箱服务器上，请登录邮箱，在原邮件中下载查看。")}
                  title="点击了解如何获取附件"
                  type="button"
                >
                  <Paperclip aria-hidden="true" size={12} />
                  {name}
                </button>
              ))}
            </div>
            {attachHint && (
              <small className="attachment-hint" role="status">
                {attachHint}
              </small>
            )}
          </div>
        )}
        {(relatedLoading || relatedFiles.length > 0) && (
          <section className="mail-related-files" aria-label="相关本机文件">
            <span className="mail-attachments-label">
              <Paperclip aria-hidden="true" size={14} /> 相关本机文件
            </span>
            {relatedLoading ? (
              <small className="muted-text">正在按主题查找…</small>
            ) : (
              <div className="mail-related-list">
                {relatedFiles.map((file) => (
                  <div className="mail-related-row" key={file.path}>
                    <button
                      className="text-button"
                      onClick={() => void api.openLocalFile?.(file.path)}
                      title={file.path}
                      type="button"
                    >
                      {file.name}
                    </button>
                    <small>{file.parent_path}</small>
                    <button
                      aria-label={`打开 ${file.name} 所在文件夹`}
                      className="text-button"
                      onClick={() => void api.revealInExplorer?.(file.path)}
                      type="button"
                    >
                      文件夹
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>
        )}

        {api.draftMailReply && (
          <section className="mail-reply-draft" aria-labelledby="mail-draft-title">
            <div className="mail-reply-head">
              <div>
                <strong id="mail-draft-title">AI 回复草稿</strong>
                <small>只在本机生成，不会自动发送；发送前请核对。</small>
              </div>
              {draft && (
                <span className={`draft-model-tag${draft.model_available ? "" : " fallback"}`}>
                  {draft.model_available ? "模型生成" : "模板草稿"}
                </span>
              )}
            </div>
            <div className="mail-reply-controls">
              <label>
                语气
                <select
                  onChange={(event) =>
                    setDraftTone(event.target.value as "concise" | "friendly" | "formal")
                  }
                  value={draftTone}
                >
                  <option value="concise">简洁</option>
                  <option value="friendly">友好</option>
                  <option value="formal">正式</option>
                </select>
              </label>
              <label className="grow">
                补充要求（可选）
                <input
                  onChange={(event) => setDraftInstruction(event.target.value)}
                  placeholder="例如：告诉对方周五前给答复"
                  value={draftInstruction}
                />
              </label>
              <button
                className="secondary-button compact-button"
                disabled={draftBusy}
                onClick={() => void generateDraft()}
                type="button"
              >
                {draftBusy ? <LoaderCircle aria-hidden="true" className="spin" size={15} /> : null}
                {draftBusy ? "生成中…" : draft ? "重新生成" : "生成回复"}
              </button>
            </div>
            {draftError && (
              <p className="inline-message error-message" role="alert">
                {draftError}
              </p>
            )}
            {draft && (
              <div className="mail-draft-editor">
                <label>
                  主题
                  <input
                    onChange={(event) => setDraft({ ...draft, subject: event.target.value })}
                    value={draft.subject}
                  />
                </label>
                <label>
                  正文
                  <textarea
                    onChange={(event) => setDraft({ ...draft, body: event.target.value })}
                    rows={7}
                    value={draft.body}
                  />
                </label>
                <div className="mail-draft-actions">
                  <small>{draft.note}</small>
                  <button className="primary-button compact-button" onClick={() => void copyDraft()} type="button">
                    {draftCopied ? "已复制" : "复制草稿"}
                  </button>
                </div>
              </div>
            )}
          </section>
        )}

        <div className="mail-paragraphs">
          {main.map(({ text, index }) => renderParagraph(text, index))}
          {history.length > 0 && !showHistory && (
            <button
              className="quote-toggle"
              onClick={() => setShowHistory(true)}
              title="展开这封邮件里的往来引用记录"
              type="button"
            >
              <History aria-hidden="true" size={14} />
              展开引用历史（{history.length} 段）
            </button>
          )}
          {showHistory && history.map(({ text, index }) => renderParagraph(text, index))}
        </div>
    </DialogBackdrop>
  );
}
