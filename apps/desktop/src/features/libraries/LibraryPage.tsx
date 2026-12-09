import { ExternalLink, FilePlus2, FolderInput, FolderOpen, FolderSearch, Library, Pencil, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";

import { sourceFileUrl } from "../../api/fetch-transport";
import { DialogBackdrop } from "../../components/DialogBackdrop";
import { CircleCheckbox, ChipOption } from "../../components/CheckCircle";
import { Pagination } from "../../components/Pagination";
import { InfoHint } from "../../components/InfoHint";
import { OriginalPreview, originalFormatFor } from "./OriginalPreview";
import type { DocumentContent, DocumentPage, DocumentScanStatus, DocumentSummary, ImportRoot, Job, JobPage, KnowledgeBase, ScanDrive, ScanResult, ScanRoots } from "../../api/types";

export interface LibraryApi {
  listKnowledgeBases(): Promise<KnowledgeBase[]>;
  listDocuments(id: string, page?: number, pageSize?: number): Promise<DocumentPage>;
  createKnowledgeBase(name: string, color: string): Promise<KnowledgeBase>;
  renameKnowledgeBase(id: string, name: string): Promise<KnowledgeBase>;
  deleteKnowledgeBase(id: string): Promise<void>;
  enqueueImport(id: string, paths: string[], recursive?: boolean): Promise<Job>;
  listJobs(page?: number, pageSize?: number): Promise<JobPage>;
  getDocumentContent(documentId: string): Promise<DocumentContent>;
  deleteDocument(documentId: string): Promise<void>;
  getSourcePath(documentId: string): Promise<string>;
  revealInExplorer(path: string): Promise<void>;
  openSourceFile(documentId: string): Promise<void>;
  listScanRoots(): Promise<ScanRoots>;
  scanDocuments(roots: string[]): Promise<ScanResult>;
  /** 后台扫描：立即返回，之后轮询 getDocumentScan。 */
  startDocumentScan(roots: string[]): Promise<DocumentScanStatus>;
  getDocumentScan(): Promise<DocumentScanStatus>;
  cancelDocumentScan(): Promise<DocumentScanStatus>;
  listImportRoots(knowledgeBaseId: string): Promise<ImportRoot[]>;
  removeImportRoot(rootId: string): Promise<void>;
}

interface LibraryPageProps {
  api: LibraryApi;
  onPickFiles(): Promise<string[]>;
  onPickDirectory(): Promise<string | null>;
  onUploadFiles?(files: File[]): Promise<string[]>;
  onOpenTasks(): void;
  /** 递增令牌：外部（扫描完成通知）请求直接打开扫描弹窗并展示上次结果。 */
  openScanSignal?: number;
}

const emptyPage: DocumentPage = { items: [], total: 0, page: 1, page_size: 20 };

function formatSize(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

export function LibraryPage({ api, onPickDirectory, onPickFiles, onUploadFiles, onOpenTasks, openScanSignal }: LibraryPageProps) {
  const [libraries, setLibraries] = useState<KnowledgeBase[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [documents, setDocuments] = useState<DocumentPage>(emptyPage);
  const [importRoots, setImportRoots] = useState<ImportRoot[]>([]);
  const [documentPage, setDocumentPage] = useState(1);
  const [dialog, setDialog] = useState<"create" | "rename" | "delete" | "scan" | null>(null);
  const [name, setName] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [preview, setPreview] = useState<{ documentId: string; filename: string; content: DocumentContent | null } | null>(null);
  const [pendingDelete, setPendingDelete] = useState<DocumentSummary | null>(null);
  const [scanRunning, setScanRunning] = useState(false);

  const selected = libraries.find((item) => item.id === selectedId) ?? null;
  const refreshTimer = useRef<number | null>(null);

  useEffect(() => () => {
    if (refreshTimer.current !== null) window.clearInterval(refreshTimer.current);
  }, []);

  // 通知「查看」：直接打开扫描弹窗，弹窗会自动载入最近一次扫描结果。
  useEffect(() => {
    if (openScanSignal) setDialog("scan");
  }, [openScanSignal]);

  // 后台扫描可能不在弹窗里（关掉窗口继续跑）：页面上自己轮询状态，
  // 让工具栏按钮上的放大镜一直转，提示用户还在扫描。
  useEffect(() => {
    if (dialog === "scan") return; // 弹窗自己轮询，并通过 onScanningChange 同步状态
    let active = true;
    let timer = 0;
    const tick = async () => {
      try {
        const current = await api.getDocumentScan();
        if (!active) return;
        const running = current.state === "SCANNING";
        setScanRunning(running);
        if (running) timer = window.setTimeout(tick, 2000);
      } catch {
        if (active) timer = window.setTimeout(tick, 10000);
      }
    };
    void tick();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [api, dialog]);

  // 导入入队后跟随任务轮询刷新：文档每解析完一个就出现在列表里，
  // 直到任务结束（而不是第一个文档出现就停，否则批量导入会显示不全）。
  function watchForArrivals(job: Job) {
    const watchedPage = documentPage;
    let attempts = 0;
    if (refreshTimer.current !== null) window.clearInterval(refreshTimer.current);
    const stop = () => {
      if (refreshTimer.current !== null) window.clearInterval(refreshTimer.current);
      refreshTimer.current = null;
    };
    refreshTimer.current = window.setInterval(async () => {
      attempts += 1;
      try {
        const [page, jobs] = await Promise.all([
          api.listDocuments(job.knowledge_base_id, watchedPage),
          api.listJobs(1, 20),
        ]);
        setDocuments(page);
        await refreshLibraryCounts();
        const latest = jobs.items.find((item) => item.id === job.id);
        const done = !latest || ["COMPLETED", "COMPLETED_WITH_ERRORS", "FAILED", "CANCELLED"].includes(latest.status);
        if (done || attempts >= 240) stop();
      } catch {
        stop();
      }
    }, 2500);
  }

  async function refreshLibraryCounts() {
    try {
      setLibraries(await api.listKnowledgeBases());
    } catch {
      // 计数刷新失败不影响文档列表本身。
    }
  }

  useEffect(() => {
    let active = true;
    api.listKnowledgeBases().then((items) => {
      if (!active) return;
      setLibraries(items);
      setSelectedId((current) => current ?? items[0]?.id ?? null);
    }).catch(() => active && setError("文件库暂时无法读取，请稍后重试。"));
    return () => { active = false; };
  }, [api]);

  useEffect(() => { setDocumentPage(1); }, [selectedId]);

  useEffect(() => {
    if (!selectedId) {
      setDocuments(emptyPage);
      return;
    }
    let active = true;
    api.listDocuments(selectedId, documentPage).then((page) => {
      if (!active) return;
      setDocuments(page);
      if (page.items.length === 0 && page.page > 1) {
        const lastPage = Math.max(1, Math.ceil(page.total / Math.max(1, page.page_size)));
        setDocumentPage(lastPage);
      }
    }).catch(() => {
      if (active) setError("文档列表暂时无法读取。" );
    });
    return () => { active = false; };
  }, [api, selectedId, documentPage]);

  useEffect(() => {
    if (!selectedId) { setImportRoots([]); return; }
    let active = true;
    api.listImportRoots(selectedId).then((roots) => { if (active) setImportRoots(roots); })
      .catch(() => { if (active) setError("监测目录暂时无法读取。"); });
    return () => { active = false; };
  }, [api, selectedId]);

  async function submitName(event: FormEvent) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) return;
    setBusy(true);
    setError("");
    try {
      if (dialog === "create") {
        const created = await api.createKnowledgeBase(trimmed, "spruce");
        setLibraries((items) => [...items, created]);
        setSelectedId(created.id);
      } else if (dialog === "rename" && selected) {
        const renamed = await api.renameKnowledgeBase(selected.id, trimmed);
        setLibraries((items) => items.map((item) => item.id === renamed.id ? renamed : item));
      }
      setDialog(null);
      setName("");
    } catch {
      setError("没有保存成功，请检查名称后重试。" );
    } finally {
      setBusy(false);
    }
  }

  async function removeSelected() {
    if (!selected) return;
    setBusy(true);
    try {
      await api.deleteKnowledgeBase(selected.id);
      const remaining = libraries.filter((item) => item.id !== selected.id);
      setLibraries(remaining);
      setSelectedId(remaining[0]?.id ?? null);
      setDialog(null);
    } catch {
      setError("文件库没有删除成功，请稍后重试。" );
    } finally {
      setBusy(false);
    }
  }

  async function importPaths(paths: string[], recursive = false) {
    if (!selected || paths.length === 0) return;
    setBusy(true);
    try {
      const job = await api.enqueueImport(selected.id, paths, recursive);
      if (recursive) setImportRoots(await api.listImportRoots(selected.id));
      setNotice(`已加入导入队列（${paths.length} 个文件）`);
      watchForArrivals(job);
    } catch {
      setError("导入任务创建失败，请重试。" );
    } finally {
      setBusy(false);
    }
  }

  async function importWithPicker(kind: "files" | "directory") {
    const picked = kind === "files" ? await onPickFiles() : await onPickDirectory();
    const paths = Array.isArray(picked) ? picked : picked ? [picked] : [];
    await importPaths(paths, kind === "directory");
  }

  async function stopWatching(root: ImportRoot) {
    try {
      await api.removeImportRoot(root.id);
      setImportRoots((items) => items.filter((item) => item.id !== root.id));
    } catch {
      setError("停止监测没有成功，请稍后重试。");
    }
  }

  // 拖拽文件到窗口任何位置都可以导入：监听挂在 document 上，
  // 避免“落点不在接收区就触发浏览器默认打开文件”的问题。
  const dragDepth = useRef(0);
  useEffect(() => {
    const hasFiles = (event: DragEvent) =>
      Array.from(event.dataTransfer?.types ?? []).includes("Files");
    const onDragEnter = (event: DragEvent) => {
      if (!hasFiles(event) || !onUploadFiles) return;
      event.preventDefault();
      dragDepth.current += 1;
      setDragging(true);
    };
    const onDragOver = (event: DragEvent) => {
      if (!hasFiles(event) || !onUploadFiles) return;
      event.preventDefault();
    };
    const onDragLeave = (event: DragEvent) => {
      if (!hasFiles(event)) return;
      dragDepth.current = Math.max(0, dragDepth.current - 1);
      if (dragDepth.current === 0) setDragging(false);
    };
    const onDrop = (event: DragEvent) => {
      event.preventDefault();
      dragDepth.current = 0;
      setDragging(false);
      const files = Array.from(event.dataTransfer?.files ?? []);
      if (files.length === 0 || !onUploadFiles) return;
      void (async () => {
        if (!selectedId) {
          setError("请先选择一个文件库，再拖入文件。");
          return;
        }
        setBusy(true);
        setError("");
        try {
          const paths = await onUploadFiles(files);
          if (paths.length === 0) throw new Error("upload failed");
          const job = await api.enqueueImport(selectedId, paths, false);
          setNotice(`已上传 ${paths.length} 个文件并加入导入队列`);
          watchForArrivals(job);
        } catch {
          setError("文件上传没有成功，请重试。" );
        } finally {
          setBusy(false);
        }
      })();
    };
    document.addEventListener("dragenter", onDragEnter);
    document.addEventListener("dragover", onDragOver);
    document.addEventListener("dragleave", onDragLeave);
    document.addEventListener("drop", onDrop);
    return () => {
      document.removeEventListener("dragenter", onDragEnter);
      document.removeEventListener("dragover", onDragOver);
      document.removeEventListener("dragleave", onDragLeave);
      document.removeEventListener("drop", onDrop);
    };
  });

  async function openPreview(document: DocumentSummary) {
    setPreview({ documentId: document.id, filename: document.filename, content: null });
    try {
      const content = await api.getDocumentContent(document.id);
      setPreview({ documentId: document.id, filename: document.filename, content });
    } catch {
      setPreview(null);
      setError("文档内容暂时读不出来，请稍后重试。");
    }
  }

  async function openOriginal(documentId: string) {
    try {
      await api.openSourceFile(documentId);
    } catch {
      setError("原文件不存在，它可能已被移动或删除。");
    }
  }

  async function openInExplorer(document: DocumentSummary) {
    try {
      const path = await api.getSourcePath(document.id);
      await api.revealInExplorer(path);
    } catch {
      setError("没有找到原始文件，它可能已被移动或删除。");
    }
  }

  async function confirmDeleteDocument() {
    if (!pendingDelete || !selectedId) return;
    setBusy(true);
    try {
      await api.deleteDocument(pendingDelete.id);
      setPendingDelete(null);
      if (documents.total <= 1 && documentPage > 1) {
        setDocumentPage(documentPage - 1);
      } else {
        setDocuments(await api.listDocuments(selectedId, documentPage));
      }
      await refreshLibraryCounts();
      setNotice("文档已从文件库移除（原始文件不受影响）");
    } catch {
      setError("文档没有删除成功，请稍后重试。" );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="page-stack">
      <header className="workspace-header">
        <div><p className="eyebrow">资料空间</p><h1>文件库</h1><InfoHint text="支持 PDF / Word / Excel / PPT / TXT / Markdown；导入文件夹后会持续自动同步新文件。" topic="first-import" /></div>
        <div className="toolbar-actions">
          <button
            className="secondary-button scan-launch"
            disabled={busy || !selected}
            onClick={() => setDialog("scan")}
            title={scanRunning ? "正在后台扫描，点此查看进度" : undefined}
            type="button"
          >
            <FolderSearch aria-hidden="true" className={scanRunning ? "scan-launch-icon is-scanning" : "scan-launch-icon"} size={17} />
            扫描本机文档
          </button>
          <button className="primary-button compact-button" onClick={() => { setName(""); setDialog("create"); }} type="button">
            <Plus aria-hidden="true" size={17} />新建文件库
          </button>
        </div>
      </header>

      {error && <p className="inline-message error-message" role="alert">{error}</p>}
      {notice && <p className="inline-message success-message" role="status">{notice}，<button className="inline-link" onClick={onOpenTasks} type="button">查看任务</button></p>}

      <div className="library-layout">
        <aside className="library-list" aria-label="文件库列表">
          {libraries.length === 0 ? <div className="mini-empty"><Library aria-hidden="true" /><p>还没有文件库</p></div> : libraries.map((item) => (
            <button className="library-card" data-active={item.id === selectedId} key={item.id} onClick={() => setSelectedId(item.id)} type="button">
              <span className="library-dot" aria-hidden="true" />
              <span><strong>{item.name}</strong><small>{item.document_count} 个文档</small></span>
            </button>
          ))}
        </aside>

        <section className="library-detail" aria-label="文件库内容">
          {selected ? <>
            <div className="detail-toolbar">
              <div><h2>{selected.name}</h2><p>{documents.total} 个已收录文档</p></div>
              <div className="toolbar-actions">
                <button className="secondary-button" disabled={busy} onClick={() => importWithPicker("files")} type="button"><FilePlus2 aria-hidden="true" size={17} />导入文件</button>
                <button className="secondary-button" disabled={busy} onClick={() => importWithPicker("directory")} type="button"><FolderInput aria-hidden="true" size={17} />导入文件夹</button>
                <button aria-label={`重命名${selected.name}`} className="icon-button" onClick={() => { setName(selected.name); setDialog("rename"); }} type="button"><Pencil aria-hidden="true" size={17} /></button>
                <button aria-label={`删除${selected.name}`} className="icon-button danger-button" onClick={() => setDialog("delete")} type="button"><Trash2 aria-hidden="true" size={17} /></button>
              </div>
            </div>
            {importRoots.length > 0 && <section aria-label="监测目录" className="task-panel"><div className="panel-heading"><h3>监测目录</h3><p>目录中的文件变动会自动更新文件库。</p></div>{importRoots.map((root) => <div className="document-row" key={root.id}><span className="document-path">{root.path}</span>{root.last_error && <small role="alert">{root.last_error}</small>}<button className="text-button" aria-label={`停止监测 ${root.path}`} onClick={() => void stopWatching(root)} type="button">停止监测</button></div>)}</section>}
            <div className={documents.items.length === 0 ? "detail-empty" : "document-list"}>
              {documents.items.length === 0 ? <>
                <FolderInput aria-hidden="true" size={26} /><h3>把资料放进来</h3>
                <p>{onUploadFiles ? "支持一次选择多个文件、导入整个目录，也可以把文件拖到窗口任意位置。" : "支持一次选择多个文件，也可以导入整个目录。"}</p>
              </> : documents.items.map((document) => <div className="document-row" key={document.id}>
                  <button
                    aria-label={`预览${document.filename}`}
                    className="document-open document-titles"
                    onClick={() => openPreview(document)}
                    title="点击预览内容"
                    type="button"
                  >
                    <span className="document-name" title={document.filename}>{document.filename}</span>
                    <small className="document-path" title={document.path}>{document.path}</small>
                  </button>
                  <small>{document.status === "READY" ? formatSize(document.size_bytes) : document.status}</small>
                  <div className="document-actions">
                    <button aria-label={`打开${document.filename}所在位置`} className="icon-button" onClick={() => openInExplorer(document)} title="打开所在位置" type="button"><FolderOpen aria-hidden="true" size={16} /></button>
                    <button aria-label={`从文件库移除${document.filename}`} className="icon-button danger-button" onClick={() => setPendingDelete(document)} title="从文件库移除" type="button"><Trash2 aria-hidden="true" size={16} /></button>
                  </div>
                </div>)}
            </div>
            <Pagination itemLabel="个文档" page={documents.page} pageSize={documents.page_size} total={documents.total} onChange={setDocumentPage} />
          </> : <div className="detail-empty"><Library aria-hidden="true" /><h3>创建第一个文件库</h3><p>按主题分开管理工作、学习和家庭资料。</p></div>}
        </section>
      </div>

      {(dialog === "create" || dialog === "rename") && <div className="dialog-backdrop" role="presentation">
        <form aria-label={dialog === "create" ? "新建文件库" : "重命名文件库"} className="dialog-card" onSubmit={submitName}>
          <h2>{dialog === "create" ? "新建文件库" : "重命名文件库"}</h2>
          <label htmlFor="library-name">{dialog === "create" ? "文件库名称" : "新名称"}</label>
          <input autoFocus id="library-name" maxLength={80} onChange={(event) => setName(event.target.value)} value={name} />
          <div className="dialog-actions"><button className="secondary-button" onClick={() => setDialog(null)} type="button">取消</button><button className="primary-button compact-button" disabled={busy || !name.trim()} type="submit">{dialog === "create" ? "创建" : "保存名称"}</button></div>
        </form>
      </div>}

      {dialog === "delete" && selected && <div className="dialog-backdrop" role="presentation"><section aria-label="删除文件库" className="dialog-card"><h2>删除“{selected.name}”？</h2><p>文件库和索引将从本机移除，原始文件不会被删除。</p><div className="dialog-actions"><button className="secondary-button" onClick={() => setDialog(null)} type="button">取消</button><button className="danger-filled-button" disabled={busy} onClick={removeSelected} type="button">确认删除</button></div></section></div>}

      {dialog === "scan" && selected && <div className="dialog-backdrop" role="presentation">
        <ScanDialog api={api} onClose={() => setDialog(null)} onPickDirectory={onPickDirectory} onScanningChange={setScanRunning}
          onImport={async (paths) => { await importPaths(paths, false); setDialog(null); }} />
      </div>}

      {pendingDelete && <div className="dialog-backdrop" role="presentation"><section aria-label="移除文档" className="dialog-card"><h2>从文件库移除“{pendingDelete.filename}”？</h2><p>只移除索引和解析内容，原始文件不会被删除。</p><div className="dialog-actions"><button className="secondary-button" onClick={() => setPendingDelete(null)} type="button">取消</button><button className="danger-filled-button" disabled={busy} onClick={confirmDeleteDocument} type="button">确认移除</button></div></section></div>}

      {preview && <DialogBackdrop
        cardClassName="dialog-card document-preview"
        label="文档预览"
        onClose={() => setPreview(null)}
      >
          <header className="preview-header">
            <div><p className="eyebrow">文档预览</p><h2>{preview.content?.filename ?? preview.filename}</h2>{preview.content && <small>{formatSize(preview.content.size_bytes)} · {preview.content.chunks.length} 个内容块</small>}</div>
            <div className="toolbar-actions">
              <button className="secondary-button" onClick={() => void openOriginal(preview.documentId)} title="用系统默认程序打开原文件" type="button">
                <ExternalLink aria-hidden="true" size={14} />
                用系统程序打开
              </button>
              <button aria-label="关闭预览" className="icon-button" onClick={() => setPreview(null)} type="button">✕</button>
            </div>
          </header>
          {(() => {
            if (!preview.content) {
              return <div className="preview-body"><p className="preview-chunk">正在读取文档内容…</p></div>;
            }
            // 渲染失败会自动降级为文字预览（OriginalPreview 内部处理）。
            const format = originalFormatFor(preview.content.media_type, preview.content.filename);
            if (format) {
              return <OriginalPreview url={sourceFileUrl(preview.documentId)} format={format} />;
            }
            return (
              <div className="preview-body">
                {preview.content.chunks.map((chunk) => <p className="preview-chunk" key={chunk.ordinal}>{chunk.text}</p>)}
              </div>
            );
          })()}
      </DialogBackdrop>}

      {dragging && <div aria-hidden="true" className="drop-overlay-global">
        <div className="drop-overlay-card">
          <FolderInput aria-hidden="true" size={30} />
          <strong>{selected ? `松开鼠标，导入到「${selected.name}」` : "请先选择一个文件库"}</strong>
          <small>{selected ? "文件将上传到本机服务并加入导入队列" : "在左侧选择文件库后再拖入文件"}</small>
        </div>
      </div>}
    </div>
  );
}

function formatDate(ns: number): string {
  const date = new Date(ns / 1e6);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

function skipNote(result: ScanResult): string {
  const parts: string[] = [];
  const files = result.skipped_files ?? 0;
  const folders = result.skipped_folders ?? 0;
  if (files > 0) parts.push(`${files} 个临时、日志或隐藏文件`);
  if (folders > 0) parts.push(`${folders} 个缓存或系统文件夹`);
  return parts.length > 0 ? `已自动跳过 ${parts.join("、")}。` : "";
}

function ScanDialog({ api, onClose, onPickDirectory, onImport, onScanningChange }: {
  api: LibraryApi;
  onClose(): void;
  onPickDirectory(): Promise<string | null>;
  onImport(paths: string[]): Promise<void>;
  onScanningChange?(scanning: boolean): void;
}) {
  const [roots, setRoots] = useState<ScanRoots["items"]>([]);
  const [drives, setDrives] = useState<ScanDrive[]>([]);
  const [selectedRoots, setSelectedRoots] = useState<string[]>([]);
  const [extraRoots, setExtraRoots] = useState<string[]>([]);
  const [result, setResult] = useState<ScanResult | null>(null);
  const [selectedFiles, setSelectedFiles] = useState<string[]>([]);
  const [status, setStatus] = useState<DocumentScanStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const scanning = status?.state === "SCANNING";

  // 扫描状态同步给页面：弹窗背后的工具栏按钮要显示“正在扫描”的动效。
  useEffect(() => {
    onScanningChange?.(scanning);
  }, [scanning, onScanningChange]);

  const applyScanResult = useCallback((scanned: ScanResult) => {
    setResult(scanned);
    // 默认只勾选未导入的新文档。
    setSelectedFiles(
      scanned.items.filter((item) => !item.already_imported).map((item) => item.path),
    );
  }, []);

  useEffect(() => {
    let active = true;
    api.listScanRoots().then((scanRoots) => {
      if (!active) return;
      setRoots(scanRoots.items);
      setDrives(scanRoots.drives);
      setSelectedRoots(scanRoots.items.map((item) => item.path));
    }).catch(() => active && setError("暂时读不到常用文件夹，请稍后重试。"));
    // 上次扫描可能还在后台跑（关掉弹窗再打开），恢复进度并继续轮询。
    api.getDocumentScan().then((current) => {
      if (!active) return;
      setStatus(current);
      if (current.result) applyScanResult(current.result);
      if (current.state === "SCANNING" && current.roots.length > 0) {
        setSelectedRoots(current.roots);
      }
    }).catch(() => undefined);
    return () => { active = false; };
  }, [api, applyScanResult]);

  // 扫描中每 800ms 轮询一次；关掉弹窗后由 App 继续轮询并提醒。
  useEffect(() => {
    if (status?.state !== "SCANNING") return;
    let active = true;
    const timer = window.setTimeout(() => {
      void (async () => {
        try {
          const next = await api.getDocumentScan();
          if (!active) return;
          setStatus(next);
          if (next.result) applyScanResult(next.result);
          if (next.state === "FAILED") {
            setError(next.error || "扫描没有完成，请稍后重试。");
          }
        } catch {
          if (active) setError("读不到扫描进度，正在重试…");
        }
      })();
    }, 800);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [api, status]);

  const allRoots = useMemo(
    () => [...roots.map((item) => item.path), ...drives.map((drive) => drive.path), ...extraRoots],
    [roots, drives, extraRoots],
  );
  const chosen = allRoots.filter((path) => selectedRoots.includes(path));
  const rootLabel = (path: string): string => {
    const quick = roots.find((item) => item.path === path);
    if (quick) return quick.label;
    const drive = drives.find((item) => item.path === path);
    if (drive) return `${drive.path.slice(0, 2)}（剩余 ${formatSize(drive.free_bytes)}）`;
    return path;
  };

  async function scan() {
    setBusy(true);
    setError("");
    setResult(null);
    setSelectedFiles([]);
    try {
      const started = await api.startDocumentScan(chosen);
      setStatus(started);
      if (started.result) applyScanResult(started.result);
    } catch {
      setError("扫描没有启动，请稍后重试。");
    } finally {
      setBusy(false);
    }
  }

  async function stopScan() {
    try {
      setStatus(await api.cancelDocumentScan());
    } catch {
      setError("没能停止扫描，请稍后重试。");
    }
  }

  async function addCustomRoot() {
    const picked = await onPickDirectory();
    if (!picked) return;
    setExtraRoots((items) => items.includes(picked) ? items : [...items, picked]);
    setSelectedRoots((ids) => ids.includes(picked) ? ids : [...ids, picked]);
  }

  // 扫描结果里的文件名可点击：先在资源管理器里定位原文件，方便判断是否要加入文件库。
  async function revealScannedFile(path: string) {
    try {
      await api.revealInExplorer(path);
    } catch {
      setError("找不到这个文件，它可能已被移动或删除。");
    }
  }

  async function importSelected() {
    if (!result) return;
    setBusy(true);
    try {
      await onImport(selectedFiles);
    } finally {
      setBusy(false);
    }
  }

  const totalBytes = result ? result.items.reduce((sum, item) => sum + item.size_bytes, 0) : 0;
  const importedCount = result ? result.items.filter((item) => item.already_imported).length : 0;
  const newCount = result ? result.items.length - importedCount : 0;
  const selectedBytes = result
    ? result.items.filter((item) => selectedFiles.includes(item.path)).reduce((sum, item) => sum + item.size_bytes, 0)
    : 0;

  return <section aria-label="扫描本机文档" className="dialog-card scan-dialog" role="dialog">
    <header className="preview-header">
      <div><p className="eyebrow">一键导入</p><h2>扫描本机文档</h2></div>
      <button aria-label="关闭扫描" className="icon-button" onClick={onClose} type="button">✕</button>
    </header>
    {error && <p className="inline-message error-message" role="alert">{error}</p>}
    <p className="scan-hint">选择要扫描的位置。只列出文档、表格、演示和文本文件；系统与缓存目录、Office 临时文件、日志和副本会自动跳过。文本文件仅读取开头片段判断类型，不解析文件内容。扫描在后台进行，可以关掉这个窗口，完成后会提醒你。</p>
    <div className="scan-roots">
      {allRoots.map((path) => <ChipOption checked={selectedRoots.includes(path)} disabled={scanning} key={path} label={rootLabel(path)} onChange={(next) => setSelectedRoots((ids) => next ? [...ids, path] : ids.filter((id) => id !== path))} title={path} />)}
    </div>
    <div className="scan-actions">
      <button className="secondary-button" disabled={busy || scanning} onClick={addCustomRoot} type="button"><FolderInput aria-hidden="true" size={16} />添加其他文件夹</button>
      {scanning
        ? <div className="scan-action-group">
          <button className="secondary-button" onClick={onClose} type="button">后台运行</button>
          <button className="secondary-button" onClick={stopScan} type="button">停止扫描</button>
        </div>
        : <button className="primary-button compact-button" disabled={busy || chosen.length === 0} onClick={scan} type="button">{busy ? "正在启动…" : result ? "重新扫描" : "开始扫描"}</button>}
    </div>
    {scanning && <div className="scan-progress" role="status">
      <span aria-hidden="true" className="scan-progress-dot" />
      <div>
        <strong>正在后台扫描…</strong>
        <p>已扫描 {status.scanned_files.toLocaleString()} 个文件，找到 {status.kept_files} 个文档。可以关掉窗口，完成后会通知你。</p>
      </div>
    </div>}
    {status?.state === "CANCELLED" && <p className="scan-hint">扫描已停止，没有导入任何文件。</p>}
    {result && !scanning && <>
      {status?.state === "COMPLETED" && status.finished_at && <p className="scan-hint">以下是 {new Date(status.finished_at).toLocaleString()} 的扫描结果。</p>}
      <p className="scan-summary" role="status">
        找到 <strong>{result.items.length}</strong> 个文档（约 {formatSize(totalBytes)}）：
        {newCount} 个新文档、{importedCount} 个已导入。
      </p>
      {skipNote(result) && <p className="scan-hint">{skipNote(result)}</p>}
      {result.items.length > 0 && <>
        <div className="scan-select-bar">
          <label className="inline-link">
            <CircleCheckbox ariaLabel="全选" checked={selectedFiles.length === result.items.length} onChange={(next) => setSelectedFiles(next ? result.items.map((item) => item.path) : [])} />
            全选（{result.items.length}）
          </label>
          <button className="inline-link" onClick={() => setSelectedFiles(result.items.filter((item) => !item.already_imported).map((item) => item.path))} type="button">只选新文档</button>
          <span>已勾选 {selectedFiles.length} 个 · 约 {formatSize(selectedBytes)}</span>
        </div>
        <p className="scan-hint">想先确认内容？点文件名即可在文件夹中定位原文件。</p>
        <ul className="scan-results">
          {result.items.slice(0, 300).map((item) => {
            const separator = item.path.lastIndexOf("\\") >= 0 ? "\\" : "/";
            const name = item.path.split(separator).pop() ?? item.path;
            const folder = item.path.slice(0, Math.max(0, item.path.length - name.length));
            return <li data-imported={item.already_imported} key={item.path}>
              <CircleCheckbox ariaLabel={`选择 ${name}`} checked={selectedFiles.includes(item.path)} onChange={(next) => setSelectedFiles((paths) => next ? [...paths, item.path] : paths.filter((path) => path !== item.path))} />
              <button
                aria-label={`在文件夹中显示 ${name}`}
                className="scan-file scan-file-reveal"
                onClick={() => void revealScannedFile(item.path)}
                title={`在文件夹中显示：${item.path}`}
                type="button"
              >
                <strong>{name}</strong>
                <small>{folder}</small>
              </button>
              <small className="scan-file-meta">{formatSize(item.size_bytes)} · {formatDate(item.modified_ns)}</small>
              {item.already_imported && <em className="scan-imported-badge">已导入</em>}
            </li>;
          })}
          {result.items.length > 300 && <li className="scan-more">… 以及另外 {result.items.length - 300} 个文档（已默认按上述规则勾选）</li>}
        </ul>
      </>}
      <div className="dialog-actions">
        <button className="secondary-button" onClick={onClose} type="button">先不导入</button>
        <button className="primary-button compact-button" disabled={busy || selectedFiles.length === 0} onClick={importSelected} type="button">导入选中的 {selectedFiles.length} 个文档</button>
      </div>
    </>}
  </section>;
}
