import {
  AlertTriangle,
  CheckCircle2,
  Combine,
  Copy,
  Download,
  FileImage,
  FileSpreadsheet,
  FileText,
  FolderOpen,
  Layers,
  LoaderCircle,
  Minimize2,
  RefreshCw,
  Scissors,
  ShieldCheck,
  Undo2,
  Upload,
  Wand2,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState, type ComponentType } from "react";

import type {
  RenameApplyResult,
  RenameOperationSummary,
  RenamePreview,
  RenamePreviewItem,
  RenameRule,
  RenameUndoResult,
  ScanCorrectionResult,
  ToolResult,
} from "../../api/types";
import { ConfirmDialog } from "../../components/ConfirmDialog";

export interface FileToolsApi {
  mergePdfs?(paths: string[], outputName?: string): Promise<ToolResult>;
  splitPdf?(path: string, outputName?: string): Promise<ToolResult>;
  compressPdf?(path: string, outputName?: string): Promise<ToolResult>;
  pdfToWord?(path: string, outputName?: string): Promise<ToolResult>;
  imageToText?(path: string, outputName?: string): Promise<ToolResult>;
  pdfTableToExcel?(path: string, outputName?: string): Promise<ToolResult>;
  correctScan?(
    path: string,
    outputName?: string,
    extraRules?: { wrong: string; right: string }[],
  ): Promise<ScanCorrectionResult>;
  previewBatchRename?(paths: string[], rule: RenameRule): Promise<RenamePreview>;
  applyBatchRename?(
    paths: string[],
    rule: RenameRule,
  ): Promise<RenameApplyResult>;
  undoBatchRename?(renameId: string): Promise<RenameUndoResult>;
  listBatchRenameOperations?(limit?: number): Promise<RenameOperationSummary[]>;
  listToolResults?(limit?: number): Promise<ToolResult[]>;
  openLocalFile?(path: string): Promise<void>;
  revealInExplorer?(path: string): Promise<void>;
}

type ToolId =
  | "merge_pdf"
  | "split_pdf"
  | "compress_pdf"
  | "pdf_to_word"
  | "image_to_text"
  | "pdf_table_to_excel"
  | "scan_correct"
  | "batch_rename";

interface ToolDefinition {
  id: ToolId;
  label: string;
  hint: string;
  icon: ComponentType<{ size?: number; "aria-hidden"?: boolean | "true" }>;
  color: string;
  accepts: string;
  multiple: boolean;
  available: boolean;
  note?: string;
}

const TOOLS: ToolDefinition[] = [
  {
    id: "merge_pdf",
    label: "合并 PDF",
    hint: "多个文件合成一个",
    icon: Combine,
    color: "#0a84ff",
    accepts: ".pdf",
    multiple: true,
    available: true,
  },
  {
    id: "split_pdf",
    label: "拆分 PDF",
    hint: "按页拆成多个文件",
    icon: Scissors,
    color: "#5e5ce6",
    accepts: ".pdf",
    multiple: false,
    available: true,
  },
  {
    id: "compress_pdf",
    label: "压缩 PDF",
    hint: "尽量减小文件大小",
    icon: Minimize2,
    color: "#34c759",
    accepts: ".pdf",
    multiple: false,
    available: true,
  },
  {
    id: "pdf_to_word",
    label: "PDF 转 Word",
    hint: "生成可编辑文字版",
    icon: FileText,
    color: "#ff9500",
    accepts: ".pdf",
    multiple: false,
    available: true,
  },
  {
    id: "image_to_text",
    label: "图片转文字",
    hint: "识别截图和扫描件",
    icon: FileImage,
    color: "#ff375f",
    accepts: ".png,.jpg,.jpeg,.bmp,.webp",
    multiple: false,
    available: true,
  },
  {
    id: "pdf_table_to_excel",
    label: "提取表格",
    hint: "PDF 文字提取到 Excel",
    icon: FileSpreadsheet,
    color: "#32ade6",
    accepts: ".pdf",
    multiple: false,
    available: true,
  },
  {
    id: "scan_correct",
    label: "扫描件纠错",
    hint: "识别并纠正 OCR 错字",
    icon: Wand2,
    color: "#bf5af2",
    accepts: ".png,.jpg,.jpeg,.bmp,.webp,.pdf",
    multiple: false,
    available: true,
  },
  {
    id: "batch_rename",
    label: "批量重命名",
    hint: "先预览，再确认，可撤销",
    icon: Layers,
    color: "#8e8e93",
    accepts: "",
    multiple: true,
    available: true,
  },
];

