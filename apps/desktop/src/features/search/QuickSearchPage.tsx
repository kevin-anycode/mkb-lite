import { useCallback, useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { FileText, FolderOpen, HardDrive, LoaderCircle, Search, X } from "lucide-react";

import { SourceInspector } from "../sources/SourceInspector";
import type { Citation, LocalFileHit, SearchHit, SearchPage as SearchResult } from "../../api/types";
import type { SearchApi } from "./SearchPage";

export interface QuickSearchApi extends SearchApi {
  /** 快速搜索固定搜全部文件库 */
  search(request: { query: string; knowledge_base_ids: string[]; page_size?: number }): Promise<SearchResult>;
}

const DEBOUNCE_MS = 120;

/** 全局快速搜索小窗（Alt+Q / 托盘唤起）：即搜本机文件与文件库，回车打开，Esc 关闭。 */
export function QuickSearchPage({ api }: { api: QuickSearchApi }) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchResult | null>(null);
  const [localFiles, setLocalFiles] = useState<LocalFileHit[]>([]);
  const [searching, setSearching] = useState(false);
  const [citation, setCitation] = useState<Citation | null>(null);
  const [activeIndex, setActiveIndex] = useState(0);
  const [openError, setOpenError] = useState("");
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const activeRef = useRef<HTMLDivElement | null>(null);
  const seqRef = useRef(0);
  const [kbIds, setKbIds] = useState<string[]>([]);

  useEffect(() => {
    inputRef.current?.focus();
    // 独立窗口标题：开窗脚本用它识别“快速搜索小窗已存在”，避免重复开窗
    const previous = document.title;
    document.title = "MKB 快速搜索";
    api.listKnowledgeBaseIds?.().then(setKbIds).catch(() => setKbIds([]));
    // 快速搜索窗口是临时性的：检测到新版本直接自动刷新（不等用户点提示条）
    const scriptEl = document.querySelector<HTMLScriptElement>(
      "script[type='module'][src*='/assets/index-']",
    );
    const currentName = scriptEl?.src.split("/").pop();
    if (currentName) {
      fetch(window.location.origin + "/", { cache: "no-store" })
        .then((res) => res.text())
        .then((html) => {
          const match = /assets[/]([^"'\s]+[.]js)/.exec(html);
          if (match && match[1] !== currentName) {
            window.location.reload();
          }
        })
        .catch(() => {});
    }
    return () => {
      document.title = previous;
    };
  }, [api]);

  const runSearch = useCallback(
    async (term: string) => {
      const trimmed = term.trim();
      const seq = ++seqRef.current;
      if (!trimmed) {
        setResults(null);
        setLocalFiles([]);
        setSearching(false);
        setActiveIndex(0);
        setOpenError("");
        return;
      }
      setSearching(true);
      try {
        // 每类最多取 20 条（后端上限：本机文件 50 / 文件库 100），超出靠结果区滚动
        const [local, kb] = await Promise.all([
          api.searchLocalFiles
            ? api.searchLocalFiles(trimmed, 20).then((page) => page.items).catch(() => [])
            : Promise.resolve([]),
          kbIds.length > 0
            ? api
                .search({ query: trimmed, knowledge_base_ids: kbIds, page_size: 20 })
                .catch(() => null)
            : Promise.resolve(null),
        ]);
        if (seqRef.current !== seq) return; // 过期响应丢弃
        setLocalFiles(local);
        setResults(kb);
        setActiveIndex(0);
      } finally {
        if (seqRef.current === seq) setSearching(false);
      }
    },
    [api, kbIds],
  );

  useEffect(() => {
    const timer = window.setTimeout(() => void runSearch(query), DEBOUNCE_MS);
    return () => window.clearTimeout(timer);
  }, [query, runSearch]);

  // 结果超出窗口高度时靠滚动查看：高亮项变化（↑↓ / 换词）时把它滚进可视区
  useEffect(() => {
    activeRef.current?.scrollIntoView({ block: "nearest" });
  }, [activeIndex, localFiles, results]);

  const kbItems = results?.items ?? [];
  const totalItems = localFiles.length + kbItems.length;

  function openCitation(index: number) {
    const hit = kbItems[index - localFiles.length];
    if (!hit) return;
    setCitation({
      document_id: hit.document_id,
      chunk_id: hit.chunk_id,
      locators: hit.locators,
    });
  }

  function openLocal(index: number) {
    const file = localFiles[index];
    if (!file) return;
    if (!api.openLocalFile) return;
    setOpenError("");
    api.openLocalFile(file.path).catch(() => setOpenError("文件可能已被移动或删除。"));
  }

  async function revealLocal(path: string) {
    setOpenError("");
    try {
      await api.revealInExplorer(path);
    } catch {
      setOpenError("无法打开所在文件夹，文件可能已被移动或删除。");
    }
  }

  async function revealContent(hit: SearchHit) {
    setOpenError("");
    try {
      const path = await api.getSourcePath(hit.document_id);
      if (!path) throw new Error("empty source path");
      await api.revealInExplorer(path);
    } catch {
      setOpenError("无法打开文件位置，源文件可能已被移动或删除。");
    }
  }

  function activate(index: number) {
    if (index < localFiles.length) openLocal(index);
    else openCitation(index);
  }

  function handleKeyDown(event: ReactKeyboardEvent) {
    if (event.key === "Escape") {
      if (citation) {
        setCitation(null);
        return;
      }
      window.close();
      return;
    }
    // 行内按钮（主区域 / 文件夹图标）自己处理 Enter/Space，避免重复触发
    const target = event.target as HTMLElement | null;
    if (target?.closest("button")) return;
    if (!totalItems) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActiveIndex((current) => (current + 1) % totalItems);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActiveIndex((current) => (current - 1 + totalItems) % totalItems);
    } else if (event.key === "Enter") {
      event.preventDefault();
      activate(activeIndex);
    }
  }

  const hasResults = localFiles.length > 0 || kbItems.length > 0;

  return (
    <div className="quick-search" onKeyDown={handleKeyDown}>
      <div className="quick-search-bar">
        {searching ? (
          <LoaderCircle aria-hidden="true" className="spin" size={18} />
        ) : (
          <Search aria-hidden="true" size={18} />
        )}
        <textarea
          aria-label="快速搜索"
          autoComplete="off"
          autoFocus
          onChange={(event) => setQuery(event.target.value)}
          placeholder="搜索本机文件或文件库，回车打开…"
          ref={inputRef}
          rows={1}
          spellCheck={false}
          value={query}
        />
        <button
          aria-label="关闭快速搜索"
          className="quick-close"
          onClick={() => window.close()}
          title="关闭（Esc）"
          type="button"
        >
          <X aria-hidden="true" size={16} />
        </button>
      </div>
      {query.trim() && !searching && !hasResults && (
        <div className="quick-empty">没有找到文件或相关内容，换个关键词试试。</div>
      )}
      {openError && <div className="quick-empty quick-error">{openError}</div>}
      {hasResults && (
        <ul aria-label="快速搜索结果" className="quick-results">
          {localFiles.length > 0 && (
            <li className="quick-section" role="presentation">
              <span>本地文件</span>
              <small>磁盘上的文件</small>
            </li>
          )}
          {localFiles.map((file, index) => (
            <li key={`local-${file.path}`}>
              <div
                className={`quick-result quick-local${index === activeIndex ? " is-active" : ""}`}
                ref={index === activeIndex ? activeRef : undefined}
                onMouseEnter={() => setActiveIndex(index)}
              >
                <button
                  aria-label={`打开${file.name}`}
                  className="quick-result-main"
                  onClick={() => openLocal(index)}
                  type="button"
                >
                  <span className="quick-result-title">
                    <HardDrive aria-hidden="true" size={15} />
                    <strong>{file.name}</strong>
                    <small>{file.parent_path}</small>
                  </span>
                </button>
                <div className="quick-result-side">
                  <span className="quick-result-kind">本机文件</span>
                  <button
                    aria-label={`打开 ${file.name} 所在文件夹`}
                    className="quick-reveal"
                    onClick={() => void revealLocal(file.path)}
                    title="打开所在文件夹"
                    type="button"
                  >
                    <FolderOpen aria-hidden="true" size={14} />
                  </button>
                </div>
              </div>
            </li>
          ))}
          {kbItems.length > 0 && (
            <li className="quick-section" role="presentation">
              <span>文件内容</span>
              <small>在已导入的文件里匹配</small>
            </li>
          )}
          {kbItems.map((hit, kbIndex) => {
            const index = localFiles.length + kbIndex;
            return (
              <li key={hit.chunk_id}>
                <div
                  className={`quick-result${index === activeIndex ? " is-active" : ""}`}
                  ref={index === activeIndex ? activeRef : undefined}
                  onMouseEnter={() => setActiveIndex(index)}
                >
                  <button
                    aria-label={`查看${hit.filename}的原文`}
                    className="quick-result-main"
                    onClick={() => openCitation(index)}
                    type="button"
                  >
                    <span className="quick-result-title">
                      <FileText aria-hidden="true" size={15} />
                      <strong>{hit.filename}</strong>
                    </span>
                    <span
                      className="quick-snippet"
                      // 命中片段由服务端生成高亮标记
                      dangerouslySetInnerHTML={{ __html: hit.highlighted_snippet }}
                    />
                  </button>
                  <div className="quick-result-side">
                    <span className="quick-result-kind kind-content">文件库内容</span>
                    <button
                      aria-label={`打开 ${hit.filename} 的文件位置`}
                      className="quick-reveal"
                      onClick={() => void revealContent(hit)}
                      title="打开文件位置"
                      type="button"
                    >
                      <FolderOpen aria-hidden="true" size={14} />
                    </button>
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      <div className="quick-footer">
        <span>↑↓ 选择 · 回车打开 · Esc 关闭</span>
        <button className="text-button" onClick={() => window.close()} type="button">
          <FolderOpen aria-hidden="true" size={13} /> 关闭
        </button>
      </div>
      {citation && (
        <div className="quick-inspector">
          <SourceInspector api={api} citation={citation} onClose={() => setCitation(null)} />
        </div>
      )}
    </div>
  );
}