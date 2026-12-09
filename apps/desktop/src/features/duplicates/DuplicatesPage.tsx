import { useCallback, useEffect, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Copy,
  ExternalLink,
  FolderSearch,
  LoaderCircle,
  Pause,
  Play,
  ScanSearch,
  Square,
} from "lucide-react";
import { HelpLink, InfoHint } from "../../components/InfoHint";

import type {
  DuplicateGroupKind,
  DuplicateScanGroupsPage,
  DuplicateScanPhase,
  DuplicateScanState,
  DuplicateScanStatus,
} from "../../api/types";

export interface DuplicateApi {
  startDuplicateScan(roots?: string[]): Promise<DuplicateScanStatus>;
  getDuplicateScan(): Promise<DuplicateScanStatus>;
  pauseDuplicateScan(): Promise<DuplicateScanStatus>;
  resumeDuplicateScan(): Promise<DuplicateScanStatus>;
  cancelDuplicateScan(): Promise<DuplicateScanStatus>;
  listDuplicateGroups(
    kind?: DuplicateGroupKind,
    page?: number,
    pageSize?: number,
  ): Promise<DuplicateScanGroupsPage>;
  openLocalFile(path: string): Promise<void>;
  revealInExplorer(path: string): Promise<void>;
}

const KIND_META: Record<DuplicateGroupKind, { label: string; tone: string }> = {
  NAME: { label: "同名", tone: "name" },
  EXACT: { label: "字节相同", tone: "exact" },
  TEXT_SAME: { label: "文本相同", tone: "text" },
  SIMILAR: { label: "高相似", tone: "similar" },
};

const PHASE_LABEL: Record<DuplicateScanPhase, string> = {
  name: "同名扫描",
  exact: "字节比对",
  text: "文本比对",
  done: "已完成",
};

const STATE_LABEL: Record<DuplicateScanState, string> = {
  IDLE: "未扫描",
  SCANNING: "扫描中",
  PAUSED: "已暂停",
  COMPLETED: "已完成",
  CANCELLED: "已取消",
  FAILED: "失败",
};

const KIND_FILTERS: Array<{ value: DuplicateGroupKind | ""; label: string }> = [
  { value: "", label: "全部" },
  { value: "NAME", label: "同名" },
  { value: "EXACT", label: "字节相同" },
  { value: "TEXT_SAME", label: "文本相同" },
  { value: "SIMILAR", label: "高相似" },
];

function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  if (size < 1024 * 1024 * 1024) return `${(size / 1024 / 1024).toFixed(1)} MB`;
  return `${(size / 1024 / 1024 / 1024).toFixed(1)} GB`;
}

function formatModified(modifiedNs: number): string {
  const date = new Date(modifiedNs / 1_000_000);
  if (Number.isNaN(date.getTime())) return "--";
  return `${date.getFullYear()}/${date.getMonth() + 1}/${date.getDate()}`;
}