const DEFAULT_RENAME_RULE: RenameRule = {
  find: "",
  replace: "",
  prefix: "",
  suffix: "",
  numbering: false,
  number_start: 1,
  number_step: 1,
  number_digits: 2,
  number_position: "suffix",
  number_separator: "_",
  date_prefix: false,
  date_format: "%Y%m%d",
  date_source: "modified",
  case: "keep",
  collapse_spaces: true,
};

const SCAN_RULES_STORAGE_KEY = "mkb.tools.scan-rules";

/** 把多行「错字=正字」文本解析成后端要的纠错规则，忽略空行和 # 注释。 */
export function parseCorrectionRules(text: string): { wrong: string; right: string }[] {
  const rules: { wrong: string; right: string }[] = [];
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const parts = line.split(/=>|->|→|=|＝/);
    if (parts.length < 2) continue;
    const wrong = parts[0].trim().slice(0, 80);
    const right = parts.slice(1).join("=").trim().slice(0, 80);
    if (!wrong) continue;
    rules.push({ wrong, right });
    if (rules.length >= 50) break;
  }
  return rules;
}

const TOOL_LABELS: Record<string, string> = {
  merge_pdf: "合并 PDF",
  split_pdf: "拆分 PDF",
  compress_pdf: "压缩 PDF",
  pdf_to_word: "PDF 转 Word",
  image_to_text: "图片转文字",
  pdf_table_to_excel: "提取表格",
  scan_correct: "扫描件纠错",
  batch_rename: "批量重命名",
};

const KIND_LABELS: Record<string, string> = {
  characters: "异常字符",
  fullwidth: "全角字母/数字",
  whitespace: "多余空格",
  punctuation: "标点格式",
  common_error: "常见错字",
  extra_rule: "自定义词表",
  repeated_header: "重复页眉页脚",
};

