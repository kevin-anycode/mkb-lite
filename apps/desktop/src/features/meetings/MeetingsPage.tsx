import {
  AlertTriangle,
  CalendarDays,
  Check,
  ChevronDown,
  Clipboard,
  Download,
  LoaderCircle,
  Plus,
  RefreshCw,
  Sparkles,
  Trash2,
  Users,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { storedToken } from "../../api/fetch-transport";
import type { Meeting, MeetingAction } from "../../api/types";

export interface MeetingsApi {
  listMeetings?(limit?: number): Promise<Meeting[]>;
  createMeeting?(input: {
    title: string;
    transcript: string;
    meeting_at?: string | null;
  }): Promise<Meeting>;
  deleteMeeting?(id: string): Promise<void>;
  toggleMeetingAction?(id: string, done: boolean): Promise<MeetingAction>;
}

function formatDate(value: string | null): string {
  if (!value) return "未填写时间";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

function meetingText(meeting: Meeting): string {
  const lines = [
    meeting.title,
    meeting.meeting_at ? `时间：${meeting.meeting_at}` : "",
    "",
    "摘要",
    meeting.summary,
    "",
    "决定",
    ...(meeting.decisions.length > 0 ? meeting.decisions.map((item) => `- ${item}`) : ["- 无"]),
    "",
    "待办",
    ...(meeting.actions.length > 0
      ? meeting.actions.map(
          (item) =>
            `- ${item.title}${item.owner ? `（${item.owner}）` : ""}${item.due_text ? ` ${item.due_text}` : ""}`,
        )
      : ["- 无"]),
    "",
    "风险与待确认",
    ...(meeting.risks.length > 0 ? meeting.risks.map((item) => `- ${item}`) : ["- 无"]),
  ];
  return lines.filter((line, index, all) => line !== "" || all[index - 1] !== "").join("\n");
}

export function MeetingsPage({ api }: { api: MeetingsApi }) {
  const [meetings, setMeetings] = useState<Meeting[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [creating, setCreating] = useState(false);
  const [creatingBusy, setCreatingBusy] = useState(false);
  const [title, setTitle] = useState("");
  const [meetingAt, setMeetingAt] = useState("");
  const [transcript, setTranscript] = useState("");
  const [showTranscript, setShowTranscript] = useState(false);
  const [busyAction, setBusyAction] = useState("");

  async function load(selectFirst = true) {
    if (!api.listMeetings) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const items = await api.listMeetings(30);
      setMeetings(items);
      setSelectedId((current) => current ?? (selectFirst ? items[0]?.id ?? null : null));
      setError("");
    } catch {
      setError("会议纪要暂时读不到，请稍后重试。");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api]);

  const selected = useMemo(
    () => meetings.find((item) => item.id === selectedId) ?? meetings[0] ?? null,
    [meetings, selectedId],
  );

  async function createMeeting() {
    if (!api.createMeeting) return;
    if (!transcript.trim()) {
      setError("请先粘贴会议转写文本，再生成纪要。");
      return;
    }
    setCreatingBusy(true);
    setError("");
    try {
      const meeting = await api.createMeeting({
        title: title.trim() || "未命名会议",
        transcript,
        meeting_at: meetingAt ? new Date(meetingAt).toISOString() : null,
      });
      setMeetings((items) => [meeting, ...items]);
      setSelectedId(meeting.id);
      setCreating(false);
      setTitle("");
      setMeetingAt("");
      setTranscript("");
      setShowTranscript(false);
      setNotice(
        meeting.model_available
          ? "纪要已生成。AI 可能会出错，请核对关键数字和承诺。"
          : "已用规则整理出草稿；本地模型不可用，建议人工补充。",
      );
    } catch {
      setError("生成失败，请检查转写文本后重试。");
    } finally {
      setCreatingBusy(false);
    }
  }

  async function deleteMeeting(meeting: Meeting) {
    if (!api.deleteMeeting) return;
    if (!window.confirm(`删除「${meeting.title}」的纪要记录？只会删除 MKB 记录，不会删除录音或原文件。`)) {
      return;
    }
    await api.deleteMeeting(meeting.id);
    setMeetings((items) => items.filter((item) => item.id !== meeting.id));
    setSelectedId(null);
    setNotice("已删除纪要记录（原文件未改动）。");
  }

  async function toggleAction(action: MeetingAction, done: boolean) {
    if (!api.toggleMeetingAction || !selected) return;
    setBusyAction(action.id);
    try {
      const updated = await api.toggleMeetingAction(action.id, done);
      setMeetings((items) =>
        items.map((meeting) =>
          meeting.id === selected.id
            ? {
                ...meeting,
                actions: meeting.actions.map((item) =>
                  item.id === updated.id ? updated : item,
                ),
              }
            : meeting,
        ),
      );
    } catch {
      setError("待办状态更新失败，请重试。");
    } finally {
      setBusyAction("");
    }
  }

  async function copyMinutes(meeting: Meeting) {
    try {
      await navigator.clipboard.writeText(meetingText(meeting));
      setNotice("纪要已复制，可以粘贴到邮件或文档里。");
    } catch {
      setError("复制失败，请手动选择文字复制。");
    }
  }

  function exportMinutes(meeting: Meeting) {
    const token = storedToken() ?? "";
    window.open(
      `${window.location.origin}/v1/meetings/${encodeURIComponent(meeting.id)}/export?token=${encodeURIComponent(token)}`,
      "_blank",
    );
  }

  const pendingActions = selected?.actions.filter((item) => !item.done) ?? [];

  return (
    <div className="page-stack meetings-page">
      <header className="workspace-header">
        <div>
          <p className="eyebrow">把会议变成可执行的事</p>
          <h1>会议纪要</h1>
        </div>
        <div className="toolbar-actions">
          <button className="secondary-button compact-button" onClick={() => void load(false)} type="button">
            <RefreshCw aria-hidden="true" className={loading ? "spin" : ""} size={15} /> 刷新
          </button>
          <button className="primary-button" onClick={() => setCreating((value) => !value)} type="button">
            <Plus aria-hidden="true" size={16} /> 新建纪要
          </button>
        </div>
      </header>

      {notice && (
        <p className="inline-message" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="inline-message error-message" role="alert">
          {error}
        </p>
      )}

      {creating && (
        <section className="task-panel meeting-create" aria-labelledby="meeting-create-title">
          <div className="panel-heading">
            <div>
              <h2 id="meeting-create-title">新建会议纪要</h2>
              <p>先粘贴转写文本（录音可用「文字提取」转写），再生成摘要和待办。</p>
            </div>
          </div>
          <div className="meeting-form">
            <label>
              会议名称
              <input
                onChange={(event) => setTitle(event.target.value)}
                placeholder="例如：项目评审会"
                value={title}
              />
            </label>
            <label>
              会议时间（可选）
              <input
                onChange={(event) => setMeetingAt(event.target.value)}
                type="datetime-local"
                value={meetingAt}
              />
            </label>
            <label className="meeting-transcript-input">
              会议转写文本
              <textarea
                onChange={(event) => setTranscript(event.target.value)}
                placeholder={"把转写文本粘贴到这里，例如：\n张三：今天评审一下支付模块。\n李四：登录流程已经完成，周五前提交测试。\n决定：本周五上线测试环境。"}
                rows={10}
                value={transcript}
              />
            </label>
            <div className="meeting-form-actions">
              <button className="text-button" onClick={() => setCreating(false)} type="button">
                取消
              </button>
              <button
                className="primary-button"
                disabled={creatingBusy || !transcript.trim()}
                onClick={() => void createMeeting()}
                type="button"
              >
                {creatingBusy ? <LoaderCircle aria-hidden="true" className="spin" size={16} /> : <Sparkles aria-hidden="true" size={16} />}
                {creatingBusy ? "正在整理…" : "生成纪要"}
              </button>
            </div>
          </div>
        </section>
      )}

      <div className="meetings-layout">
        <aside className="task-panel meetings-list" aria-label="最近会议">
          <div className="panel-heading">
            <h2>最近会议</h2>
            <p>{meetings.length} 场已整理</p>
          </div>
          {loading && meetings.length === 0 ? (
            <div className="meeting-loading">
              <LoaderCircle aria-hidden="true" className="spin" size={18} /> 正在读取…
            </div>
          ) : meetings.length === 0 ? (
            <div className="meeting-empty">
              <CalendarDays aria-hidden="true" size={22} />
              <p>还没有会议纪要。</p>
              <button className="secondary-button compact-button" onClick={() => setCreating(true)} type="button">
                整理第一场会议
              </button>
            </div>
          ) : (
            <ul>
              {meetings.map((meeting) => (
                <li key={meeting.id}>
                  <button
                    className={`meeting-list-item${selected?.id === meeting.id ? " is-active" : ""}`}
                    onClick={() => {
                      setSelectedId(meeting.id);
                      setShowTranscript(false);
                    }}
                    type="button"
                  >
                    <strong>{meeting.title}</strong>
                    <small>
                      {formatDate(meeting.meeting_at ?? meeting.created_at)} ·{" "}
                      {meeting.actions.filter((item) => !item.done).length} 项待办
                    </small>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </aside>

        <section className="task-panel meeting-detail" aria-label="会议纪要详情">
          {selected ? (
            <>
              <div className="meeting-detail-head">
                <div>
                  <p className="eyebrow">
                    <CalendarDays aria-hidden="true" size={13} /> {formatDate(selected.meeting_at ?? selected.created_at)}
                  </p>
                  <h2>{selected.title}</h2>
                </div>
                <div className="toolbar-actions">
                  <button className="secondary-button compact-button" onClick={() => void copyMinutes(selected)} type="button">
                    <Clipboard aria-hidden="true" size={15} /> 复制
                  </button>
                  <button className="secondary-button compact-button" onClick={() => exportMinutes(selected)} type="button">
                    <Download aria-hidden="true" size={15} /> 导出 Word
                  </button>
                  <button
                    aria-label="删除会议纪要"
                    className="icon-button danger-icon"
                    onClick={() => void deleteMeeting(selected)}
                    title="删除记录（不删除原文件）"
                    type="button"
                  >
                    <Trash2 aria-hidden="true" size={16} />
                  </button>
                </div>
              </div>

              <p className={`meeting-model-note${selected.model_available ? "" : " fallback"}`}>
                {selected.model_available ? (
                  <>
                    <Sparkles aria-hidden="true" size={14} /> 由本地/云端模型生成，可能出错，请核对数字、时间和承诺。
                  </>
                ) : (
                  <>
                    <AlertTriangle aria-hidden="true" size={14} /> 当前没有可用模型，以下为规则整理的草稿，请人工核对。
                  </>
                )}
              </p>

              <section className="meeting-section">
                <h3>摘要</h3>
                <p>{selected.summary || "（没有生成摘要）"}</p>
              </section>

              <section className="meeting-section">
                <h3>参会人</h3>
                {selected.attendees.length > 0 ? (
                  <div className="meeting-attendees">
                    <Users aria-hidden="true" size={15} />
                    {selected.attendees.join("、")}
                  </div>
                ) : (
                  <p className="muted-text">没有识别到参会人，可在转写开头写「参会人：张三、李四」。</p>
                )}
              </section>

              <section className="meeting-section">
                <h3>决定</h3>
                {selected.decisions.length > 0 ? (
                  <ul className="meeting-bullets">
                    {selected.decisions.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted-text">没有识别到明确决定。</p>
                )}
              </section>

              <section className="meeting-section">
                <div className="meeting-section-head">
                  <h3>待办 {pendingActions.length > 0 ? `· ${pendingActions.length}` : ""}</h3>
                  <span className="muted-text">勾选后会同步到今日总览</span>
                </div>
                {selected.actions.length > 0 ? (
                  <ul className="meeting-actions">
                    {selected.actions.map((action) => (
                      <li key={action.id} className={action.done ? "done" : ""}>
                        <button
                          aria-label={`${action.done ? "取消完成" : "完成"} ${action.title}`}
                          className={`meeting-check${action.done ? " checked" : ""}`}
                          disabled={busyAction === action.id}
                          onClick={() => void toggleAction(action, !action.done)}
                          type="button"
                        >
                          {action.done && <Check aria-hidden="true" size={13} />}
                        </button>
                        <span>
                          <strong>{action.title}</strong>
                          <small>
                            {action.owner || "未指定负责人"}
                            {action.due_text ? ` · ${action.due_text}` : ""}
                          </small>
                        </span>
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted-text">没有识别到待办。可以在转写里写「张三负责周五前完成…」。</p>
                )}
              </section>

              <section className="meeting-section">
                <h3>风险与待确认</h3>
                {selected.risks.length > 0 ? (
                  <ul className="meeting-bullets risk">
                    {selected.risks.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="muted-text">没有识别到风险。</p>
                )}
              </section>

              <section className="meeting-section">
                <button className="text-button meeting-transcript-toggle" onClick={() => setShowTranscript((value) => !value)} type="button">
                  <ChevronDown aria-hidden="true" className={showTranscript ? "rotated" : ""} size={15} />
                  {showTranscript ? "收起转写原文" : "查看转写原文"}
                </button>
                {showTranscript && <pre className="meeting-transcript">{selected.transcript}</pre>}
              </section>
            </>
          ) : (
            <div className="meeting-empty detail-empty">
              <CalendarDays aria-hidden="true" size={26} />
              <h2>把一场会议变成清单</h2>
              <p>粘贴转写文本，MKB 会整理摘要、决定、待办和风险；所有内容只保存在本机。</p>
              <button className="primary-button" onClick={() => setCreating(true)} type="button">
                <Plus aria-hidden="true" size={16} /> 新建纪要
              </button>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
