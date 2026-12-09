import {
  ArrowRight,
  BellRing,
  CheckCircle2,
  FileText,
  FolderOpen,
  HardDrive,
  LoaderCircle,
  RefreshCw,
  Sparkles,
  Star,
} from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import type {
  Favorite,
  LocalFileHit,
  ReminderList,
  WorklogWeeklyReport,
} from "../../api/types";

export interface TodayApi {
  getWorklogWeeklyReport?(): Promise<WorklogWeeklyReport>;
  listFavorites?(query?: string, page?: number, pageSize?: number): Promise<{ items: Favorite[]; total: number }>;
  listRecentLocalFiles?(limit?: number): Promise<LocalFileHit[]>;
  openLocalFile?(path: string): Promise<void>;
  revealInExplorer?(path: string): Promise<void>;
  getReminders?(): Promise<ReminderList>;
}

interface TodaySnapshot {
  weekly: WorklogWeeklyReport | null;
  favorites: Favorite[];
  recent: LocalFileHit[];
}

const EMPTY: TodaySnapshot = {
  weekly: null,
  favorites: [],
  recent: [],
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

function compactNumber(value: number): string {
  return value.toLocaleString("zh-CN");
}

export function TodayPage({
  api,
  onNavigate,
}: {
  api: TodayApi;
  onNavigate: (destination: "search" | "ask" | "libraries" | "worklog" | "favorites" | "tasks" | "tools" | "settings") => void;
}) {
  const [data, setData] = useState<TodaySnapshot>(EMPTY);
  const [reminders, setReminders] = useState<ReminderList | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    const [weekly, favorites, recent, reminderList] = await Promise.allSettled([
      api.getWorklogWeeklyReport?.(),
      api.listFavorites?.("", 1, 4),
      api.listRecentLocalFiles?.(6),
      api.getReminders?.(),
    ]);
    setData({
      weekly: weekly.status === "fulfilled" ? weekly.value ?? null : null,
      favorites: favorites.status === "fulfilled" ? favorites.value?.items ?? [] : [],
      recent: recent.status === "fulfilled" ? recent.value ?? [] : [],
    });
    setReminders(reminderList.status === "fulfilled" ? reminderList.value ?? null : null);
    setError(
      [weekly, favorites].some((item) => item.status === "rejected")
        ? "部分数据暂时读不到，已显示能读到的内容。"
        : "",
    );
    setLoading(false);
  }, [api]);

  useEffect(() => {
    void load();
  }, [load]);

  const reminderItems = (reminders?.items ?? []).filter(
    (item) => item.kind === "worklog" || item.kind === "custom",
  );
  const customReminders = reminderItems.filter((item) => item.kind === "custom").length;
  const pendingWorklogs = reminders?.pending_worklogs ?? 0;
  const openReminder = (view: string) => {
    if (view === "worklog") onNavigate("worklog");
    else onNavigate("settings");
  };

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
            {loading
              ? "正在整理今天的事情…"
              : reminderItems.length > 0
                ? `今天还有 ${reminderItems.length} 条提醒`
                : "今天暂时没有紧急的事"}
          </h2>
          <p>
            {reminderItems.length > 0
              ? `其中 ${pendingWorklogs} 件工作日志待办、${customReminders} 个定时提醒。`
              : "可以搜一份文件、问一句话，或者记一条工作日志。"}
          </p>
          <div className="today-hero-actions">
            <button className="primary-button" onClick={() => onNavigate("search")} type="button">
              <HardDrive aria-hidden="true" size={16} /> 搜本机文件
            </button>
            <button className="secondary-button" onClick={() => onNavigate("ask")} type="button">
              <Sparkles aria-hidden="true" size={16} /> 问资料
            </button>
            <button className="secondary-button" onClick={() => onNavigate("worklog")} type="button">
              <FileText aria-hidden="true" size={16} /> 写工作日志
            </button>
          </div>
        </div>
        <div className="today-hero-metrics" aria-label="今日概览">
          <div>
            <strong>{loading ? "—" : compactNumber(pendingWorklogs)}</strong>
            <span>工作待办</span>
          </div>
          <div>
            <strong>{loading ? "—" : compactNumber(customReminders)}</strong>
            <span>定时提醒</span>
          </div>
          <div>
            <strong>{loading ? "—" : compactNumber(data.favorites.length)}</strong>
            <span>收藏</span>
          </div>
          <div>
            <strong>{loading ? "—" : compactNumber(data.recent.length)}</strong>
            <span>最近文件</span>
          </div>
        </div>
      </section>

      <div className="today-grid">
        <section className="task-panel today-card today-card-wide" aria-labelledby="today-reminder-title">
          <div className="panel-heading">
            <div>
              <h2 id="today-reminder-title">
                <BellRing aria-hidden="true" size={17} /> 待办提醒
              </h2>
              <p>今天的工作日志待办和定时提醒。</p>
            </div>
            <button className="text-button" onClick={() => onNavigate("worklog")} type="button">
              全部任务 <ArrowRight aria-hidden="true" size={14} />
            </button>
          </div>
          {loading ? (
            <div className="today-loading" role="status">
              <LoaderCircle aria-hidden="true" className="spin" size={18} /> 正在整理…
            </div>
          ) : reminderItems.length === 0 ? (
            <div className="today-empty">
              <CheckCircle2 aria-hidden="true" size={22} />
              <p>今天没有待办。去工作日志里记一条，或到设置里加个定时提醒。</p>
            </div>
          ) : (
            <ul className="today-task-list">
              {reminderItems.slice(0, 6).map((item) => (
                <li key={`${item.kind}-${item.id}`}>
                  <span className={`today-task-source ${item.kind}`}>{item.kind_label}</span>
                  <button
                    className="today-task-main"
                    onClick={() => openReminder(item.view)}
                    type="button"
                  >
                    <strong>{item.title}</strong>
                    <small>{item.detail || item.time}</small>
                  </button>
                  <span className="today-task-time">{item.time}</span>
                </li>
              ))}
            </ul>
          )}
        </section>

        <div className="today-column">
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

        <div className="today-column">
          <section className="task-panel today-card" aria-labelledby="today-ai-title">
            <div className="panel-heading">
              <div>
                <h2 id="today-ai-title">
                  <Sparkles aria-hidden="true" size={17} /> AI 已准备
                </h2>
                <p>基于你导入的资料回答与整理。</p>
              </div>
            </div>
            <div className="today-ai-list">
              <button onClick={() => onNavigate("ask")} type="button">
                <span className="today-ai-icon"><Sparkles aria-hidden="true" size={16} /></span>
                <span>
                  <strong>问资料</strong>
                  <small>带引用出处的回答</small>
                </span>
                <ArrowRight aria-hidden="true" size={15} />
              </button>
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
              <button onClick={() => onNavigate("libraries")} type="button">
                <span className="today-ai-icon"><FolderOpen aria-hidden="true" size={16} /></span>
                <span>
                  <strong>文件库</strong>
                  <small>导入文档后再提问</small>
                </span>
                <ArrowRight aria-hidden="true" size={15} />
              </button>
              <button onClick={() => onNavigate("tools")} type="button">
                <span className="today-ai-icon"><HardDrive aria-hidden="true" size={16} /></span>
                <span>
                  <strong>文件工具箱</strong>
                  <small>批量重命名、格式转换</small>
                </span>
                <ArrowRight aria-hidden="true" size={15} />
              </button>
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}