export function DuplicatesPage({ api }: { api: DuplicateApi }) {
  const [status, setStatus] = useState<DuplicateScanStatus | null>(null);
  const [groups, setGroups] = useState<DuplicateScanGroupsPage | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [kindFilter, setKindFilter] = useState<DuplicateGroupKind | "">("");
  const [page, setPage] = useState(1);
  const groupCountRef = useRef(-1);

  // 状态 1s 轮询；发现组数变化即刷新结果列表（扫描中也能看到部分结果）。
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const refresh = async () => {
      try {
        const next = await api.getDuplicateScan();
        if (!active) return;
        setStatus(next);
        setError(next.state === "FAILED" ? next.error || "扫描失败，请重试。" : "");
        if (next.group_count !== groupCountRef.current) {
          groupCountRef.current = next.group_count;
          setPage(1);
        }
      } catch {
        // 状态轮询失败不打扰页面，下一轮重试。
      }
      if (active) timer = setTimeout(() => void refresh(), 1000);
    };
    void refresh();
    return () => {
      active = false;
      if (timer) clearTimeout(timer);
    };
  }, [api]);

  const loadGroups = useCallback(async () => {
    try {
      setGroups(await api.listDuplicateGroups(kindFilter || undefined, page, 20));
    } catch {
      setGroups(null); // 404：尚未执行过扫描
    }
  }, [api, kindFilter, page]);

  useEffect(() => {
    void loadGroups();
  }, [loadGroups, status?.group_count]);

  async function run(action: () => Promise<DuplicateScanStatus>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const next = await action();
      setStatus(next);
      if (next.state === "FAILED") setError(next.error || "扫描失败，请重试。");
    } catch (caught) {
      setError(caught instanceof Error && caught.message ? caught.message : "操作失败，请重试。");
    } finally {
      setBusy(false);
    }
  }

  async function locate(path: string, open: (path: string) => Promise<void>) {
    setError("");
    try {
      await open(path);
    } catch (caught) {
      setError(caught instanceof Error && caught.message ? caught.message : "操作失败，请重试。");
    }
  }

  const state: DuplicateScanState = status?.state ?? "IDLE";
  const scanning = state === "SCANNING";
  const total = status?.total_files ?? 0;
  const processed = status?.processed_files ?? 0;
  const percent = total > 0 ? Math.min(100, Math.round((processed / total) * 100)) : 0;
  const showRunningControls = scanning || state === "PAUSED";

  return (
    <div className="page-stack">
      <header className="workspace-header">
        <div>
          <p className="eyebrow">重复文档</p>
          <h1>重复文档扫描</h1><InfoHint text="自动识别同名、字节相同、文本相同与高相似四类重复；全程只读，不会自动删除文件。" topic="duplicates" />
        </div>
        <span className="status-pill">仅发现与展示，不会自动删除或移动任何文件</span>
      </header>

      {error && (
        <p className="inline-message error-message" role="alert">
          {error}
        </p>
      )}

      <section aria-label="扫描控制" className="task-panel duplicate-controls">
        <div className="duplicate-controls-row">
          {showRunningControls ? (
            <>
              {scanning ? (
                <button
                  className="secondary-button"
                  disabled={busy}
                  onClick={() => void run(() => api.pauseDuplicateScan())}
                  type="button"
                >
                  <Pause aria-hidden="true" size={15} />
                  暂停
                </button>
              ) : (
                <button
                  className="secondary-button"
                  disabled={busy}
                  onClick={() => void run(() => api.resumeDuplicateScan())}
                  type="button"
                >
                  <Play aria-hidden="true" size={15} />
                  继续
                </button>
              )}
              <button
                className="secondary-button"
                disabled={busy}
                onClick={() => void run(() => api.cancelDuplicateScan())}
                type="button"
              >
                <Square aria-hidden="true" size={15} />
                取消
              </button>
            </>
          ) : (
            <button
              className="primary-button compact-button"
              disabled={busy}
              onClick={() => void run(() => api.startDuplicateScan())}
              type="button"
            >
              {busy ? (
                <LoaderCircle aria-hidden="true" className="spin" size={15} />
              ) : (
                <ScanSearch aria-hidden="true" size={15} />
              )}
              {state === "IDLE" ? "开始扫描" : "重新扫描"}
            </button>
          )}
          <span className={`duplicate-state-badge duplicate-state-${state.toLowerCase()}`}>
            {STATE_LABEL[state]}
          </span>
          {status && status.roots.length > 0 && (
            <span className="duplicate-roots">范围：{status.roots.length} 个索引目录</span>
          )}
        </div>
        {(scanning || state === "PAUSED" || state === "COMPLETED") && total > 0 && (
          <div className="duplicate-progress">
            <div
              aria-label="扫描进度"
              className="progress-track"
              role="progressbar"
              aria-valuenow={percent}
              aria-valuemin={0}
              aria-valuemax={100}
            >
              <span style={{ width: `${percent}%` }} />
            </div>
            <span className="duplicate-progress-text">
              {PHASE_LABEL[status?.phase ?? "done"]} · {processed}/{total} 个文件
              {status && status.skipped_files > 0 ? ` · 跳过 ${status.skipped_files}` : ""}
            </span>
          </div>
        )}
        <p className="worklog-composer-hint">
          扫描范围与文件索引一致（桌面/文档/下载与已添加的索引目录），分钟级后台执行，可随时暂停或取消；
          暂停/取消后已发现的分组会保留并标注。
        </p>
      </section>

      {groups && groups.items.length > 0 && (
        <section aria-label="重复分组" className="task-panel duplicate-groups">
          <div className="panel-heading">
            <h2>发现的重复组（{groups.total} 组）</h2>
            {groups.run_state !== "COMPLETED" && (
              <span className="duplicate-partial-hint">
                {groups.run_state === "SCANNING" ? "扫描中·部分结果" : "已停止·部分结果"}
              </span>
            )}
          </div>
          <div className="duplicate-filter-row" role="group" aria-label="按类型筛选">
            {KIND_FILTERS.map((item) => (
              <button
                aria-pressed={kindFilter === item.value}
                className={`duplicate-filter-chip${kindFilter === item.value ? " is-active" : ""}`}
                key={item.value || "all"}
                onClick={() => {
                  setKindFilter(item.value);
                  setPage(1);
                }}
                type="button"
              >
                {item.label}
              </button>
            ))}
          </div>
          <div className="duplicate-group-list">
            {groups.items.map((group) => (
              <article className="duplicate-group" key={group.id}>
                <div className="duplicate-group-head">
                  <span className={`duplicate-kind-badge duplicate-kind-${KIND_META[group.kind].tone}`}>
                    {KIND_META[group.kind].label}
                  </span>
                  <span className="duplicate-group-meta">
                    {group.member_count} 个文件 · {formatBytes(group.total_bytes)}
                    {group.kind === "SIMILAR" && group.similarity !== null
                      ? ` · 相似度 ${Math.round(group.similarity * 100)}%`
                      : ""}
                  </span>
                </div>
                <ul className="duplicate-member-list">
                  {group.members.map((member) => (
                    <li className="duplicate-member-row" key={member.path}>
                      <div className="duplicate-member-info">
                        <span className="duplicate-member-name">{member.name}</span>
                        <span className="duplicate-member-path" title={member.parent_path}>
                          {member.parent_path}
                        </span>
                      </div>
                      <span className="duplicate-member-meta">
                        {formatBytes(member.size_bytes)} · {formatModified(member.modified_ns)}
                      </span>
                      <span className="duplicate-member-actions">
                        <button
                          onClick={() => void locate(member.path, (path) => api.openLocalFile(path))}
                          type="button"
                        >
                          <ExternalLink aria-hidden="true" size={13} />
                          打开
                        </button>
                        <button
                          onClick={() => void locate(member.path, (path) => api.revealInExplorer(path))}
                          type="button"
                        >
                          <FolderSearch aria-hidden="true" size={13} />
                          在资源管理器中显示
                        </button>
                      </span>
                    </li>
                  ))}
                </ul>
              </article>
            ))}
          </div>
          {groups.total > groups.items.length && (
            <div className="duplicate-pagination">
              <button
                disabled={page <= 1}
                onClick={() => setPage((current) => Math.max(1, current - 1))}
                type="button"
              >
                <ChevronLeft aria-hidden="true" size={14} />
                上一页
              </button>
              <span>
                第 {groups.page} 页，共 {Math.max(1, Math.ceil(groups.total / groups.page_size))} 页
              </span>
              <button
                disabled={page * groups.page_size >= groups.total}
                onClick={() => setPage((current) => current + 1)}
                type="button"
              >
                下一页
                <ChevronRight aria-hidden="true" size={14} />
              </button>
            </div>
          )}
        </section>
      )}

      {state === "IDLE" && (
        <section className="empty-card" aria-labelledby="duplicates-idle-title">
          <Copy aria-hidden="true" size={24} />
          <h2 id="duplicates-idle-title">扫描文件索引范围内的重复文档</h2>
          <p>
            自动找出同名、字节相同、文本相同与高相似四类重复组；全程只读，
            仅发现与展示，不会自动删除或移动任何文件。
          </p>
          <HelpLink topic="duplicates" />
        </section>
      )}

      {state === "COMPLETED" && groups !== null && groups.items.length === 0 && (
        <section className="empty-card" aria-labelledby="duplicates-clean-title">
          <ScanSearch aria-hidden="true" size={24} />
          <h2 id="duplicates-clean-title">没有发现重复文档</h2>
          <p>扫描范围内未找到同名、字节相同、文本相同或高相似的文档组合。</p>
        </section>
      )}
    </div>
  );
}
