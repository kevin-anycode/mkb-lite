import { Bot, FolderOpen, MessageSquarePlus, Send, Sparkles, Trash2, TriangleAlert } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";

import { ChipOption } from "../../components/CheckCircle";
import { Pagination } from "../../components/Pagination";
import { InfoHint } from "../../components/InfoHint";
import type {
  AskResult,
  Citation,
  ConversationMessage,
  ConversationSummary,
  KnowledgeBase,
} from "../../api/types";
import { SourceInspector, type SourceApi } from "../sources/SourceInspector";
import { FavoriteButton } from "../favorites/FavoriteButton";

export interface AskApi extends SourceApi {
  listKnowledgeBases(): Promise<KnowledgeBase[]>;
  ask(question: string, knowledgeBaseIds: string[], conversationId?: string): Promise<AskResult>;
  listConversations(page?: number, pageSize?: number): Promise<{ items: ConversationSummary[]; total: number }>;
  getConversation(id: string): Promise<ConversationMessage[]>;
  deleteConversation(id: string): Promise<void>;
  getCloudModel?(): Promise<{ enabled: boolean }>;
}

function formatWhen(iso: string): string {
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (minutes < 1) return "刚刚";
  if (minutes < 60) return `${minutes} 分钟前`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} 小时前`;
  const date = new Date(iso);
  return `${date.getMonth() + 1}月${date.getDate()}日`;
}

function thinkingLabel(elapsedSeconds: number): string {
  if (elapsedSeconds < 8) return "正在思考";
  if (elapsedSeconds < 20) return "正在查阅资料";
  return "正在组织语言";
}

// 回答下方逐个显示引用文件的完整路径，点击在资源管理器中定位原文件。
// 路径照常显示；文件已被删除/移动时点击给出提示——导入后删除文件是正常用法。
function FileLocationRow({ api, citations }: { api: AskApi; citations: Citation[] }) {
  const uniqueIds = Array.from(new Set(citations.map((item) => item.document_id)));
  const idKey = uniqueIds.join(",");
  const [locations, setLocations] = useState<Record<string, string | null>>({});
  const [alert, setAlert] = useState("");

  useEffect(() => {
    let active = true;
    Promise.all(
      idKey
        .split(",")
        .filter(Boolean)
        .map(async (id) => [id, await api.getSourcePath(id).catch(() => null)] as const),
    ).then((entries) => {
      if (active) setLocations(Object.fromEntries(entries));
    });
    return () => { active = false; };
  }, [api, idKey]);

  // 提示几秒后自动消失，不打扰后续操作。
  useEffect(() => {
    if (!alert) return;
    const timer = window.setTimeout(() => setAlert(""), 5000);
    return () => window.clearTimeout(timer);
  }, [alert]);

  const resolved = uniqueIds.filter((id) => typeof locations[id] === "string");
  if (uniqueIds.length === 0 || resolved.length === 0) return null;

  async function open(id: string) {
    const path = locations[id];
    if (!path) return;
    try {
      await api.revealInExplorer(path);
      setAlert("");
    } catch (openError) {
      setAlert(openError instanceof Error && openError.message ? openError.message : "这个文件已被移动或删除，无法打开。");
    }
  }

  return (
    <div className="file-location-row">
      <span className="file-location-label">文件位置：</span>
      {resolved.map((id) => (
        <button
          className="text-button file-location-link"
          key={id}
          onClick={() => open(id)}
          title={`点击打开文件位置：${locations[id]}`}
          type="button"
        >
          <FolderOpen aria-hidden="true" size={14} />
          <span className="file-location-path">{locations[id]}</span>
        </button>
      ))}
      {alert && <span className="file-location-alert" role="alert"><TriangleAlert aria-hidden="true" size={13} />{alert}</span>}
    </div>
  );
}

function toTurns(id: string, messages: ConversationMessage[]): Array<{ question: string; result: AskResult }> {
  const turns: Array<{ question: string; result: AskResult }> = [];
  for (let index = 0; index < messages.length; index += 1) {
    const message = messages[index];
    if (message.role !== "user") continue;
    const reply = messages[index + 1]?.role === "assistant" ? messages[index + 1] : undefined;
    turns.push({
      question: message.content,
      result: {
        conversation_id: id,
        message_id: reply?.id ?? null,
        answer: reply?.content ?? "这一轮的回答没有保存下来。",
        status: reply?.status ?? "FAILED",
        citations: reply?.citations ?? [],
        engine: reply?.engine ?? null,
        // notice 只在实时回答里返回，历史消息不保存该提示。
        notice: null,
      },
    });
    if (reply) index += 1;
  }
  return turns;
}

export function AskPage({ api, openConversationId }: { api: AskApi; openConversationId?: string }) {
  const [libraries, setLibraries] = useState<KnowledgeBase[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [question, setQuestion] = useState("");
  const [conversationId, setConversationId] = useState<string>();
  const [answers, setAnswers] = useState<Array<{ question: string; result: AskResult }>>([]);
  const [history, setHistory] = useState<ConversationSummary[]>([]);
  const [historyPage, setHistoryPage] = useState(1);
  const [historyTotal, setHistoryTotal] = useState(0);
  const [citation, setCitation] = useState<Citation | null>(null);
  const [busy, setBusy] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [error, setError] = useState("");
  const [cloudEngine, setCloudEngine] = useState(false);

  useEffect(() => { api.listKnowledgeBases().then((items) => { setLibraries(items); setSelectedIds(items.map((item) => item.id)); }); }, [api]);
  useEffect(() => { refreshHistory(); }, [api, historyPage]);
  useEffect(() => { api.getCloudModel?.().then((cloud) => setCloudEngine(cloud.enabled)).catch(() => undefined); }, [api]);

  // 打开问答页时默认带出最近一次对话，用户不必手动点历史。
  useEffect(() => {
    if (openConversationId) return;
    let active = true;
    api.listConversations().then((page) => {
      if (!active || page.items.length === 0) return;
      const latest = page.items[0];
      return api.getConversation(latest.id).then((messages) => {
        if (!active) return;
        setHistory(page.items);
        setAnswers(toTurns(latest.id, messages));
        setConversationId(latest.id);
      });
    }).catch(() => undefined);
    return () => { active = false; };
  }, [api, openConversationId]);

  useEffect(() => {
    if (!openConversationId) return;
    let active = true;
    api.getConversation(openConversationId).then((messages) => {
      if (!active) return;
      setAnswers(toTurns(openConversationId, messages));
      setConversationId(openConversationId);
    }).catch(() => { if (active) setError("原对话已被移除，收藏快照仍可阅读。"); });
    return () => { active = false; };
  }, [api, openConversationId]);

  // 本地 CPU 推理较慢：等待时显示实时秒数，让用户知道没有卡死。
  useEffect(() => {
    if (!busy) return;
    setElapsed(0);
    const started = Date.now();
    const timer = window.setInterval(() => setElapsed(Math.round((Date.now() - started) / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, [busy]);

  const thinkingRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    // jsdom 没有实现 scrollIntoView，做能力探测以免测试报错。
    if (busy && typeof thinkingRef.current?.scrollIntoView === "function") {
      thinkingRef.current.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [busy]);

  function refreshHistory(page = historyPage) {
    api.listConversations(page).then((pageData) => {
      setHistory(pageData.items);
      setHistoryTotal(pageData.total);
    }).catch(() => undefined);
  }

  function startNewConversation() {
    setConversationId(undefined);
    setAnswers([]);
    setQuestion("");
    setError("");
  }

  async function openConversation(summary: ConversationSummary) {
    setBusy(true);
    setError("");
    try {
      const messages = await api.getConversation(summary.id);
      setAnswers(toTurns(summary.id, messages));
      setConversationId(summary.id);
    } catch {
      setError("历史对话暂时打不开，请稍后重试。");
    } finally {
      setBusy(false);
    }
  }

  async function removeConversation(summary: ConversationSummary) {
    try {
      await api.deleteConversation(summary.id);
      const remaining = history.filter((item) => item.id !== summary.id);
      setHistory(remaining);
      setHistoryTotal((total) => Math.max(0, total - 1));
      // 当前页删空且不在第一页时，回退一页重新拉取。
      if (remaining.length === 0 && historyPage > 1) setHistoryPage((value) => Math.max(1, value - 1));
      if (summary.id === conversationId) startNewConversation();
    } catch {
      setError("这条历史没有删除成功，请稍后重试。");
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const current = question.trim();
    if (!current || selectedIds.length === 0) return;
    setBusy(true);
    setError("");
    try {
      const result = await api.ask(current, selectedIds, conversationId);
      setConversationId(result.conversation_id);
      setAnswers((items) => [...items, { question: current, result }]);
      setQuestion("");
      refreshHistory();
    } catch (submitError) {
      setError(submitError instanceof Error && submitError.message ? submitError.message : "暂时无法完成回答，请稍后重试。");
    } finally { setBusy(false); }
  }

  return <div className="search-layout ask-page" data-inspector-open={citation !== null}><div className="ask-workspace"><header className="workspace-header"><div><p className="eyebrow">基于原文回答</p><h1>AI 问答</h1><InfoHint text="回答基于已导入的资料生成，点引用编号可打开原文出处核对。" topic="ask" /></div><span className="status-pill"><Sparkles aria-hidden="true" size={14} />{cloudEngine ? "云端模型" : "本机 AI"}</span></header>
    <div className="ask-body">
      <aside aria-label="AI 问答历史" className="ask-history">
        <div className="ask-history-head">
          <h2>历史对话</h2>
          <button aria-label="开始新对话" className="icon-button" onClick={startNewConversation} title="开始新对话" type="button"><MessageSquarePlus aria-hidden="true" size={17} /></button>
        </div>
        {history.length === 0 ? <p className="ask-history-empty">提问之后，这里会保留你的每一次问答。</p> : <>
          <ul className="ask-history-list">{history.map((item) => <li key={item.id}><div className="history-entry" data-active={item.id === conversationId}>
          <button className="history-item" onClick={() => openConversation(item)} type="button"><strong>{item.title}</strong><small>{formatWhen(item.updated_at)}</small></button>
          <button aria-label={`删除对话 ${item.title}`} className="icon-button history-delete" onClick={() => removeConversation(item)} type="button"><Trash2 aria-hidden="true" size={15} /></button>
        </div></li>)}</ul>
          <Pagination itemLabel="条对话" onChange={setHistoryPage} page={historyPage} pageSize={10} total={historyTotal} />
        </>}
      </aside>
      <div className="ask-main">
        <div className="ask-range">回答范围：{libraries.map((library) => <ChipOption checked={selectedIds.includes(library.id)} key={library.id} label={library.name} onChange={(next) => setSelectedIds((ids) => next ? [...ids, library.id] : ids.filter((id) => id !== library.id))} />)}</div>
        <section aria-label="对话" className="conversation">{answers.length === 0 && <div className="ask-empty"><Bot aria-hidden="true" size={28} /><h2>直接询问你的资料</h2><p>我会根据已导入的文档回答，并把引用原文放在答案旁边。</p></div>}{answers.map((item, index) => <div className="message-group" key={`${item.result.conversation_id}-${index}`}><p className="user-message">{item.question}</p><article className="assistant-message"><div className="assistant-label"><Bot aria-hidden="true" size={16} />MKB{item.result.engine === "cloud" && <span className="engine-badge engine-cloud">云端</span>}{item.result.engine === "local" && cloudEngine && <span className="engine-badge engine-fallback">本机（云端回落）</span>}</div><p>{item.result.answer}</p>{item.result.message_id && <FavoriteButton api={api} kind="answer" targetId={item.result.message_id} />}{item.result.notice && <p className="answer-notice" role="note">{item.result.notice}</p>}{item.result.status === "REFUSED" && <p className="answer-state">我只会依据你的资料作答，这次没有找到可靠依据。</p>}{item.result.status === "MODEL_UNAVAILABLE" && <p className="answer-state">本地 AI 还没准备好：首次安装或更新后需要 1-2 分钟准备模型；如果一直这样，去「设置 → 本机 AI」查看状态并重新安装。</p>}<div className="citation-list">{item.result.citations.map((itemCitation, citationIndex) => { const location = itemCitation.locators[0]; const label = location ? `${location.kind === "paragraph" ? "段落" : location.kind} ${location.value}` : "查看原文"; return <button aria-label={`引用 ${citationIndex + 1}，${label}`} className="citation-button" key={itemCitation.chunk_id} onClick={() => setCitation(itemCitation)} type="button">[{citationIndex + 1}] {label}</button>; })}</div><FileLocationRow api={api} citations={item.result.citations} /></article></div>)}{busy && <div className="message-group" ref={thinkingRef}><article aria-live="polite" className="assistant-message thinking-bubble" role="status"><div className="assistant-label"><Bot aria-hidden="true" size={16} />MKB{cloudEngine && <span className="engine-badge engine-cloud">云端</span>}</div><div className="thinking-row"><span aria-hidden="true" className="thinking-dots"><i /><i /><i /></span><span className="thinking-text">{thinkingLabel(elapsed)}</span></div><p className="thinking-elapsed">已等待 {elapsed} 秒 · 回答要逐字核对资料，请稍候</p></article></div>}</section>
        {error && <p className="inline-message error-message" role="alert">{error}</p>}
        <form className="ask-composer" onSubmit={submit}><label className="sr-only" htmlFor="ask-input">向资料提问</label><textarea id="ask-input" onChange={(event) => setQuestion(event.target.value)} placeholder={conversationId ? "继续这轮对话，或点左上角开始新对话" : "例如：这份合同的付款期限和违约责任是什么？"} rows={2} value={question} /><button aria-label={busy ? "正在生成回答" : "发送问题"} className={busy ? "primary-button send-button spinning" : "primary-button send-button"} disabled={busy || !question.trim() || selectedIds.length === 0} type="submit"><Send aria-hidden="true" size={18} /></button></form>
      </div>
    </div>
  </div>{citation && <SourceInspector api={api} citation={citation} onClose={() => setCitation(null)} />}</div>;
}
