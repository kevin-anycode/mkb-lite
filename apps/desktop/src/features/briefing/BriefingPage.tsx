import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  CheckCircle2,
  Clock,
  LoaderCircle,
  Plus,
  Sparkles,
  Trash2,
} from "lucide-react";

import { ConfirmDialog } from "../../components/ConfirmDialog";
import { InfoHint } from "../../components/InfoHint";
import { Pagination } from "../../components/Pagination";
import type {
  BriefingReport,
  BriefingTodayItem,
  ResearchTopic,
} from "../../api/types";

export interface BriefingApi {
  createBriefingTopic(question: string, feedUrls?: string[]): Promise<ResearchTopic>;
  listBriefingTopics(): Promise<{ items: ResearchTopic[] }>;
  updateBriefingTopic(topicId: string, enabled: boolean): Promise<ResearchTopic>;
  deleteBriefingTopic(topicId: string): Promise<void>;
  runBriefingTopic(topicId: string): Promise<{ phase: string }>;
  getBriefingTopicStatus(topicId: string): Promise<{ phase: string; error: string }>;
  listBriefingReports(
    topicId?: string,
    page?: number,
    pageSize?: number,
  ): Promise<{ items: BriefingReport[]; total: number; page: number; page_size: number }>;
  getBriefingToday(): Promise<{ items: BriefingTodayItem[] }>;
}

const PHASE_TEXT: Record<string, string> = {
  collecting: "抓取资讯中…",
  filtering: "AI 筛选中…",
  generating: "生成报告中…",
  ready: "已完成",
  failed: "生成失败",
};

const TAG_TONES: Record<string, string> = {
  AI: "#5e5ce6",
  互联网: "#007aff",
  科技: "#0a84ff",
  商业: "#ff9500",
  数码: "#32ade6",
  关注: "#8e8e93",
  资讯: "#8e8e93",
};

function tagTone(tag: string): string {
  return TAG_TONES[tag] ?? "#8e8e93";
}

function formatTime(value: string | null): string {
  if (!value) return "从未生成";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "从未生成";
  return date.toLocaleString("zh-CN", { dateStyle: "short", timeStyle: "short" });
}

