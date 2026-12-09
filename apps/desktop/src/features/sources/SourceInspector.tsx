import { Copy, ExternalLink, FileSymlink, FolderOpen, X } from "lucide-react";
import { useEffect, useState } from "react";

import type { Citation, SourceExcerpt } from "../../api/types";
import { FavoriteButton, type FavoriteActions } from "../favorites/FavoriteButton";

export interface SourceApi extends FavoriteActions {
  getSource(documentId: string, chunkId: string): Promise<SourceExcerpt>;
  getSourcePath(documentId: string): Promise<string>;
  revealInExplorer(path: string): Promise<void>;
  openSourceFile(documentId: string): Promise<void>;
}

export function SourceInspector({ api, citation, onClose }: { api: SourceApi; citation: Citation; onClose(): void }) {
  const [source, setSource] = useState<SourceExcerpt | null>(null);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    let active = true;
    api.getSource(citation.document_id, citation.chunk_id).then((result) => active && setSource(result));
    return () => { active = false; };
  }, [api, citation]);

  async function copyText() {
    if (!source) return;
    await navigator.clipboard?.writeText(source.text);
    setNotice("已复制原文");
  }

  async function copyPath() {
    try {
      const path = await api.getSourcePath(citation.document_id);
      await navigator.clipboard?.writeText(path);
      setNotice("已复制文件位置");
    } catch {
      setNotice("原始文件已不存在，无法复制位置。");
    }
  }

  async function openLocation() {
    try {
      const path = await api.getSourcePath(citation.document_id);
      await api.revealInExplorer(path);
      setNotice("");
    } catch {
      setNotice("没有找到原始文件，它可能已被移动或删除。");
    }
  }

  async function openOriginal() {
    try {
      await api.openSourceFile(citation.document_id);
      setNotice("");
    } catch {
      setNotice("没有找到原始文件，它可能已被移动或删除。");
    }
  }

  return <aside aria-label="原文查看器" className="source-inspector">
    <header className="inspector-header"><div><p className="eyebrow">引用原文</p><h2>{source?.filename ?? "正在读取…"}</h2></div><button aria-label="关闭原文查看器" className="icon-button" onClick={onClose} type="button"><X aria-hidden="true" size={18} /></button></header>
    <div className="source-meta">{citation.locators.map((locator) => <span key={`${locator.kind}-${locator.value}`}>{locator.kind === "page" ? "第" : ""}{locator.value}{locator.kind === "page" ? "页" : locator.kind === "paragraph" ? "段" : ""}</span>)}</div>
    <article className="source-text">{source?.text ?? "正在加载引用内容…"}</article>
    <footer className="inspector-actions">{source && <FavoriteButton api={api} kind="source" targetId={source.chunk_id} documentId={source.document_id} />}<button className="secondary-button" disabled={!source} onClick={copyText} type="button"><Copy aria-hidden="true" size={16} />复制原文</button><button className="secondary-button" onClick={copyPath} type="button"><ExternalLink aria-hidden="true" size={16} />复制文件位置</button><button className="secondary-button" onClick={openOriginal} type="button"><FileSymlink aria-hidden="true" size={16} />打开原文件</button><button className="secondary-button" onClick={openLocation} type="button"><FolderOpen aria-hidden="true" size={16} />打开文件位置</button></footer>
    {notice && <p className="inspector-notice" role="status">{notice}</p>}
  </aside>;
}
