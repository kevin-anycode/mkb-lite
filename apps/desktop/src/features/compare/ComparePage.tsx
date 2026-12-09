import { useCallback, useEffect, useMemo, useState } from "react";
import { open } from "@tauri-apps/plugin-dialog";
import {
  ArrowLeftRight,
  Clock,
  Eye,
  EyeOff,
  FileDiff,
  LoaderCircle,
} from "lucide-react";

import { isTauriEnvironment } from "../../api/env";
import { HelpLink, InfoHint } from "../../components/InfoHint";
import type {
  CompareDiffItem,
  CompareHistoryPage,
  CompareItemKind,
  CompareResult,
} from "../../api/types";

export interface CompareApi {
  compareByPaths(leftPath: string, rightPath: string): Promise<CompareResult>;
  compareByFiles(files: [File, File]): Promise<CompareResult>;
  listCompareHistory(page?: number, pageSize?: number): Promise<CompareHistoryPage>;
  getCompareResult(compareId: string): Promise<CompareResult>;
}

const ACCEPT = ".docx,.pdf,.txt,.md";

const KIND_META: Record<CompareItemKind, { label: string; tone: string }> = {
  modified: { label: "修改", tone: "modified" },
  added: { label: "新增", tone: "added" },
  removed: { label: "删除", tone: "removed" },
  same: { label: "相同", tone: "same" },
};

function displayName(path: string): string {
  const normalized = path.replace(/\\/g, "/");
  return normalized.split("/").pop() || path;
}

