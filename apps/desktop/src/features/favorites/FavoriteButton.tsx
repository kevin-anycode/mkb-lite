import { Star } from "lucide-react";
import { useEffect, useState } from "react";

import type { Favorite } from "../../api/types";

export interface FavoriteActions {
  lookupFavorite?(kind: "answer" | "source", targetId: string): Promise<Favorite | null>;
  addFavorite?(input: { kind: "answer" | "source"; target_id: string; document_id?: string }): Promise<Favorite>;
  removeFavorite?(id: string): Promise<void>;
}

export function FavoriteButton({ api, kind, targetId, documentId }: {
  api: FavoriteActions;
  kind: "answer" | "source";
  targetId: string;
  documentId?: string;
}) {
  const [favorite, setFavorite] = useState<Favorite | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    api.lookupFavorite?.(kind, targetId)
      .then((item) => { if (active) setFavorite(item); })
      .catch(() => { if (active) setError("收藏状态暂时不可读取。"); });
    return () => { active = false; };
  }, [api, kind, targetId]);
  if (!api.lookupFavorite || !api.addFavorite || !api.removeFavorite) return null;
  const label = kind === "answer" ? "回答" : "原文";
  async function toggle() {
    setBusy(true);
    setError("");
    try {
      if (favorite) {
        await api.removeFavorite!(favorite.id);
        setFavorite(null);
      } else {
        setFavorite(await api.addFavorite!({ kind, target_id: targetId, ...(documentId ? { document_id: documentId } : {}) }));
      }
    } catch {
      setError("收藏操作没有成功，请稍后重试。");
    } finally {
      setBusy(false);
    }
  }
  return <span className="favorite-action"><button aria-label={`${favorite ? "取消收藏" : "收藏"}${label}`} className="text-button" disabled={busy} onClick={() => void toggle()} type="button"><Star aria-hidden="true" fill={favorite ? "currentColor" : "none"} size={15} />{favorite ? "已收藏" : "收藏"}</button>{error && <small role="alert">{error}</small>}</span>;
}
