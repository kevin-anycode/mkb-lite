import { FolderOpen, HardDrive, RotateCcw } from "lucide-react";
import { useEffect, useState } from "react";

export interface StorageApi {
  getStorage(): Promise<StorageStatusData>;
  changeStorage(path: string): Promise<StorageChangeResult>;
}

export interface StorageStatusData {
  uploads_root: string;
  default_root: string;
  is_default: boolean;
  file_count: number;
  total_bytes: number;
}

export interface StorageChangeResult extends StorageStatusData {
  moved: number;
  skipped_missing: number;
}

function formatBytes(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(0)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

export function StoragePanel({
  api,
  onPickFolder,
}: {
  api: StorageApi;
  onPickFolder: () => Promise<string | null>;
}) {
  const [status, setStatus] = useState<StorageStatusData | null>(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [pendingPath, setPendingPath] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let active = true;
    api.getStorage().then((next) => active && setStatus(next)).catch(() => active && setError("存储信息暂时读取不到，请稍后重试。"));
    return () => { active = false; };
  }, [api]);

  async function pickTarget() {
    setError("");
    setNotice("");
    const folder = await onPickFolder();
    if (!folder || !status) return;
    if (folder === status.uploads_root) {
      setError("选择的就是当前位置。");
      return;
    }
    setPendingPath(folder);
  }

  async function migrate() {
    if (!pendingPath) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api.changeStorage(pendingPath);
      setStatus(result);
      setPendingPath(null);
      const movedNote = result.moved > 0 ? `已迁移 ${result.moved} 个文档` : "这里还没有已存储的文档";
      setNotice(`${movedNote}，新位置：${result.uploads_root}`);
    } catch (changeError) {
      setError(changeError instanceof Error && changeError.message ? changeError.message : "迁移没有成功，请稍后重试。");
    } finally {
      setBusy(false);
    }
  }

  return <section className="settings-section">
    <div className="settings-heading"><HardDrive aria-hidden="true" /><div><h2>文档存储位置</h2><p>导入文档的副本保存在这里。文档多了可以换到空间大的盘，更改时自动迁移已有文档并清空旧位置。</p></div></div>
    {error && <p className="inline-message error-message" role="alert">{error}</p>}
    {notice && <p className="inline-message success-message" role="status">{notice}</p>}
    {status && <div className="storage-card">
      <div className="storage-info">
        <span className="storage-path" title={status.uploads_root}>{status.uploads_root}</span>
        <small>{status.file_count} 个文件 · 共 {formatBytes(status.total_bytes)}{status.is_default ? " · 默认位置" : " · 自定义位置"}</small>
      </div>
      <div className="storage-actions">
        <button className="secondary-button" disabled={busy} onClick={pickTarget} type="button"><FolderOpen aria-hidden="true" size={15} />更改位置</button>
        {!status.is_default && <button className="text-button" disabled={busy} onClick={() => { setPendingPath(status.default_root); }} type="button"><RotateCcw aria-hidden="true" size={14} />恢复默认位置</button>}
      </div>
    </div>}
    {busy && <p aria-live="polite" className="storage-migrating" role="status">正在迁移文档，请勿关闭应用…</p>}
    {pendingPath && <div className="dialog-backdrop" role="presentation">
      <section aria-label="确认更改存储位置" className="dialog-card">
        <h2>更改文档存储位置？</h2>
        <p>新位置：<strong>{pendingPath}</strong></p>
        <p>会把 {status?.file_count ?? 0} 个文档副本（约 {formatBytes(status?.total_bytes ?? 0)}）自动移动过去，迁移完成后清空旧位置。迁移期间不能导入新文档。</p>
        <div className="dialog-actions">
          <button className="secondary-button" disabled={busy} onClick={() => setPendingPath(null)} type="button">取消</button>
          <button className="primary-button compact-button" disabled={busy} onClick={migrate} type="button">{busy ? "正在迁移…" : "开始迁移"}</button>
        </div>
      </section>
    </div>}
  </section>;
}
