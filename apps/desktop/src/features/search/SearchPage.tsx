import {
  ChevronDown,
  FileSearch,
  FolderOpen,
  FolderPlus,
  HardDrive,
  LoaderCircle,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import { type FormEvent, type KeyboardEvent, useCallback, useEffect, useRef, useState } from "react";

import { ChipOption } from "../../components/CheckCircle";
import { HelpLink, InfoHint } from "../../components/InfoHint";
import { Pagination } from "../../components/Pagination";
import type {
  Citation,
  FileIndexStatus,
  KnowledgeBase,
  LocalFileHit,
  LocalFileSearchResult,
  SearchPage as SearchResult,
  SearchRequest,
} from "../../api/types";
import { RevealLocationButton } from "../sources/RevealLocationButton";
import { SourceInspector, type SourceApi } from "../sources/SourceInspector";

export interface SearchApi extends SourceApi {
  listKnowledgeBases(): Promise<KnowledgeBase[]>;
  search(request: SearchRequest): Promise<SearchResult>;
  /** 快速搜索小窗用：全部文件库 id */
  listKnowledgeBaseIds?(): Promise<string[]>;
  /** Listary 式本机文件名搜索；不支持时可不实现（界面自动隐藏） */
  searchLocalFiles?(query: string, limit?: number): Promise<LocalFileSearchResult>;
  addFileIndexRoot?(path: string): Promise<void>;
  openLocalFile?(path: string): Promise<void>;
  pickLocalFolder?(): Promise<string | null>;
  enqueueImport?(knowledgeBaseId: string, paths: string[], recursive?: boolean): Promise<unknown>;
  getFileIndexStatus?(): Promise<FileIndexStatus>;
  removeFileIndexRoot?(rootId: string): Promise<void>;
  rescanFileIndex?(): Promise<void>;
}

const matchLabel = {
  exact: "精确匹配",
  related: "相关内容",
  possible: "可能相关",
} as const;

const localMatchLabel: Record<LocalFileHit["match_kind"], string> = {
  name: "文件名",
  pinyin: "拼音",
  initials: "首字母",
  path: "所在文件夹",
};

function formatFileSize(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

const HISTORY_KEY = "mkb.search-history";
const HISTORY_LIMIT = 10;
const LOCAL_DEBOUNCE_MS = 120;

function loadSearchHistory(): string[] {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(HISTORY_KEY) ?? "[]");
    return Array.isArray(parsed)
      ? parsed
          .filter((item): item is string => typeof item === "string" && item.trim() !== "")
          .slice(0, HISTORY_LIMIT)
      : [];
  } catch {
    return [];
  }
}

