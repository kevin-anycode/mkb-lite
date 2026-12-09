import { BookmarkX, ExternalLink, Search, Star } from "lucide-react";
import { useEffect, useState } from "react";

import { Pagination } from "../../components/Pagination";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { HelpLink } from "../../components/InfoHint";
import type { Favorite, FavoritePage } from "../../api/types";
import { WebClipsPanel, type WebClipsApi } from "./WebClipsPanel";

export interface FavoritesApi {
  listFavorites(query?: string, page?: number): Promise<FavoritePage>;
  removeFavorite(id: string): Promise<void>;
  getConversation?(id: string): Promise<Array<{ id: string }>>;
  openSourceFile?(id: string): Promise<void>;
}

type FavoritesTab = "saved" | "web";

export function FavoritesPage({
  api,
  onOpenAnswer,
}: {
  api: FavoritesApi & WebClipsApi;
  onOpenAnswer?: (conversationId: string) => void;
}) {
  const [tab, setTab] = useState<FavoritesTab>("saved");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [pendingRemove, setPendingRemove] = useState<Favorite | null>(null);
  const [result, setResult] = useState<FavoritePage | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (tab !== "saved") return;
    let active = true;
    api.listFavorites(query, page)
      .then((next) => { if (active) setResult(next); })
      .catch(() => { if (active) setError("收藏暂时无法读取，请稍后重试。"); });
    return () => { active = false; };
  }, [api, query, page, tab]);

  function requestRemove(item: Favorite) {
    setPendingRemove(item);
  }

  async function remove(item: Favorite) {
    try {
      await api.removeFavorite(item.id);
      setPendingRemove((current) => (current?.id === item.id ? null : current));
      setResult((current) => current ? {
        ...current, items: current.items.filter((candidate) => candidate.id !== item.id),
        total: Math.max(0, current.total - 1),
      } : current);
    } catch {
      setError("取消收藏没有成功，请稍后重试。");
    }
  }

  async function openOriginal(item: Favorite) {
    try {
      if (item.kind === "answer" && item.snapshot.conversation_id && api.getConversation) {
        const messages = await api.getConversation(item.snapshot.conversation_id);
        if (!messages.some((message) => message.id === item.target_id)) throw new Error("missing");
        onOpenAnswer?.(item.snapshot.conversation_id);
      } else if (item.kind === "source" && item.snapshot.document_id && api.openSourceFile) {
        await api.openSourceFile(item.snapshot.document_id);
      }
    } catch {
      setError("原内容已被移除，收藏快照仍可阅读。");
    }
  }

  return <div className="page-stack favorites-page">
    <header className="workspace-header"><div><p className="eyebrow">留住重要内容</p><h1>收藏</h1></div><span className="status-pill">{tab === "web" ? "网页收藏" : `${result?.total ?? 0} 项`}</span></header>
    <fieldset className="segmented-control favorites-tabs">
      <label data-selected={tab === "saved"}>
        <input checked={tab === "saved"} name="favorites-tab" onChange={() => setTab("saved")} type="radio" value="saved" />
        收藏
      </label>
      <label data-selected={tab === "web"}>
        <input checked={tab === "web"} name="favorites-tab" onChange={() => setTab("web")} type="radio" value="web" />
        网页
      </label>
    </fieldset>
    {tab === "web" ? (
      <WebClipsPanel api={api} />
    ) : <>
      <div className="search-form favorites-search-form">
        <Search aria-hidden="true" size={20} />
        <label className="sr-only" htmlFor="favorite-search">查找收藏</label>
        <input id="favorite-search" type="search" value={query} onChange={(event) => { setQuery(event.target.value); setPage(1); }} placeholder="查找收藏的回答或原文" />
      </div>
      {error && <p role="alert" className="inline-message error-message">{error}</p>}
      {result?.items.length === 0 && <section className="empty-card compact-empty"><Star aria-hidden="true" /><h2>还没有收藏</h2><p>在 AI 问答或原文查看器中可收藏重要内容。</p><HelpLink topic="favorites" /></section>}
      <section aria-label="收藏列表" className="result-list">{result?.items.map((item) => <article className="result-card" key={item.id}>
        <div className="result-heading"><strong>{item.title}</strong><span>{item.kind === "answer" ? "回答" : "原文"}</span></div>
        <p className="snippet">{item.content}</p>
        <div className="result-footer"><span>{new Date(item.created_at).toLocaleDateString()}</span>{((item.kind === "answer" && item.snapshot.conversation_id && onOpenAnswer && api.getConversation) || (item.kind === "source" && item.snapshot.document_id && api.openSourceFile)) && <button className="text-button" aria-label={`${item.kind === "answer" ? "打开原对话" : "打开原文件"} ${item.title}`} onClick={() => void openOriginal(item)} type="button"><ExternalLink aria-hidden="true" size={15} />{item.kind === "answer" ? "打开原对话" : "打开原文件"}</button>}<button className="text-button" aria-label={`取消收藏 ${item.title}`} onClick={() => requestRemove(item)} type="button"><BookmarkX aria-hidden="true" size={15} />取消收藏</button></div>
      </article>)}</section>
      {pendingRemove && (
        <ConfirmDialog
          title={`取消收藏「${pendingRemove.title}」？`}
          message="将从收藏列表中移除；原回答和原文件不受影响。"
          confirmLabel="取消收藏"
          onCancel={() => setPendingRemove(null)}
          onConfirm={() => {
            const item = pendingRemove;
            setPendingRemove(null);
            void remove(item);
          }}
        />
      )}
      {result && <Pagination itemLabel="条收藏" onChange={setPage} page={page} pageSize={result.page_size} total={result.total} />}
    </>}
  </div>;
}
