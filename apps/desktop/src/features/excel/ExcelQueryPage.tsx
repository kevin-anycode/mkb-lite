import { useCallback, useEffect, useMemo, useState } from "react";
import { open } from "@tauri-apps/plugin-dialog";
import {
  Clock,
  FileSpreadsheet,
  LoaderCircle,
  SearchCheck,
  ShieldQuestion,
  Table2,
} from "lucide-react";

import { isTauriEnvironment } from "../../api/env";
import { HelpLink, InfoHint } from "../../components/InfoHint";
import type {
  ExcelQueryHistoryPage,
  ExcelQueryKind,
  ExcelQueryResult,
} from "../../api/types";

export interface ExcelApi {
  excelQuery(path: string, question: string): Promise<ExcelQueryResult>;
  listExcelQueryHistory(page?: number, pageSize?: number): Promise<ExcelQueryHistoryPage>;
}

const KIND_META: Record<ExcelQueryKind, { label: string; tone: string }> = {
  filter: { label: "筛选", tone: "filter" },
  aggregate: { label: "汇总", tone: "aggregate" },
  unknown: { label: "无法理解", tone: "unknown" },
  unavailable: { label: "模型不可用", tone: "unavailable" },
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

function cellText(value: unknown): string {
  if (value === null || value === undefined) return "";
  return String(value);
}

function formatNumber(value: number | null): string {
  if (value === null) return "—";
  return Number.isInteger(value) ? String(value) : String(Number(value.toFixed(6)));
}

export function ExcelQueryPage({ api }: { api: ExcelApi }) {
  const tauri = isTauriEnvironment();
  const [path, setPath] = useState("");
  const [question, setQuestion] = useState("");
  const [result, setResult] = useState<ExcelQueryResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [history, setHistory] = useState<ExcelQueryHistoryPage | null>(null);

  const loadHistory = useCallback(async () => {
    try {
      setHistory(await api.listExcelQueryHistory(1, 20));
    } catch {
      // 历史是辅助信息，加载失败不打扰主流程
    }
  }, [api]);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  async function pickWorkbook() {
    if (!tauri) return; // 浏览器模式拿不到本地路径，直接粘贴路径
    const picked = await open({
      directory: false,
      multiple: false,
      filters: [{ name: "Excel 工作簿", extensions: ["xlsx"] }],
    });
    if (typeof picked === "string" && picked) setPath(picked);
  }

  async function runQuery() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      setResult(await api.excelQuery(path.trim(), question.trim()));
      await loadHistory();
    } catch (caught) {
      setResult(null);
      setError(caught instanceof Error && caught.message ? caught.message : "查数失败，请重试。");
    } finally {
      setBusy(false);
    }
  }

  const columns = useMemo(() => {
    if (!result || result.kind !== "filter") return [];
    const seen = new Set<string>();
    for (const row of result.rows) {
      for (const key of Object.keys(row.cells)) seen.add(key);
    }
    // 列顺序跟随服务端表头顺序，仅显示出现过的列，行号列固定在最前。
    return result.columns.filter((column) => seen.has(column));
  }, [result]);

  return (
    <div className="page-stack">
      <header className="workspace-header">
        <div>
          <p className="eyebrow">表格查数</p>
          <h1>Excel 自然语言查数</h1><InfoHint text="用自然语言描述要查的数据，例如「按地区汇总金额」；本地只读查询，不改表格。" topic="excel" />
        </div>
        <span className="status-pill">支持 .xlsx · 只读查询，不改表格</span>
      </header>

      {error && (
        <p className="inline-message error-message" role="alert">
          {error}
        </p>
      )}

      <section aria-label="选择工作簿并提问" className="task-panel excel-picker">
        <div className="excel-picker-row">
          {tauri ? (
            <button className="excel-side-button" onClick={() => void pickWorkbook()} type="button">
              <FileSpreadsheet aria-hidden="true" size={16} />
              {path ? displayName(path) : "选择 .xlsx 工作簿"}
            </button>
          ) : (
            <input
              aria-label="工作簿路径"
              className="excel-path-input"
              onChange={(event) => setPath(event.target.value)}
              placeholder="粘贴 .xlsx 完整路径（浏览器联调模式）"
              value={path}
            />
          )}
        </div>
        <div className="excel-question-row">
          <input
            aria-label="问题"
            className="excel-question-input"
            disabled={!path || busy}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && path && question.trim()) void runQuery();
            }}
            placeholder="例如：筛选金额大于 5000 的订单 / 按地区汇总金额"
            value={question}
          />
          <button
            className="primary-button compact-button"
            disabled={!path || !question.trim() || busy}
            onClick={() => void runQuery()}
            type="button"
          >
            {busy ? (
              <LoaderCircle aria-hidden="true" className="spin" size={15} />
            ) : (
              <SearchCheck aria-hidden="true" size={15} />
            )}
            查数
          </button>
        </div>
        <p className="worklog-composer-hint">
          筛选结果带 Excel 原表行号，可直接回表格定位；汇总数值与 SUMIF 一致。理解不了会明确说明，绝不编造数字。
        </p>
      </section>

      {result && (
        <section aria-label="查数结果" className="task-panel excel-result-panel">
          <div className="panel-heading">
            <h2>
              {displayName(result.file_name)}
              {result.sheet ? ` · ${result.sheet}` : ""}
            </h2>
            <span className={`excel-kind-badge excel-kind-${KIND_META[result.kind].tone}`}>
              {KIND_META[result.kind].label}
            </span>
          </div>
          <p className="excel-summary">{result.summary}</p>
          {result.notice && (
            <p className="inline-message" role="note">
              {result.notice}
            </p>
          )}

          {result.kind === "filter" && result.rows.length > 0 && (
            <div className="excel-table-wrap">
              <table className="excel-table">
                <thead>
                  <tr>
                    <th>行号</th>
                    {columns.map((column) => (
                      <th key={column}>{column}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {result.rows.map((row) => (
                    <tr key={row.row}>
                      <td className="excel-row-number">{row.row}</td>
                      {columns.map((column) => (
                        <td key={column}>{cellText(row.cells[column])}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {result.kind === "filter" && result.rows.length === 0 && (
            <p className="excel-none">没有符合条件的行。</p>
          )}

          {result.kind === "aggregate" && result.groups.length > 0 && (
            <div className="excel-table-wrap">
              <table className="excel-table">
                <thead>
                  <tr>
                    <th>分组</th>
                    <th>数值</th>
                    <th>行数</th>
                  </tr>
                </thead>
                <tbody>
                  {result.groups.map((group) => (
                    <tr key={group.key}>
                      <td>{group.key}</td>
                      <td className="excel-group-value">{formatNumber(group.value)}</td>
                      <td>{group.count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}

      {history && history.items.length > 0 && (
        <section aria-label="查数历史" className="task-panel excel-history-panel">
          <div className="panel-heading">
            <h2>查数历史</h2>
            <span className="worklog-composer-hint">共 {history.total} 条</span>
          </div>
          <div className="excel-history-list">
            {history.items.map((item) => (
              <div className="excel-history-row" key={item.id}>
                <Clock aria-hidden="true" size={14} />
                <span className="excel-history-question">{item.question}</span>
                <span className={`excel-kind-badge excel-kind-${KIND_META[item.kind].tone}`}>
                  {KIND_META[item.kind].label}
                </span>
                <span className="excel-history-file">{item.file_name}</span>
                <span className="excel-history-time">{formatTime(item.created_at)}</span>
              </div>
            ))}
          </div>
        </section>
      )}

      {!result && (history === null || history.items.length === 0) && (
        <section className="empty-card" aria-labelledby="excel-empty-title">
          <Table2 aria-hidden="true" size={24} />
          <h2 id="excel-empty-title">选一个工作簿，用一句话查数</h2>
          <p>
            本地只读查询，不会修改 Excel 文件；问法越具体（列名 + 条件），结果越准。
            <ShieldQuestion aria-hidden="true" size={13} /> 理解不了时只说明原因，不给出编造数字。
          </p>
          <HelpLink topic="excel" />
        </section>
      )}
    </div>
  );
}