function formatBytes(bytes: number): string {
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

function fileName(path: string): string {
  return path.split(/[\\/]/).pop() || path;
}

function folderName(path: string): string {
  const index = Math.max(path.lastIndexOf("\\"), path.lastIndexOf("/"));
  return index > 0 ? path.slice(0, index) : path;
}

function errorText(error: unknown, fallback: string): string {
  if (
    error &&
    typeof error === "object" &&
    "message" in error &&
    typeof (error as { message?: unknown }).message === "string" &&
    (error as { message: string }).message
  ) {
    return (error as { message: string }).message;
  }
  return fallback;
}

export function FileToolsPage({
  api,
  onPickFiles,
}: {
  api: FileToolsApi;
  onPickFiles?: () => Promise<string[]>;
}) {
  const [tool, setTool] = useState<ToolDefinition>(TOOLS[0]);
  const [files, setFiles] = useState<string[]>([]);
  const [outputName, setOutputName] = useState("");
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<ToolResult | null>(null);
  const [scanResult, setScanResult] = useState<ScanCorrectionResult | null>(null);
  const [recent, setRecent] = useState<ToolResult[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [renameRule, setRenameRule] = useState<RenameRule>(DEFAULT_RENAME_RULE);
  const [renamePreview, setRenamePreview] = useState<RenamePreview | null>(null);
  const [renameApplied, setRenameApplied] = useState<RenameApplyResult | null>(null);
  const [renameUndo, setRenameUndo] = useState<RenameUndoResult | null>(null);
  const [renameBusy, setRenameBusy] = useState(false);
  const [confirmRename, setConfirmRename] = useState(false);
  const [renameHistory, setRenameHistory] = useState<RenameOperationSummary[]>([]);
  const [scanRules, setScanRules] = useState(
    () => localStorage.getItem(SCAN_RULES_STORAGE_KEY) ?? "",
  );

  const loadRecent = useCallback(async () => {
    if (!api.listToolResults) return;
    try {
      setRecent(await api.listToolResults(8));
    } catch {
      // 最近结果读不到不影响使用工具。
    }
  }, [api]);

  const loadRenameHistory = useCallback(async () => {
    if (!api.listBatchRenameOperations) return;
    try {
      setRenameHistory(await api.listBatchRenameOperations(6));
    } catch {
      // 历史读不到不影响预览和执行。
    }
  }, [api]);

  useEffect(() => {
    void loadRecent();
    void loadRenameHistory();
  }, [loadRecent, loadRenameHistory]);

  function updateScanRules(text: string) {
    setScanRules(text);
    try {
      localStorage.setItem(SCAN_RULES_STORAGE_KEY, text);
    } catch {
      // 隐私模式下写入失败，规则仍在本次会话可用。
    }
  }

  const selectedLabel = useMemo(() => {
    if (files.length === 0) return "还没有选择文件";
    if (files.length === 1) return fileName(files[0]);
    return `${fileName(files[0])} 等 ${files.length} 个文件`;
  }, [files]);

  const scanRuleCount = useMemo(() => parseCorrectionRules(scanRules).length, [scanRules]);

  function chooseTool(next: ToolDefinition) {
    setTool(next);
    setFiles([]);
    setResult(null);
    setScanResult(null);
    setError("");
    setNotice(next.available ? "" : next.note ?? "这个工具暂未开放。");
    setOutputName("");
    setRenamePreview(null);
    setRenameApplied(null);
    setRenameUndo(null);
  }

  async function pickFiles() {
    if (!onPickFiles) return;
    try {
      const paths = await onPickFiles();
      if (paths.length === 0) return;
      setFiles(tool.multiple ? paths : paths.slice(0, 1));
      setResult(null);
      setScanResult(null);
      setRenamePreview(null);
      setRenameApplied(null);
      setRenameUndo(null);
      setError("");
    } catch {
      setError("选择文件失败，请重试。");
    }
  }

  async function run() {
    setError("");
    setResult(null);
    setScanResult(null);
    if (!tool.available) {
      setError(tool.note ?? "这个工具暂未开放。");
      return;
    }
    if (tool.id === "batch_rename") {
      await previewRename();
      return;
    }
    if (files.length === 0) {
      setError("请先选择要处理的文件。");
      return;
    }
    if (tool.multiple && files.length < 2) {
      setError("这个工具至少需要两个文件。");
      return;
    }
    setRunning(true);
    try {
      let output: ToolResult | undefined;
      if (tool.id === "merge_pdf") output = await api.mergePdfs?.(files, outputName);
      else if (tool.id === "split_pdf") output = await api.splitPdf?.(files[0], outputName);
      else if (tool.id === "compress_pdf") output = await api.compressPdf?.(files[0], outputName);
      else if (tool.id === "pdf_to_word") output = await api.pdfToWord?.(files[0], outputName);
      else if (tool.id === "image_to_text") output = await api.imageToText?.(files[0], outputName);
      else if (tool.id === "pdf_table_to_excel") output = await api.pdfTableToExcel?.(files[0], outputName);
      else if (tool.id === "scan_correct") {
        const corrected = await api.correctScan?.(
          files[0],
          outputName,
          parseCorrectionRules(scanRules),
        );
        if (!corrected) throw new Error("unavailable");
        setScanResult(corrected);
        setResult(corrected.job);
        setNotice(
          corrected.processed_pages < corrected.page_count
            ? corrected.job.message
            : "",
        );
        await loadRecent();
        return;
      }
      if (!output) throw new Error("unavailable");
      setResult(output);
      setNotice(output.message);
      await loadRecent();
    } catch (caught) {
      setError(errorText(caught, "处理失败。请确认文件没有损坏，或换一个文件再试。"));
    } finally {
      setRunning(false);
    }
  }

  function updateRenameRule(patch: Partial<RenameRule>) {
    setRenameRule((current) => ({ ...current, ...patch }));
    setRenamePreview(null);
    setRenameApplied(null);
    setRenameUndo(null);
    setError("");
  }

  async function previewRename() {
    if (!api.previewBatchRename) return;
    if (files.length === 0) {
      setError("请先选择要重命名的文件。");
      return;
    }
    setRenameBusy(true);
    setError("");
    setRenameApplied(null);
    setRenameUndo(null);
    try {
      const preview = await api.previewBatchRename(files, renameRule);
      setRenamePreview(preview);
      setNotice(
        preview.can_apply
          ? `预览完成：${preview.ready_count} 个文件可以重命名。`
          : "没有可重命名的文件，请检查冲突或调整规则。",
      );
    } catch (caught) {
      setError(errorText(caught, "生成预览失败，请稍后重试。"));
    } finally {
      setRenameBusy(false);
    }
  }

  async function applyRename() {
    if (!api.applyBatchRename) return;
    setRenameBusy(true);
    setError("");
    try {
      const applied = await api.applyBatchRename(files, renameRule);
      setRenameApplied(applied);
      setRenamePreview(null);
      setNotice("");
      setFiles([]);
      await loadRecent();
      await loadRenameHistory();
    } catch (caught) {
      setError(errorText(caught, "重命名失败，请稍后重试。"));
    } finally {
      setRenameBusy(false);
    }
  }

  async function undoRename() {
    if (!api.undoBatchRename || !renameApplied) return;
    setRenameBusy(true);
    setError("");
    try {
      const undone = await api.undoBatchRename(renameApplied.rename_id);
      setRenameUndo(undone);
      setRenameApplied(null);
      setNotice("");
      await loadRecent();
      await loadRenameHistory();
    } catch (caught) {
      setError(errorText(caught, "撤销失败，请稍后重试。"));
    } finally {
      setRenameBusy(false);
    }
  }

  async function undoHistory(renameId: string) {
    if (!api.undoBatchRename) return;
    setRenameBusy(true);
    setError("");
    try {
      const undone = await api.undoBatchRename(renameId);
      setRenameUndo(undone);
      setNotice(undone.message);
      await loadRecent();
      await loadRenameHistory();
    } catch (caught) {
      setError(errorText(caught, "撤销失败，请稍后重试。"));
      await loadRenameHistory();
    } finally {
      setRenameBusy(false);
    }
  }

  async function copyScanText() {
    if (!scanResult) return;
    try {
      await navigator.clipboard.writeText(scanResult.correction.corrected_text);
      setNotice("已复制纠错后的全文。");
    } catch {
      setError("复制失败，请打开结果文件后手动复制。");
    }
  }

  return (
    <div className="page-stack tools-page">
      <header className="workspace-header">
        <div>
          <p className="eyebrow">文件只读，结果另存</p>
          <h1>文件工具箱</h1>
        </div>
        <div className="toolbar-actions">
          <span className="status-pill">
            <ShieldCheck aria-hidden="true" size={14} /> 原文件不会被改动
          </span>
          <button className="secondary-button compact-button" onClick={() => void loadRecent()} type="button">
            <RefreshCw aria-hidden="true" size={15} /> 刷新
          </button>
        </div>
      </header>

      <section className="tool-dropzone">
        <span className="tool-dropzone-icon">
          <Upload aria-hidden="true" size={24} />
        </span>
        <div>
          <strong>{selectedLabel}</strong>
          <p>
            选择文件后，再点下方工具。支持 PDF、Word、Excel、图片与扫描件；处理结果保存在 MKB 数据目录。
          </p>
        </div>
        <button className="primary-button" disabled={!onPickFiles} onClick={() => void pickFiles()} type="button">
          <FolderOpen aria-hidden="true" size={16} /> 选择文件
        </button>
      </section>

      {files.length > 0 && (
        <section className="tool-file-list" aria-label="已选择的文件">
          {files.map((path) => (
            <div className="tool-file-chip" key={path} title={path}>
              <FileText aria-hidden="true" size={14} />
              <span>
                <strong>{fileName(path)}</strong>
                <small>{folderName(path)}</small>
              </span>
              <button
                aria-label={`移除 ${fileName(path)}`}
                className="icon-button"
                onClick={() => setFiles((items) => items.filter((item) => item !== path))}
                type="button"
              >
                <X aria-hidden="true" size={14} />
              </button>
            </div>
          ))}
        </section>
      )}

      <div className="tool-grid" aria-label="可用工具">
        {TOOLS.map((item) => {
          const Icon = item.icon;
          return (
            <button
              className={`tool-card${tool.id === item.id ? " is-active" : ""}${item.available ? "" : " is-disabled"}`}
              key={item.id}
              onClick={() => chooseTool(item)}
              title={item.available ? item.hint : item.note}
              type="button"
            >
              <span className="tool-card-icon" style={{ background: item.color }}>
                <Icon aria-hidden="true" size={19} />
              </span>
              <span>
                <strong>{item.label}</strong>
                <small>{item.available ? item.hint : "即将开放"}</small>
              </span>
            </button>
          );
        })}
      </div>

      <section className="task-panel tool-runner" aria-labelledby="tool-runner-title">
        <div className="panel-heading">
          <div>
            <h2 id="tool-runner-title">{tool.label}</h2>
            <p>{tool.available ? tool.hint : tool.note}</p>
          </div>
        </div>
        <div className="tool-runner-body">
          {tool.available ? (
            tool.id === "batch_rename" ? (
              <RenameRunner
                applied={renameApplied}
                busy={renameBusy}
                files={files}
                history={renameHistory}
                onChange={updateRenameRule}
                onPreview={() => void previewRename()}
                onRequestApply={() => setConfirmRename(true)}
                onUndo={() => void undoRename()}
                onUndoHistory={(renameId) => void undoHistory(renameId)}
                preview={renamePreview}
                rule={renameRule}
                undo={renameUndo}
              />
            ) : (
              <>
                {tool.id === "scan_correct" && (
                  <label className="tool-output-name scan-rules-field">
                    自定义词表（可选）
                    <textarea
                      onChange={(event) => updateScanRules(event.target.value)}
                      placeholder={"每行一条：错字=正字\n例如：己经=已经\n空值表示删除：某公司="}
                      rows={3}
                      value={scanRules}
                    />
                    <small className="muted-text">
                      {scanRuleCount > 0
                        ? `已启用 ${scanRuleCount} 条自定义规则；`
                        : ""}
                      先按内置规则纠错，再套用词表；词表只保存在本机浏览器。
                    </small>
                  </label>
                )}
                <label className="tool-output-name">
                  结果文件名（可选）
                  <input
                    onChange={(event) => setOutputName(event.target.value)}
                    placeholder={`例如：${tool.id === "merge_pdf" ? "项目资料汇总" : "处理结果"}`}
                    value={outputName}
                  />
                </label>
                <button
                  className="primary-button"
                  disabled={running || files.length === 0}
                  onClick={() => void run()}
                  type="button"
                >
                  {running ? <LoaderCircle aria-hidden="true" className="spin" size={16} /> : <Wand2 aria-hidden="true" size={16} />}
                  {running ? "正在处理…" : tool.id === "scan_correct" ? "识别并纠错" : "开始处理"}
                </button>
              </>
            )
          ) : (
            <p className="muted-text">{tool.note}</p>
          )}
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
          {tool.id === "scan_correct" && scanResult && (
            <ScanResultPanel
              api={api}
              onCopy={() => void copyScanText()}
              result={scanResult}
            />
          )}
          {tool.id !== "batch_rename" && !(tool.id === "scan_correct" && scanResult) && result?.output_path && (
            <div className="tool-result" role="status">
              <span className="tool-result-icon"><FileText aria-hidden="true" size={18} /></span>
              <span>
                <strong>{result.output_name ?? "处理结果"}</strong>
                <small>
                  {formatBytes(result.size_bytes)} · {result.message}
                </small>
              </span>
              <button
                className="secondary-button compact-button"
                onClick={() => void api.openLocalFile?.(result.output_path!)}
                type="button"
              >
                <Download aria-hidden="true" size={15} /> 打开结果
              </button>
              <button
                className="text-button"
                onClick={() => void api.revealInExplorer?.(result.output_path!)}
                type="button"
              >
                <FolderOpen aria-hidden="true" size={14} /> 所在文件夹
              </button>
            </div>
          )}
          <p className="tool-safety">
            <ShieldCheck aria-hidden="true" size={13} /> 原文件只读；结果写入 MKB 数据目录的 toolbox 文件夹，不会覆盖你的文件。
          </p>
        </div>
      </section>

      {recent.length > 0 && (
        <section className="task-panel tool-recent" aria-labelledby="tool-recent-title">
          <div className="panel-heading">
            <div>
              <h2 id="tool-recent-title">最近处理</h2>
              <p>只显示 MKB 生成的结果，原文件仍在原处。</p>
            </div>
          </div>
          <ul>
            {recent.map((item) => (
              <li key={item.id}>
                <FileText aria-hidden="true" size={15} />
                <span>
                  <strong>{item.output_name ?? TOOL_LABELS[item.tool] ?? item.tool}</strong>
                  <small>
                    {item.output_path
                      ? `${formatBytes(item.size_bytes)} · ${new Date(item.created_at).toLocaleString("zh-CN")}`
                      : `${item.message} · ${new Date(item.created_at).toLocaleString("zh-CN")}`}
                  </small>
                </span>
                {item.output_path && (
                  <>
                    <button className="text-button" onClick={() => void api.openLocalFile?.(item.output_path!)} type="button">
                      打开
                    </button>
                    <button
                      className="text-button"
                      onClick={() => void api.revealInExplorer?.(item.output_path!)}
                      type="button"
                    >
                      文件夹
                    </button>
                  </>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}

      {confirmRename && renamePreview && (
        <ConfirmDialog
          title="确认批量重命名"
          message={`将重命名 ${renamePreview.ready_count} 个文件，文件名会立即改变。执行后可以在下方一键撤销。`}
          confirmLabel="确认重命名"
          onCancel={() => setConfirmRename(false)}
          onConfirm={() => {
            setConfirmRename(false);
            void applyRename();
          }}
        />
      )}
    </div>
  );
}

function RenameRunner({
  applied,
  busy,
  files,
  history,
  onChange,
  onPreview,
  onRequestApply,
  onUndo,
  onUndoHistory,
  preview,
  rule,
  undo,
}: {
  applied: RenameApplyResult | null;
  busy: boolean;
  files: string[];
  history: RenameOperationSummary[];
  onChange: (patch: Partial<RenameRule>) => void;
  onPreview: () => void;
  onRequestApply: () => void;
  onUndo: () => void;
  onUndoHistory: (renameId: string) => void;
  preview: RenamePreview | null;
  rule: RenameRule;
  undo: RenameUndoResult | null;
}) {
  return (
    <>
      <div className="rename-rule-grid">
        <label>
          查找
          <input
            onChange={(event) => onChange({ find: event.target.value })}
            placeholder="例如：扫描件"
            value={rule.find}
          />
        </label>
        <label>
          替换为
          <input
            onChange={(event) => onChange({ replace: event.target.value })}
            placeholder="留空表示删除"
            value={rule.replace}
          />
        </label>
        <label>
          前缀
          <input
            onChange={(event) => onChange({ prefix: event.target.value })}
            placeholder="例如：2026_"
            value={rule.prefix}
          />
        </label>
        <label>
          后缀
          <input
            onChange={(event) => onChange({ suffix: event.target.value })}
            placeholder="扩展名之前，例如：_终稿"
            value={rule.suffix}
          />
        </label>
      </div>

      <div className="rename-options">
        <label className="rename-check">
          <input
            checked={rule.numbering}
            onChange={(event) => onChange({ numbering: event.target.checked })}
            type="checkbox"
          />
          添加序号
        </label>
        {rule.numbering && (
          <>
            <label>
              起始
              <input
                min={1}
                onChange={(event) => onChange({ number_start: Number(event.target.value) || 1 })}
                type="number"
                value={rule.number_start}
              />
            </label>
            <label>
              位数
              <input
                max={6}
                min={1}
                onChange={(event) => onChange({ number_digits: Number(event.target.value) || 2 })}
                type="number"
                value={rule.number_digits}
              />
            </label>
            <label>
              步长
              <input
                max={9999}
                min={1}
                onChange={(event) => onChange({ number_step: Number(event.target.value) || 1 })}
                type="number"
                value={rule.number_step}
              />
            </label>
            <label>
              分隔符
              <input
                maxLength={8}
                onChange={(event) => onChange({ number_separator: event.target.value })}
                placeholder="_"
                value={rule.number_separator}
              />
            </label>
            <label>
              位置
              <select
                onChange={(event) => onChange({ number_position: event.target.value as RenameRule["number_position"] })}
                value={rule.number_position}
              >
                <option value="suffix">名称后</option>
                <option value="prefix">名称前</option>
              </select>
            </label>
          </>
        )}
        <label className="rename-check">
          <input
            checked={rule.date_prefix}
            onChange={(event) => onChange({ date_prefix: event.target.checked })}
            type="checkbox"
          />
          日期前缀
        </label>
        {rule.date_prefix && (
          <>
            <label>
              日期格式
              <input
                maxLength={20}
                onChange={(event) => onChange({ date_format: event.target.value || "%Y%m%d" })}
                placeholder="%Y%m%d"
                value={rule.date_format}
              />
            </label>
            <label>
              日期来源
              <select
                onChange={(event) => onChange({ date_source: event.target.value as RenameRule["date_source"] })}
                value={rule.date_source}
              >
                <option value="modified">文件修改日期</option>
                <option value="today">今天</option>
              </select>
            </label>
          </>
        )}
        <label>
          大小写
          <select
            onChange={(event) => onChange({ case: event.target.value as RenameRule["case"] })}
            value={rule.case}
          >
            <option value="keep">保持不变</option>
            <option value="lower">全部小写</option>
            <option value="upper">全部大写</option>
          </select>
        </label>
      </div>

      <div className="tool-runner-actions">
        <span className="muted-text">
          扩展名自动保留；前缀/后缀在扩展名前应用，原文件内容不会改变。
        </span>
        <button
          className="secondary-button"
          disabled={busy || files.length === 0}
          onClick={onPreview}
          type="button"
        >
          {busy ? <LoaderCircle aria-hidden="true" className="spin" size={15} /> : <RefreshCw aria-hidden="true" size={15} />}
          预览新名称
        </button>
        <button
          className="primary-button"
          disabled={busy || !preview?.can_apply}
          onClick={onRequestApply}
          type="button"
        >
          {busy ? <LoaderCircle aria-hidden="true" className="spin" size={15} /> : <Layers aria-hidden="true" size={15} />}
          确认重命名
        </button>
      </div>

      {preview && <RenamePreviewTable preview={preview} />}

      {applied && (
        <div className="tool-result rename-result" role="status">
          <span className="tool-result-icon"><CheckCircle2 aria-hidden="true" size={18} /></span>
          <span>
            <strong>{applied.message}</strong>
            <small>
              已重命名 {applied.renamed_count} 个，跳过 {applied.skipped_count} 个，失败 {applied.failed_count} 个。
            </small>
          </span>
          <button
            className="secondary-button compact-button"
            disabled={busy || applied.renamed_count === 0}
            onClick={onUndo}
            type="button"
          >
            <Undo2 aria-hidden="true" size={15} /> 撤销本次重命名
          </button>
        </div>
      )}

      {undo && (
        <p className="inline-message" role="status">
          {undo.message}
        </p>
      )}

      {history.length > 0 && (
        <div className="rename-history" aria-label="最近重命名">
          <p className="rename-history-title">最近重命名</p>
          <ul>
            {history.map((item) => (
              <li key={item.id}>
                <span>
                  <strong>
                    {item.file_count} 个文件 · {new Date(item.created_at).toLocaleString("zh-CN")}
                  </strong>
                  <small title={item.folder}>
                    {item.names.join("、")}
                    {item.file_count > item.names.length ? " 等" : ""} · {item.folder}
                  </small>
                </span>
                {item.undone ? (
                  <span className="rename-status is-unchanged">已撤销</span>
                ) : (
                  <button
                    className="text-button"
                    disabled={busy}
                    onClick={() => onUndoHistory(item.id)}
                    type="button"
                  >
                    <Undo2 aria-hidden="true" size={14} /> 撤销
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      <p className="tool-safety">
        <ShieldCheck aria-hidden="true" size={13} /> 只改文件名，不移动目录、不改内容；有冲突或非法名称时会跳过，绝不覆盖已有文件。
      </p>
    </>
  );
}

function RenamePreviewTable({ preview }: { preview: RenamePreview }) {
  return (
    <div className="rename-preview" aria-label="重命名预览">
      <div className="rename-preview-summary">
        <span>共 {preview.items.length} 个文件</span>
        <span className="rename-ok">可重命名 {preview.ready_count}</span>
        {preview.conflict_count > 0 && (
          <span className="rename-warn">
            <AlertTriangle aria-hidden="true" size={13} /> 冲突 {preview.conflict_count}
          </span>
        )}
        {preview.invalid_count > 0 && (
          <span className="rename-warn">
            <AlertTriangle aria-hidden="true" size={13} /> 不可用 {preview.invalid_count}
          </span>
        )}
        {preview.unchanged_count > 0 && <span>无变化 {preview.unchanged_count}</span>}
      </div>
      <table>
        <thead>
          <tr>
            <th scope="col">原文件名</th>
            <th scope="col">新文件名</th>
            <th scope="col">状态</th>
          </tr>
        </thead>
        <tbody>
          {preview.items.map((item) => (
            <tr key={item.source_path}>
              <td title={item.source_path}>{item.original_name}</td>
              <td title={item.new_name}>{item.new_name || "—"}</td>
              <td>
                <span className={`rename-status is-${item.status}`}>
                  {statusLabel(item)}
                </span>
                {item.reason && <small className="rename-reason">{item.reason}</small>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function statusLabel(item: RenamePreviewItem): string {
  if (item.status === "ready") return "可重命名";
  if (item.status === "unchanged") return "无变化";
  if (item.status === "conflict") return "冲突";
  return "不可用";
}

function ScanResultPanel({
  api,
  onCopy,
  result,
}: {
  api: FileToolsApi;
  onCopy: () => void;
  result: ScanCorrectionResult;
}) {
  const { correction } = result;
  const visibleChanges = correction.changes.slice(0, 50);
  return (
    <div className="scan-result">
      <div className="scan-result-head">
        <span className="status-pill">
          <Wand2 aria-hidden="true" size={13} />
          {result.source_kind === "pdf"
            ? `PDF · ${result.processed_pages}/${result.page_count} 页`
            : "图片扫描件"}
        </span>
        <span>
          识别 {correction.stats.characters_before} 字 · 修正 {correction.stats.changed_lines} 行
        </span>
        <button className="text-button" onClick={onCopy} type="button">
          <Copy aria-hidden="true" size={14} /> 复制全文
        </button>
      </div>
      <textarea
        aria-label="纠错后的文字"
        className="scan-text"
        readOnly
        value={correction.corrected_text}
      />
      <div className="tool-runner-actions">
        {result.job.output_path && (
          <>
            <button
              className="secondary-button compact-button"
              onClick={() => void api.openLocalFile?.(result.job.output_path!)}
              type="button"
            >
              <Download aria-hidden="true" size={15} /> 打开 TXT
            </button>
            <button
              className="text-button"
              onClick={() => void api.revealInExplorer?.(result.job.output_path!)}
              type="button"
            >
              <FolderOpen aria-hidden="true" size={14} /> 所在文件夹
            </button>
          </>
        )}
      </div>
      {correction.changes.length > 0 ? (
        <details className="scan-changes">
          <summary>查看 {correction.changes.length} 处修正</summary>
          <ul>
            {visibleChanges.map((change, index) => (
              <li key={`${change.line}-${index}`}>
                <span className="scan-change-line">
                  {change.line > 0 ? `第 ${change.line} 行` : "页眉页脚"}
                </span>
                <span className="scan-change-kinds">
                  {change.kinds.map((kind) => KIND_LABELS[kind] ?? kind).join("、")}
                </span>
                <code>{change.before || "（空）"}</code>
                <span aria-hidden="true">→</span>
                <code>{change.after || "（删除）"}</code>
              </li>
            ))}
          </ul>
          {correction.changes.length > visibleChanges.length && (
            <p className="muted-text">
              还有 {correction.changes.length - visibleChanges.length} 处，完整结果见保存的 TXT。
            </p>
          )}
        </details>
      ) : (
        <p className="muted-text">识别结果没有发现可自动修正的问题，可以直接使用。</p>
      )}
    </div>
  );
}