function formatTime(isoUtc: string): string {
  const date = new Date(isoUtc);
  if (Number.isNaN(date.getTime())) return "--";
  const hm = `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
  return `${date.getMonth() + 1}/${date.getDate()} ${hm}`;
}

/** 交换左右视角：修改保持成对，新增/删除互换。 */
function flipItem(item: CompareDiffItem): CompareDiffItem {
  if (item.kind === "modified" || item.kind === "same") {
    return { ...item, left_text: item.right_text, right_text: item.left_text };
  }
  return {
    ...item,
    kind: item.kind === "added" ? "removed" : "added",
    left_text: item.right_text,
    right_text: item.left_text,
    left_index: item.right_index,
    right_index: item.left_index,
  };
}

function StatPill({ tone, label, count }: { tone: string; label: string; count: number }) {
  return (
    <span className={`compare-stat compare-stat-${tone}`}>
      <i aria-hidden="true" />
      {label} {count}
    </span>
  );
}

export function ComparePage({ api }: { api: CompareApi }) {
  const tauri = isTauriEnvironment();
  const [leftPath, setLeftPath] = useState("");
  const [rightPath, setRightPath] = useState("");
  const [leftFile, setLeftFile] = useState<File | null>(null);
  const [rightFile, setRightFile] = useState<File | null>(null);
  const [result, setResult] = useState<CompareResult | null>(null);
  const [flipped, setFlipped] = useState(false);
  const [onlyDiff, setOnlyDiff] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [history, setHistory] = useState<CompareHistoryPage | null>(null);
  const [historyBusy, setHistoryBusy] = useState(false);

  const loadHistory = useCallback(async () => {
    try {
      setHistory(await api.listCompareHistory(1, 20));
    } catch {
      // 历史是辅助信息，加载失败不打扰主流程
    }
  }, [api]);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  async function pickSide(side: "left" | "right") {
    if (tauri) {
      const picked = await open({
        directory: false,
        multiple: false,
        filters: [{ name: "文档", extensions: ["docx", "pdf", "txt", "md"] }],
      });
      if (typeof picked !== "string") return;
      if (side === "left") setLeftPath(picked);
      else setRightPath(picked);
      return;
    }
    const input = document.createElement("input");
    input.type = "file";
    input.accept = ACCEPT;
    input.onchange = () => {
      const file = input.files?.[0];
      if (!file) return;
      if (side === "left") setLeftFile(file);
      else setRightFile(file);
    };
    input.click();
  }

  async function runCompare() {
    setBusy(true);
    setError("");
    setFlipped(false);
    try {
      const next = tauri
        ? await api.compareByPaths(leftPath, rightPath)
        : await api.compareByFiles([leftFile as File, rightFile as File]);
      setResult(next);
      await loadHistory();
    } catch (caught) {
      setResult(null);
      setError(caught instanceof Error && caught.message ? caught.message : "文档对比失败，请重试。");
    } finally {
      setBusy(false);
    }
  }

  async function openHistory(id: string) {
    if (historyBusy) return;
    setHistoryBusy(true);
    setError("");
    try {
      setResult(await api.getCompareResult(id));
      setFlipped(false);
    } catch {
      setError("对比记录读取失败，请重试。");
    } finally {
      setHistoryBusy(false);
    }
  }

  function swapSides() {
    setFlipped((current) => !current);
  }

  const canCompare = tauri
    ? Boolean(leftPath) && Boolean(rightPath)
    : Boolean(leftFile) && Boolean(rightFile);

  const items = useMemo(() => {
    if (!result) return [];
    const source = flipped ? result.items.map(flipItem) : result.items;
    return onlyDiff ? source.filter((item) => item.kind !== "same") : source;
  }, [result, flipped, onlyDiff]);

  const stats = useMemo(() => {
    if (!result) return null;
    return flipped
      ? {
          modified: result.modified_count,
          added: result.removed_count,
          removed: result.added_count,
          same: result.same_count,
        }
      : {
          modified: result.modified_count,
          added: result.added_count,
          removed: result.removed_count,
          same: result.same_count,
        };
  }, [result, flipped]);

  const leftName = result
    ? flipped
      ? result.right_name
      : result.left_name
    : "";
  const rightName = result
    ? flipped
      ? result.left_name
      : result.right_name
    : "";

  return (
    <div className="page-stack">
      <header className="workspace-header">
        <div>
          <p className="eyebrow">文档对比</p>
          <h1>文档对比</h1><InfoHint text="左右各选一份文档（docx / pdf / txt / md），按段落对照显示差异；源文件不会被改动。" topic="compare" />
        </div>
        <span className="status-pill">支持 docx / pdf / txt / md · 只读对比</span>
      </header>

      {error && (
        <p className="inline-message error-message" role="alert">
          {error}
        </p>
      )}

      <section aria-label="选择文档" className="task-panel compare-picker">
        <div className="compare-picker-row">
          <button
            className="compare-side-button"
            onClick={() => void pickSide("left")}
            title={tauri ? "选择左侧文档" : "选择左侧文件"}
            type="button"
          >
            <FileDiff aria-hidden="true" size={16} />
            {tauri
              ? leftPath
                ? displayName(leftPath)
                : "选择左侧文档"
              : leftFile?.name ?? "选择左侧文件"}
          </button>
          <button
            aria-label="交换左右文档"
            className="icon-button"
            disabled={!result || busy}
            onClick={swapSides}
            title="交换左右"
            type="button"
          >
            <ArrowLeftRight aria-hidden="true" size={16} />
          </button>
          <button
            className="compare-side-button"
            onClick={() => void pickSide("right")}
            title={tauri ? "选择右侧文档" : "选择右侧文件"}
            type="button"
          >
            <FileDiff aria-hidden="true" size={16} />
            {tauri
              ? rightPath
                ? displayName(rightPath)
                : "选择右侧文档"
              : rightFile?.name ?? "选择右侧文件"}
          </button>
          <button
            className="primary-button compact-button"
            disabled={!canCompare || busy}
            onClick={() => void runCompare()}
            type="button"
          >
            {busy ? (
              <LoaderCircle aria-hidden="true" className="spin" size={15} />
            ) : (
              <FileDiff aria-hidden="true" size={15} />
            )}
            开始对比
          </button>
          <label className="compare-only-diff">
            <input
              checked={onlyDiff}
              disabled={!result}
              onChange={(event) => setOnlyDiff(event.target.checked)}
              type="checkbox"
            />
            只看差异
          </label>
        </div>
        <p className="worklog-composer-hint">
          本地只读对比，不会修改所选文档；扫描版 PDF 无法提取文字时会明确提示。
        </p>
      </section>

      {result && stats && (
        <section aria-label="对比结果" className="task-panel compare-result-panel">
          <div className="panel-heading">
            <h2>
              {leftName} <span aria-hidden="true">↔</span> {rightName}
            </h2>
            <div className="compare-stats">
              <StatPill count={stats.modified} label="修改" tone="modified" />
              <StatPill count={stats.added} label="新增" tone="added" />
              <StatPill count={stats.removed} label="删除" tone="removed" />
              <StatPill count={stats.same} label="相同" tone="same" />
            </div>
          </div>
          <div className="compare-columns-header" aria-hidden="true">
            <span>
              {leftName} · {flipped ? result.right_paragraphs : result.left_paragraphs} 段
            </span>
            <span>
              {rightName} · {flipped ? result.left_paragraphs : result.right_paragraphs} 段
            </span>
          </div>
          <div className="compare-rows">
            {items.length === 0 ? (
              <div className="detail-empty">
                <FileDiff aria-hidden="true" size={22} />
                <p>两份文档完全相同。</p>
              </div>
            ) : (
              items.map((item, index) => {
                const meta = KIND_META[item.kind];
                return (
                  <div
                    className="compare-diff-row"
                    data-kind={item.kind}
                    key={`${item.left_index ?? "L"}-${item.right_index ?? "R"}-${index}`}
                  >
                    <div className="compare-cell">
                      {item.left_index != null && (
                        <span className="compare-cell-index">{item.left_index}</span>
                      )}
                      <p>{item.left_text ?? ""}</p>
                    </div>
                    <div className="compare-cell">
                      {item.right_index != null && (
                        <span className="compare-cell-index">{item.right_index}</span>
                      )}
                      <p>{item.right_text ?? ""}</p>
                      {item.kind === "modified" && item.similarity != null && (
                        <span className="compare-similarity">
                          {meta.label} · 相似度 {(item.similarity * 100).toFixed(0)}%
                        </span>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </section>
      )}

      {history && history.items.length > 0 && (
        <section aria-label="对比历史" className="task-panel compare-history-panel">
          <div className="panel-heading">
            <h2>对比历史</h2>
            <span className="worklog-composer-hint">共 {history.total} 条 · 点击回看完整结果</span>
          </div>
          <div className="compare-history-list">
            {history.items.map((entry) => (
              <button
                className="compare-history-row"
                disabled={historyBusy}
                key={entry.id}
                onClick={() => void openHistory(entry.id)}
                type="button"
              >
                <Clock aria-hidden="true" size={14} />
                <span className="compare-history-names">
                  {entry.left_name} ↔ {entry.right_name}
                </span>
                <span className="compare-history-stats">
                  改 {entry.modified_count} · 增 {entry.added_count} · 删 {entry.removed_count}
                </span>
                <span className="compare-history-time">{formatTime(entry.created_at)}</span>
              </button>
            ))}
          </div>
        </section>
      )}

      {!result && (history === null || history.items.length === 0) && (
        <section className="empty-card" aria-labelledby="compare-empty-title">
          <Eye aria-hidden="true" size={24} />
          <h2 id="compare-empty-title">选择两份文档开始对比</h2>
          <p>按段落对照显示修改、新增与删除，源文件不会被改动。</p>
          <HelpLink topic="compare" />
        </section>
      )}
    </div>
  );
}