export function BriefingPage({ api }: { api: BriefingApi }) {
  const [topics, setTopics] = useState<ResearchTopic[]>([]);
  const [reports, setReports] = useState<BriefingReport[]>([]);
  const [question, setQuestion] = useState("");
  const [feedUrl, setFeedUrl] = useState("");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [pendingDelete, setPendingDelete] = useState<ResearchTopic | null>(null);
  // 报告分页：报告保留 90 天，主题一多单页放不下。
  const [reportPageNum, setReportPageNum] = useState(1);
  const [reportTotal, setReportTotal] = useState(0);
  const [reportPageSize, setReportPageSize] = useState(20);
  const pollRef = useRef<number | null>(null);

  const loadTopics = useCallback(async () => {
    const topicPage = await api.listBriefingTopics();
    setTopics(topicPage.items);
  }, [api]);

  const loadReports = useCallback(async (page: number) => {
    const reportPage = await api.listBriefingReports(undefined, page);
    // 删除等操作后当前页可能被清空：自动回退到上一页而不是停在空页。
    if (reportPage.items.length === 0 && reportPage.page > 1) {
      const previous = await api.listBriefingReports(undefined, reportPage.page - 1);
      setReports(previous.items);
      setReportTotal(previous.total);
      setReportPageSize(previous.page_size);
      setReportPageNum(previous.page);
      return;
    }
    setReports(reportPage.items);
    setReportTotal(reportPage.total);
    setReportPageSize(reportPage.page_size);
    setReportPageNum(reportPage.page);
  }, [api]);

  const load = useCallback(async () => {
    try {
      await Promise.all([loadTopics(), loadReports(reportPageNum)]);
      setError("");
    } catch {
      setError("每日简报暂时无法读取，请稍后重试。");
    }
  }, [loadTopics, loadReports, reportPageNum]);

  useEffect(() => {
    void load();
    return () => {
      if (pollRef.current !== null) {
        window.clearInterval(pollRef.current);
      }
    };
  }, [load]);

  async function addTopic() {
    if (!question.trim() || creating) return;
    setCreating(true);
    try {
      const feed = feedUrl.trim();
      await api.createBriefingTopic(question.trim(), feed ? [feed] : []);
      setQuestion("");
      setFeedUrl("");
      await load();
    } catch {
      setError("创建研究主题失败，请检查自定义 RSS 地址后重试。");
    } finally {
      setCreating(false);
    }
  }

  async function runTopic(topic: ResearchTopic) {
    try {
      await api.runBriefingTopic(topic.id);
    } catch {
      setError("该主题正在生成中，请稍候。");
      return;
    }
    // 轮询生成阶段，结束后刷新报告
    if (pollRef.current !== null) {
      window.clearInterval(pollRef.current);
    }
    pollRef.current = window.setInterval(async () => {
      try {
        const status = await api.getBriefingTopicStatus(topic.id);
        if (status.phase === "ready" || status.phase === "failed" || status.phase === "idle") {
          window.clearInterval(pollRef.current ?? 0);
          pollRef.current = null;
          // 新报告落在第 1 页（倒序最新在前），生成完跳回首页查看。
          setReportPageNum(1);
          await Promise.all([loadTopics(), loadReports(1)]);
        } else {
          setTopics((current) =>
            current.map((item) =>
              item.id === topic.id ? { ...item, phase: status.phase } : item,
            ),
          );
        }
      } catch {
        // 瞬时失败下一轮再试
      }
    }, 2500);
    await load();
  }

  async function toggleTopic(topic: ResearchTopic) {
    await api.updateBriefingTopic(topic.id, !topic.enabled);
    await load();
  }

  async function removeTopic(topic: ResearchTopic) {
    await api.deleteBriefingTopic(topic.id);
    if (expandedId && reports.some((r) => r.topic_id === topic.id)) {
      setExpandedId(null);
    }
    await load();
  }

  return (
    <div className="page-stack">
      <header className="workspace-header">
        <div>
          <p className="eyebrow">每日简报</p>
          <h1>每日简报</h1>
        </div>
        <span className="status-pill">
          {topics.filter((topic) => topic.enabled).length} 个研究进行中
        </span>
      </header>

      {error && (
        <p className="inline-message error-message" role="alert">
          {error}
        </p>
      )}

      <section aria-label="研究主题" className="task-panel briefing-topics">
        <div className="panel-heading">
          <div>
            <h2>我的研究</h2><InfoHint text="每个主题每天 08:00 自动生成简报；报告按天留存，可随时回看。" topic="briefing" />
            <p>
              输入一句话描述你想每天跟踪的内容，系统会自动收集相关资讯并生成简报
              （每天 08:00 自动生成，也可随时手动触发）。
            </p>
          </div>
        </div>
        <div className="briefing-add-row">
          <input
            aria-label="研究主题"
            className="briefing-add-input"
            maxLength={200}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") void addTopic();
            }}
            placeholder="例如：帮我收集每日大模型最新新闻 / 每日 Java 开发工程师的薪资水平"
            value={question}
          />
          <button
            className="primary-button compact-button"
            disabled={creating || !question.trim()}
            onClick={() => void addTopic()}
            type="button"
          >
            {creating ? (
              <LoaderCircle aria-hidden="true" className="spin" size={15} />
            ) : (
              <Plus aria-hidden="true" size={15} />
            )}
            添加研究
          </button>
        </div>
        <div className="briefing-feed-row">
          <input
            aria-label="自定义 RSS 源"
            className="briefing-feed-input"
            maxLength={500}
            onChange={(event) => setFeedUrl(event.target.value)}
            placeholder="可选：粘贴你常看的行业资讯网站网址，系统会自动识别更新源"
            value={feedUrl}
          />
        </div>
        {topics.length === 0 ? (
          <p className="briefing-empty">还没有研究主题，添加第一个试试。</p>
        ) : (
          <div className="briefing-topic-list">
            {topics.map((topic) => {
              const busy = topic.phase === "collecting" || topic.phase === "filtering" || topic.phase === "generating";
              return (
                <div className="briefing-topic-row" data-enabled={topic.enabled} key={topic.id}>
                  <div className="briefing-topic-main">
                    <strong>{topic.question}</strong>
                    <small>
                      <span className={`briefing-phase phase-${topic.phase}`}>
                        {busy ? PHASE_TEXT[topic.phase] : PHASE_TEXT[topic.phase] ?? topic.phase}
                      </span>
                      {" · "}上次生成 {formatTime(topic.last_run_at)}
                      {topic.phase_error && ` · ${topic.phase_error}`}
                    </small>
                    {topic.keywords.length > 0 && (
                      <span className="briefing-keywords">
                        {topic.keywords.map((keyword) => (
                          <i key={keyword}>{keyword}</i>
                        ))}
                      </span>
                    )}
                  </div>
                  <div className="toolbar-actions">
                    <label className="briefing-switch" title="启用/停用每日自动生成">
                      <input
                        checked={topic.enabled}
                        onChange={() => void toggleTopic(topic)}
                        type="checkbox"
                      />
                      <span>{topic.enabled ? "已启用" : "已停用"}</span>
                    </label>
                    <button
                      className="secondary-button"
                      disabled={busy}
                      onClick={() => void runTopic(topic)}
                      title="立即抓取并生成一份简报"
                      type="button"
                    >
                      {busy ? (
                        <LoaderCircle aria-hidden="true" className="spin" size={14} />
                      ) : (
                        <Sparkles aria-hidden="true" size={14} />
                      )}
                      {busy ? PHASE_TEXT[topic.phase] ?? "生成中…" : "立即生成"}
                    </button>
                    <button
                      aria-label={`删除 ${topic.question}`}
                      className="icon-button danger-button"
                      onClick={() => setPendingDelete(topic)}
                      title="删除"
                      type="button"
                    >
                      <Trash2 aria-hidden="true" size={16} />
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <section aria-label="简报报告" className="task-panel briefing-reports">
        <div className="panel-heading">
          <div>
            <h2>简报报告</h2>
            <p>点击报告展开全文，条目标题可跳转原文。</p>
          </div>
        </div>
        {reports.length === 0 ? (
          <p className="briefing-empty">还没有报告。添加研究主题后点击「立即生成」生成第一份。</p>
        ) : (
          <div className="briefing-report-list">
            {reports.map((report) => {
              const expanded = expandedId === report.id;
              return (
                <article className="briefing-report" key={report.id}>
                  <button
                    aria-expanded={expanded}
                    className="briefing-report-head"
                    onClick={() => setExpandedId(expanded ? null : report.id)}
                    type="button"
                  >
                    <span className="briefing-report-title">{report.title}</span>
                    <span className="briefing-report-meta">
                      {report.payload.items.length} 条资讯
                      {" · "}
                      {formatTime(report.created_at)}
                    </span>
                  </button>
                  {expanded && (
                    <div className="briefing-report-body">
                      {report.payload.items.length === 0 && (
                        <p className="briefing-empty">
                          本次未在内置源中找到与该主题强相关的内容；可在「我的研究」里为该主题
                          添加行业自定义 RSS 源提升覆盖。
                        </p>
                      )}
                      {report.overview && (
                        <p className="briefing-overview">
                          <Sparkles aria-hidden="true" size={14} /> {report.overview}
                        </p>
                      )}
                      <ul className="briefing-item-list">
                        {report.payload.items.map((item) => (
                          <li key={item.url}>
                            <span
                              className="briefing-item-tag"
                              style={{ background: `${tagTone(item.tag)}1a`, color: tagTone(item.tag) }}
                            >
                              {item.tag}
                            </span>
                            <div className="briefing-item-main">
                              <a
                                href={item.url}
                                rel="noreferrer"
                                target="_blank"
                                title="点击查看原文"
                              >
                                {item.title}
                                <ArrowUpRight aria-hidden="true" size={13} />
                              </a>
                              <p>{item.summary}</p>
                              <small>
                                {item.source} · {item.relevance > 0 ? `相关度 ${item.relevance}/10` : "精选"}
                              </small>
                            </div>
                          </li>
                        ))}
                      </ul>
                      <div className="briefing-report-foot">
                        <span>
                          <CheckCircle2 aria-hidden="true" size={13} />
                          抓取 {report.payload.fetched_count} 条 → 精选 {report.payload.selected_count} 条
                        </span>
                        {report.payload.degraded && (
                          <span className="briefing-degraded">
                            <Clock aria-hidden="true" size={13} />
                            本地 AI 暂不可用，已生成模板版简报
                          </span>
                        )}
                      </div>
                      {report.payload.errors.length > 0 && (
                        <p className="briefing-report-errors">{report.payload.errors.join("；")}</p>
                      )}
                    </div>
                  )}
                </article>
              );
            })}
          </div>
        )}
        <Pagination
          itemLabel="份报告"
          onChange={(page) => void loadReports(page).catch(() => setError("报告翻页失败，请重试。"))}
          page={reportPageNum}
          pageSize={reportPageSize}
          total={reportTotal}
        />
      </section>

      {pendingDelete && (
        <ConfirmDialog
          title={`删除研究「${pendingDelete.question}」？`}
          message="将删除该主题及其全部历史简报；外部原文不受影响。"
          onCancel={() => setPendingDelete(null)}
          onConfirm={() => {
            const topic = pendingDelete;
            setPendingDelete(null);
            void removeTopic(topic);
          }}
        />
      )}
    </div>
  );
}

export type { BriefingTodayItem };
