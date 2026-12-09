import { ClipboardCopy, ExternalLink, Globe, Link2, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";

import { ApiError } from "../../api/client";
import { storedToken } from "../../api/fetch-transport";
import { Pagination } from "../../components/Pagination";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { InfoHint } from "../../components/InfoHint";
import type { WebClip, WebClipMutationResult, WebClipPage } from "../../api/types";
import { buildBookmarklet } from "./bookmarklet";

/** 网页收藏对外能力（可选方法：MkbClient 全量实现，旧测试桩可只给一部分）。 */
export interface WebClipsApi {
  listWebClips?(query?: string, page?: number): Promise<WebClipPage>;
  createWebClip?(input: {
    url: string;
    title?: string;
    html?: string;
    selected_text?: string;
  }): Promise<WebClipMutationResult>;
  removeWebClip?(id: string): Promise<void>;
}

export function WebClipsPanel({
  api,
  origin,
  token,
}: {
  api: WebClipsApi;
  origin?: string;
  token?: string;
}) {
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<WebClipPage | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [urlInput, setUrlInput] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [copied, setCopied] = useState(false);
  const [pendingRemove, setPendingRemove] = useState<WebClip | null>(null);

  const serviceOrigin = origin ?? window.location.origin;
  const installHref = useMemo(
    () => buildBookmarklet(serviceOrigin, token ?? storedToken() ?? ""),
    [serviceOrigin, token],
  );
  // React 19 会把 javascript: URL 的 href 替换成安全占位符（无法拖拽），
  // 因此不通过 JSX 传 href，挂载后直接写 DOM 属性。
  const bookmarkRef = useCallback(
    (node: HTMLAnchorElement | null) => {
      node?.setAttribute("href", installHref);
    },
    [installHref],
  );

  useEffect(() => {
    if (!api.listWebClips) return;
    let active = true;
    api
      .listWebClips(query, page)
      .then((next) => {
        if (active) setResult(next);
      })
      .catch(() => {
        if (active) setError("网页收藏暂时无法读取，请稍后重试。");
      });
    return () => {
      active = false;
    };
  }, [api, query, page]);

  function copyScript() {
    void navigator.clipboard
      ?.writeText(installHref)
      .then(() => {
        setCopied(true);
        window.setTimeout(() => setCopied(false), 2000);
      })
      .catch(() => setError("复制没有成功，请手动拖动书签链接。"));
  }

  async function submitUrl(event: FormEvent) {
    event.preventDefault();
    const target = urlInput.trim();
    if (!target) return;
    if (!/^https?:\/\//i.test(target)) {
      setError("请粘贴以 http(s):// 开头的网页地址。");
      return;
    }
    setSubmitting(true);
    setError("");
    setNotice("");
    try {
      const outcome = (await api.createWebClip?.({ url: target })) ?? null;
      setUrlInput("");
      setNotice(
        outcome?.duplicate
          ? "这个网页已经收藏过了，正文没有重复导入。"
          : "收藏成功，正文正在导入文件库，可在任务中心查看进度。",
      );
      setResult(await api.listWebClips?.(query, page) ?? null);
    } catch (submitError) {
      setError(
        submitError instanceof ApiError && submitError.code === "WEB_CLIP_FETCH_FAILED"
          ? "抓取失败：这个网页可能需要登录或有反爬限制，请打开页面后用收藏书签重试。"
          : "收藏没有成功，请稍后重试。",
      );
    } finally {
      setSubmitting(false);
    }
  }

  async function remove(item: WebClip) {
    try {
      await api.removeWebClip?.(item.id);
      setPendingRemove(null);
      setNotice("已删除收藏，关键词与向量索引已一并清理；原网页不受影响。");
      setResult(
        (current) =>
          current
            ? {
                ...current,
                items: current.items.filter((candidate) => candidate.id !== item.id),
                total: Math.max(0, current.total - 1),
              }
            : current,
      );
    } catch {
      setError("删除没有成功，请稍后重试。");
    }
  }

  return (
    <div className="webclips-panel page-stack">
      <section className="webclip-install-card" aria-label="安装一键收藏书签">
        <div>
          <h2>一键收藏书签</h2><InfoHint text="把书签链接拖到浏览器书签栏，之后在任意网页点它即可收藏正文快照。" topic="favorites" />
          <p>把下面的链接拖到浏览器书签栏；在任意网页上点它即可收藏正文。</p>
          <p className="webclip-hint">
            首次使用若浏览器弹出"本地网络"权限提示，请允许后重试；登录后才能看的页面请在登录状态下点书签。
          </p>
        </div>
        <div className="webclip-install-actions">
          <a
            className="bookmarklet-link"
            ref={bookmarkRef}
            onClick={(event) => {
              event.preventDefault();
              setNotice("请把这个链接拖到浏览器书签栏使用，在本页点击不会收藏外部网页。");
            }}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                setNotice("请把这个链接拖到浏览器书签栏使用，在本页点击不会收藏外部网页。");
              }
            }}
          >
            <Globe aria-hidden="true" size={16} />
            收藏到 MKB
          </a>
          <button className="text-button" onClick={copyScript} type="button">
            <ClipboardCopy aria-hidden="true" size={15} />
            {copied ? "已复制" : "复制脚本"}
          </button>
        </div>
      </section>

      {api.createWebClip && (
        <form className="search-form webclip-url-form" onSubmit={(event) => void submitUrl(event)}>
          <Link2 aria-hidden="true" size={20} />
          <label className="sr-only" htmlFor="webclip-url">
            粘贴网页地址
          </label>
          <input
            id="webclip-url"
            type="url"
            value={urlInput}
            placeholder="粘贴网页地址，服务端抓取正文（适合公开网页）"
            onChange={(event) => setUrlInput(event.target.value)}
          />
          <button className="primary-button" disabled={submitting} type="submit">
            {submitting ? "收藏中…" : "收藏网页"}
          </button>
        </form>
      )}

      {error && (
        <p role="alert" className="inline-message error-message">
          {error}
        </p>
      )}
      {notice && (
        <p role="status" className="inline-message success-message">
          {notice}
        </p>
      )}

      <div className="search-form favorites-search-form">
        <Globe aria-hidden="true" size={20} />
        <label className="sr-only" htmlFor="webclip-search">
          查找网页收藏
        </label>
        <input
          id="webclip-search"
          type="search"
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setPage(1);
          }}
          placeholder="查找收藏的网页标题或地址"
        />
      </div>

      {result?.items.length === 0 && (
        <section className="empty-card compact-empty">
          <Globe aria-hidden="true" />
          <h2>还没有网页收藏</h2>
          <p>安装书签后在浏览器里一键收藏，或直接粘贴网页地址。</p>
        </section>
      )}

      <section aria-label="网页收藏列表" className="result-list">
        {result?.items.map((item) => (
          <article className="result-card" key={item.id}>
            <div className="result-heading">
              <strong>{item.title}</strong>
              <span>网页</span>
            </div>
            <a
              className="webclip-url"
              href={item.url}
              target="_blank"
              rel="noreferrer"
            >
              {item.url}
            </a>
            <div className="result-footer">
              <span>{new Date(item.created_at).toLocaleDateString()}</span>
              <span className="result-actions">
                <a
                  className="text-button"
                  href={item.url}
                  target="_blank"
                  rel="noreferrer"
                  aria-label={`打开原网页 ${item.title}`}
                >
                  <ExternalLink aria-hidden="true" size={15} />
                  打开原网页
                </a>
                <button
                  className="text-button"
                  aria-label={`删除网页收藏 ${item.title}`}
                  onClick={() => setPendingRemove(item)}
                  type="button"
                >
                  <Trash2 aria-hidden="true" size={15} />
                  删除
                </button>
              </span>
            </div>
          </article>
        ))}
      </section>

      {pendingRemove && (
        <ConfirmDialog
          title={`删除网页收藏「${pendingRemove.title}」？`}
          message="将删除收藏的正文副本，并清理它在搜索中的关键词与向量索引；原网页不受影响。"
          confirmLabel="删除收藏"
          onCancel={() => setPendingRemove(null)}
          onConfirm={() => {
            const item = pendingRemove;
            setPendingRemove(null);
            void remove(item);
          }}
        />
      )}

      {result && (
        <Pagination
          itemLabel="条网页收藏"
          onChange={setPage}
          page={page}
          pageSize={result.page_size}
          total={result.total}
        />
      )}
    </div>
  );
}