export function SearchPage({
  api,
  initialQuery,
  onInitialQueryConsumed,
  notice,
}: {
  api: SearchApi;
  initialQuery?: string;
  onInitialQueryConsumed?: () => void;
  notice?: string;
}) {
  const [libraries, setLibraries] = useState<KnowledgeBase[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [result, setResult] = useState<SearchResult | null>(null);
  const [citation, setCitation] = useState<Citation | null>(null);
  const [busy, setBusy] = useState(false);
  const [searchHistory, setSearchHistory] = useState<string[]>(loadSearchHistory);
  const [localFiles, setLocalFiles] = useState<LocalFileHit[] | null>(null);
  const [localLoading, setLocalLoading] = useState(false);
  const [localHint, setLocalHint] = useState("");
  const [openError, setOpenError] = useState("");
  const [targetKbId, setTargetKbId] = useState("");
  const [importStates, setImportStates] = useState<Record<string, "queued" | "error">>({});
  const [selectedIndex, setSelectedIndex] = useState(-1);
  const [indexStatus, setIndexStatus] = useState<FileIndexStatus | null>(null);
  const [indexOpen, setIndexOpen] = useState(false);
  const searchSeqRef = useRef(0);

  useEffect(() => {
    api.listKnowledgeBases().then((items) => {
      setLibraries(items);
      setSelectedIds(items.map((item) => item.id));
      setTargetKbId((current) => current || items[0]?.id || "");
    });
  }, [api]);

  const refreshIndexStatus = useCallback(async () => {
    if (!api.getFileIndexStatus) return;
    try {
      setIndexStatus(await api.getFileIndexStatus());
    } catch {
      // 索引状态读不到不影响搜索本身。
    }
  }, [api]);

  useEffect(() => {
    void refreshIndexStatus();
  }, [refreshIndexStatus]);

  // Listary 式体验：输入 120ms 后就搜本机文件，不需要文件库、不需要回车。
  // 用递增序号丢弃过期响应，避免快速输入时旧结果盖住新结果。
  useEffect(() => {
    const term = query.trim();
    if (!term || !api.searchLocalFiles) {
      setLocalFiles(null);
      setLocalLoading(false);
      setSelectedIndex(-1);
      return;
    }
    const seq = ++searchSeqRef.current;
    setLocalLoading(true);
    const timer = window.setTimeout(async () => {
      try {
        const page = await api.searchLocalFiles!(term, 12);
        if (seq === searchSeqRef.current) {
          setLocalFiles(page.items);
          setSelectedIndex(-1);
          setOpenError("");
        }
      } catch {
        if (seq === searchSeqRef.current) setLocalFiles([]);
      } finally {
        if (seq === searchSeqRef.current) setLocalLoading(false);
      }
    }, LOCAL_DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query]);

  // 划词搜索 / 右键搜索等入口带进来的自动查询：等文件库加载完（有可搜范围）
  // 再执行一次，然后通过 onInitialQueryConsumed 通知外层清掉，避免重复触发。
  useEffect(() => {
    if (!initialQuery || selectedIds.length === 0) return;
    void runSearch(initialQuery);
    onInitialQueryConsumed?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialQuery, selectedIds.length]);

  function saveHistory(term: string) {
    setSearchHistory((items) => {
      const next = [term, ...items.filter((item) => item !== term)].slice(0, HISTORY_LIMIT);
      try {
        localStorage.setItem(HISTORY_KEY, JSON.stringify(next));
      } catch {
        /* 存储失败不影响搜索 */
      }
      return next;
    });
  }

  function clearHistory() {
    setSearchHistory([]);
    try {
      localStorage.removeItem(HISTORY_KEY);
    } catch {
      /* 忽略 */
    }
  }

  async function runSearch(term: string, page = 1) {
    if (!term) return;
    setQuery(term);
    if (selectedIds.length === 0) {
      // 没有文件库时只做文件名搜索（Listary 体验），内容搜索跳过
      setResult(null);
      saveHistory(term);
      return;
    }
    setBusy(true);
    try {
      setResult(
        await api.search({
          query: term,
          knowledge_base_ids: selectedIds,
          page,
          page_size: 10,
        }),
      );
      if (page === 1) saveHistory(term);
    } finally {
      setBusy(false);
    }
  }

  async function addFolderToIndex() {
    if (!api.addFileIndexRoot || !api.pickLocalFolder) return;
    const folder = await api.pickLocalFolder();
    if (!folder) return;
    try {
      await api.addFileIndexRoot(folder);
      setLocalHint("已添加文件夹并开始建立索引，稍等几秒再搜就能找到里面的文件。");
      await refreshIndexStatus();
    } catch {
      setLocalHint("文件夹添加失败，请稍后重试。");
    }
  }

  async function removeRoot(rootId: string) {
    if (!api.removeFileIndexRoot) return;
    try {
      await api.removeFileIndexRoot(rootId);
      setLocalHint("已移除索引范围（只删索引，不会删除任何原文件）。");
      await refreshIndexStatus();
    } catch {
      setLocalHint("移除失败，请稍后重试。");
    }
  }

  async function rescanIndex() {
    if (!api.rescanFileIndex) return;
    try {
      await api.rescanFileIndex();
      setLocalHint("已开始重新扫描，新文件通常几秒到几分钟内出现。");
      await refreshIndexStatus();
    } catch {
      setLocalHint("重新扫描失败，请稍后重试。");
    }
  }

  async function importLocal(file: LocalFileHit) {
    if (!api.enqueueImport || !targetKbId) return;
    setImportStates((states) => ({ ...states, [file.path]: "queued" }));
    try {
      await api.enqueueImport(targetKbId, [file.path], false);
    } catch {
      setImportStates((states) => ({ ...states, [file.path]: "error" }));
    }
  }

  function openLocal(path: string) {
    if (!api.openLocalFile) return;
    setOpenError("");
    api.openLocalFile(path).catch(() => setOpenError("文件可能已被移动或删除。"));
  }

  function revealLocal(path: string) {
    setOpenError("");
    api.revealInExplorer(path).catch(() => setOpenError("无法打开所在文件夹。"));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (selectedIndex >= 0 && localFiles?.[selectedIndex]) {
      openLocal(localFiles[selectedIndex].path);
      return;
    }
    await runSearch(query.trim());
  }

  function handleInputKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (!localFiles || localFiles.length === 0) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setSelectedIndex((current) => (current + 1) % localFiles.length);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setSelectedIndex((current) => (current <= 0 ? localFiles.length - 1 : current - 1));
    } else if (event.key === "Escape") {
      setSelectedIndex(-1);
    }
  }

  const localCount = localFiles?.length ?? 0;
  const showLocal = Boolean(query.trim() && api.searchLocalFiles);
  const indexSummary = indexStatus
    ? indexStatus.scanning
      ? "正在建立索引…"
      : `${indexStatus.total_files.toLocaleString("zh-CN")} 个本机文件`
    : "";

  return (
    <div className="search-layout" data-inspector-open={citation !== null}>
      <div className="page-stack">
        <header className="workspace-header">
          <div>
            <p className="eyebrow">查找原文</p>
            <h1>搜索</h1>
            <InfoHint
              text="输入文件名、拼音或文件夹名即可即时搜本机文件；文件库内容仍可全文搜索。"
              topic="search"
            />
          </div>
          <span className="status-pill">
            {indexStatus?.scanning
              ? indexSummary
              : result
                ? `${result.total} 条文件库结果`
                : indexSummary || `${libraries.length} 个文件库`}
          </span>
        </header>
        {notice && (
          <p className="inline-message error-message" role="status">
            {notice}
          </p>
        )}
        <form className="search-form" onSubmit={submit}>
          <Search aria-hidden="true" size={20} />
          <label className="sr-only" htmlFor="document-search">
            搜索文档
          </label>
          <input
            autoComplete="off"
            id="document-search"
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={handleInputKeyDown}
            placeholder="输入文件名、拼音或关键词，例如：合同 / hetong / 项目 预算"
            type="search"
            value={query}
          />
          {query && (
            <button
              aria-label="清空搜索"
              className="icon-button search-clear"
              onClick={() => {
                setQuery("");
                setSelectedIndex(-1);
              }}
              type="button"
            >
              <X aria-hidden="true" size={16} />
            </button>
          )}
          <button className="primary-button compact-button" disabled={busy || !query.trim()} type="submit">
            {busy ? "搜索中…" : "搜索"}
          </button>
        </form>

        {api.getFileIndexStatus && (
          <section className="index-banner" aria-label="本机文件索引">
            <button
              aria-expanded={indexOpen}
              className="index-banner-main"
              onClick={() => setIndexOpen((open) => !open)}
              type="button"
            >
              <HardDrive aria-hidden="true" size={16} />
              <span>
                <strong>本机文件即时搜索</strong>
                <small>
                  {indexSummary || "正在读取索引状态…"}
                  {indexStatus?.last_scan_at ? " · 已自动更新" : ""}
                </small>
              </span>
              <ChevronDown aria-hidden="true" className={indexOpen ? "rotated" : ""} size={16} />
            </button>
            {indexOpen && (
              <div className="index-banner-body">
                <p>
                  默认索引所有本机磁盘（跳过 Windows、Program Files、AppData 等系统目录）。
                  只保存文件名和位置，不读取文件内容，不会移动或删除原文件。
                </p>
                <div className="index-roots">
                  {indexStatus?.roots.map((root) => (
                    <div className="index-root-row" key={root.id}>
                      <FolderOpen aria-hidden="true" size={15} />
                      <span title={root.path}>
                        <strong>{root.label}</strong>
                        <small>
                          {root.path} · {root.file_count.toLocaleString("zh-CN")} 个文件
                          {root.last_error ? ` · ${root.last_error}` : ""}
                        </small>
                      </span>
                      {api.removeFileIndexRoot && (
                        <button
                          className="text-button"
                          onClick={() => void removeRoot(root.id)}
                          title="只移除索引，不会删除文件"
                          type="button"
                        >
                          移除
                        </button>
                      )}
                    </div>
                  ))}
                  {indexStatus?.roots.length === 0 && (
                    <p className="muted-text">还没有索引范围，添加一个常用文件夹即可开始。</p>
                  )}
                </div>
                <div className="index-actions">
                  {api.addFileIndexRoot && api.pickLocalFolder && (
                    <button className="secondary-button compact-button" onClick={() => void addFolderToIndex()} type="button">
                      <FolderPlus aria-hidden="true" size={15} /> 添加文件夹
                    </button>
                  )}
                  {api.rescanFileIndex && (
                    <button className="secondary-button compact-button" onClick={() => void rescanIndex()} type="button">
                      <RefreshCw aria-hidden="true" size={15} /> 重新扫描
                    </button>
                  )}
                </div>
              </div>
            )}
          </section>
        )}

        {showLocal && (
          <section aria-label="本机文件" className="task-panel local-files">
            <div className="panel-heading local-files-heading">
              <div>
                <h2>
                  本机文件
                  {localCount > 0 ? <span className="count-badge">{localCount}</span> : null}
                </h2>
                <p>输入即搜，↑↓ 选择，回车打开；支持文件名、拼音和所在文件夹。</p>
              </div>
              {libraries.length > 0 && api.enqueueImport && (
                <label className="local-kb-select">
                  加入文件库：
                  <select value={targetKbId} onChange={(event) => setTargetKbId(event.target.value)}>
                    {libraries.map((library) => (
                      <option key={library.id} value={library.id}>
                        {library.name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>
            {localLoading && localCount === 0 ? (
              <div className="local-file-loading" role="status">
                <LoaderCircle aria-hidden="true" className="spin" size={17} /> 正在搜索本机文件…
              </div>
            ) : localCount > 0 ? (
              <div className="local-file-list">
                {localFiles!.map((file, index) => {
                  const importState = importStates[file.path];
                  return (
                    <article
                      className={`local-file-row${index === selectedIndex ? " selected" : ""}`}
                      key={file.path}
                    >
                      <HardDrive aria-hidden="true" size={16} />
                      <button
                        className="local-file-open"
                        onClick={() => openLocal(file.path)}
                        onMouseEnter={() => setSelectedIndex(index)}
                        title={`打开 ${file.path}`}
                        type="button"
                      >
                        <strong>{file.name}</strong>
                        <small>{file.parent_path}</small>
                      </button>
                      <span className={`local-match-kind kind-${file.match_kind}`}>
                        {localMatchLabel[file.match_kind]}
                      </span>
                      <span className="local-file-meta">
                        {formatFileSize(file.size_bytes)}
                        {file.already_imported ? " · 已在文件库" : ""}
                        {importState === "queued" ? " · 已加入，解析中" : ""}
                        {importState === "error" ? " · 加入失败，请重试" : ""}
                      </span>
                      <button
                        className="text-button local-reveal"
                        onClick={() => revealLocal(file.path)}
                        title="打开文件所在文件夹"
                        type="button"
                      >
                        <FolderOpen aria-hidden="true" size={14} /> 所在文件夹
                      </button>
                      {file.importable && !file.already_imported && (
                        <button
                          className="secondary-button compact-button"
                          disabled={!targetKbId || importState === "queued"}
                          onClick={() => void importLocal(file)}
                          type="button"
                        >
                          {importState === "queued" ? "加入中…" : "加入文件库"}
                        </button>
                      )}
                    </article>
                  );
                })}
              </div>
            ) : (
              <div className="local-files-empty">
                <p>
                  索引里没有匹配「{query.trim()}」的文件。
                  {indexStatus && !indexStatus.scanning && indexStatus.total_files === 0
                    ? "索引可能还在首次建立，稍后再试。"
                    : "可以换个关键词，或把文件所在文件夹加入索引。"}
                </p>
                {api.addFileIndexRoot && api.pickLocalFolder && (
                  <button className="secondary-button compact-button" onClick={() => void addFolderToIndex()} type="button">
                    <FolderPlus aria-hidden="true" size={15} /> 添加文件夹到索引
                  </button>
                )}
                {localHint && (
                  <p className="inline-message" role="status">
                    {localHint}
                  </p>
                )}
              </div>
            )}
            {localCount > 0 && (
              <p className="local-file-note">
                打开文件不会修改内容；加入文件库只复制解析，不会移动原文件。
              </p>
            )}
          </section>
        )}

        {openError && (
          <p className="inline-message error-message" role="alert">
            {openError}
          </p>
        )}
        {searchHistory.length > 0 && (
          <div aria-label="最近搜索" className="search-history">
            <span className="file-location-label">最近搜索</span>
            {searchHistory.map((item) => (
              <button className="history-chip" key={item} onClick={() => void runSearch(item)} type="button">
                {item}
              </button>
            ))}
            <button aria-label="清空搜索历史" className="text-button clear-history" onClick={clearHistory} type="button">
              清空
            </button>
          </div>
        )}
        <fieldset className="filter-row">
          <legend className="sr-only">搜索范围</legend>
          {libraries.map((library) => (
            <ChipOption
              checked={selectedIds.includes(library.id)}
              key={library.id}
              label={library.name}
              onChange={(next) =>
                setSelectedIds((ids) =>
                  next ? [...ids, library.id] : ids.filter((id) => id !== library.id),
                )
              }
            />
          ))}
        </fieldset>
        {result && !result.semantic_available && (
          <p className="inline-message fallback-message" role="status">
            当前使用关键词搜索，本地 AI 不可用。
          </p>
        )}
        {!result ? (
          <section className="empty-card compact-empty">
            <FileSearch aria-hidden="true" />
            <h2>搜索本机文件和文档内容</h2>
            <p>先输入文件名试试；需要查文档内容时，再选文件库搜索。</p>
            <HelpLink topic="search" />
          </section>
        ) : (
          <section aria-label="搜索结果" className="result-list">
            {result.items.map((hit) => (
              <article className="result-card" key={hit.chunk_id}>
                <button
                  aria-label={`查看${hit.filename}的原文`}
                  className="result-open"
                  onClick={() =>
                    setCitation({
                      document_id: hit.document_id,
                      chunk_id: hit.chunk_id,
                      locators: hit.locators,
                    })
                  }
                  title="点击文件名查看原文"
                  type="button"
                >
                  <div className="result-heading">
                    <strong>{hit.filename}</strong>
                    <span>{matchLabel[hit.match_kind]}</span>
                  </div>
                </button>
                <p className="snippet">{hit.highlighted_snippet}</p>
                <div className="result-footer">
                  <span>
                    {hit.locators
                      .map(
                        (locator) =>
                          `${locator.kind === "paragraph" ? "段落" : locator.kind} ${locator.value}`,
                      )
                      .join(" · ")}
                  </span>
                </div>
                <div className="file-location-row">
                  <RevealLocationButton api={api} documentId={hit.document_id} />
                </div>
              </article>
            ))}
            <Pagination
              itemLabel="条结果"
              onChange={(page) => void runSearch(query, page)}
              page={result.page}
              pageSize={result.page_size}
              total={result.total}
            />
          </section>
        )}
      </div>
      {citation && <SourceInspector api={api} citation={citation} onClose={() => setCitation(null)} />}
    </div>
  );
}
