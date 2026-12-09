import {
  File as FileIcon,
  Folder,
  FolderPlus,
  KeyRound,
  Lock,
  ShieldCheck,
  Upload,
} from "lucide-react";
import { useEffect, useMemo, useRef, useState, type DragEvent, type FormEvent } from "react";

import { ApiError } from "../../api/client";
import { vaultEntryContentUrl } from "../../api/fetch-transport";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { DialogBackdrop } from "../../components/DialogBackdrop";
import { InfoHint } from "../../components/InfoHint";
import { OriginalPreview, originalFormatFor } from "../libraries/OriginalPreview";
import type { VaultEntry, VaultFolderRef, VaultStatus } from "../../api/types";

/** 保险箱对外能力（可选方法：MkbClient 全量实现，旧测试桩可只给一部分）。 */
export interface VaultApi {
  getVaultStatus?(): Promise<VaultStatus>;
  setupVault?(password: string): Promise<VaultStatus>;
  unlockVault?(password: string): Promise<VaultStatus>;
  lockVault?(): Promise<VaultStatus>;
  changeVaultPassword?(currentPassword: string, newPassword: string): Promise<VaultStatus>;
  listVaultEntries?(parentId: string | null): Promise<VaultEntry[]>;
  listVaultFolders?(excludeId?: string): Promise<VaultFolderRef[]>;
  createVaultFolder?(parentId: string | null, name: string): Promise<VaultEntry>;
  renameVaultEntry?(id: string, name: string): Promise<VaultEntry>;
  moveVaultEntry?(id: string, parentId: string | null): Promise<VaultEntry>;
  deleteVaultEntry?(id: string): Promise<void>;
  uploadVaultFiles?(files: File[], parentId: string | null): Promise<{ items: VaultEntry[]; skipped: { name: string; reason: string }[] }>;
}

type Phase = "loading" | "setup" | "locked" | "unlocked";

function formatBytes(size: number): string {
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  if (size < 1024 * 1024 * 1024) return `${(size / (1024 * 1024)).toFixed(1)} MB`;
  return `${(size / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

/** 判断拖拽里是否带着文件（目录拖入与内部拖动不算）。 */
function dragHasFiles(event: DragEvent): boolean {
  return Array.from(event.dataTransfer?.types ?? []).includes("Files");
}

type VaultPreviewKind = "iframe" | "image" | "video" | "audio" | "docx" | "xlsx";

/** 按扩展名判断保险箱文件能否在线预览（PDF/docx/xlsx 复用文件库预览）。 */
function vaultPreviewKind(name: string): VaultPreviewKind | null {
  const office = originalFormatFor("", name);
  if (office === "pdf") return "iframe";
  if (office) return office;
  const lowered = name.toLowerCase();
  if (/\.(png|jpe?g|gif|webp|bmp|svg|ico|avif)$/.test(lowered)) return "image";
  if (/\.(mp4|webm|mov|m4v|mkv)$/.test(lowered)) return "video";
  if (/\.(mp3|wav|ogg|m4a|flac)$/.test(lowered)) return "audio";
  if (/\.(txt|md|csv|log|json|xml|yml|yaml|ini|conf|html?)$/.test(lowered)) return "iframe";
  return null;
}

/** 无法预览时的原因说明：老版 Office 二进制格式给出可操作的转换建议。 */
function vaultUnsupportedReason(name: string): string {
  const lowered = name.toLowerCase();
  if (/\.(doc|ppt)$/.test(lowered)) {
    return "这是老版 Office 二进制格式，无法在线预览。请在 Word/PowerPoint 里「另存为」.docx/.pptx 后再存入即可预览；或点右上角「下载」查看。";
  }
  return "该类型不支持在线预览，请点右上角「下载」查看。";
}

export function VaultPage({ api }: { api: VaultApi }) {
  const [phase, setPhase] = useState<Phase>("loading");
  const [folderTrail, setFolderTrail] = useState<VaultEntry[]>([]);
  const [entries, setEntries] = useState<VaultEntry[] | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [folderNameDraft, setFolderNameDraft] = useState("");
  const [creatingFolder, setCreatingFolder] = useState(false);
  const [renaming, setRenaming] = useState<VaultEntry | null>(null);
  const [renameDraft, setRenameDraft] = useState("");
  const [moving, setMoving] = useState<VaultEntry | null>(null);
  const [moveTargets, setMoveTargets] = useState<VaultFolderRef[] | null>(null);
  const [pendingRemove, setPendingRemove] = useState<VaultEntry | null>(null);
  const [changingPassword, setChangingPassword] = useState(false);
  const [preview, setPreview] = useState<VaultEntry | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const currentFolder = folderTrail.at(-1) ?? null;
  const currentFolderId = currentFolder?.id ?? null;

  const refreshStatus = async (): Promise<Phase> => {
    if (!api.getVaultStatus) return phase;
    const status = await api.getVaultStatus();
    const next: Phase = !status.configured ? "setup" : status.unlocked ? "unlocked" : "locked";
    setPhase(next);
    return next;
  };

  const refreshEntries = async (folderId: string | null) => {
    if (!api.listVaultEntries) return;
    const items = await api.listVaultEntries(folderId);
    setEntries(items);
  };

  useEffect(() => {
    refreshStatus().catch(() => {
      setPhase("locked");
      setError("保险箱状态暂时无法读取，请稍后重试。");
    });
    // 仅挂载时刷新一次状态；页面常驻期间的操作各自驱动刷新。
  }, []);

  useEffect(() => {
    if (phase !== "unlocked") {
      setEntries(null);
      return;
    }
    let active = true;
    refreshEntries(currentFolderId)
      .catch((cause: unknown) => {
        if (!active) return;
        if (cause instanceof ApiError && cause.code === "VAULT_LOCKED") {
          void refreshStatus();
          return;
        }
        setError("保险箱内容暂时无法读取，请稍后重试。");
      });
    return () => {
      active = false;
    };
  }, [phase, currentFolderId]);

  const totalFiles = useMemo(
    () => (entries ?? []).filter((item) => item.kind === "file").length,
    [entries],
  );

  /** 操作失败统一出口：锁定类错误回落到锁屏，其余展示服务端消息。 */
  async function run<T>(action: () => Promise<T>): Promise<T | null> {
    setError("");
    setNotice("");
    setBusy(true);
    try {
      return await action();
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === "VAULT_LOCKED") {
        setFolderTrail([]);
        await refreshStatus().catch(() => setPhase("locked"));
        setError("保险箱已自动锁定，请重新输入密码。");
      } else if (cause instanceof ApiError) {
        setError(cause.message);
      } else {
        setError("操作没有成功，请稍后重试。");
      }
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function uploadFiles(files: File[]) {
    if (files.length === 0) return;
    const result = await run(() => api.uploadVaultFiles!(files, currentFolderId));
    if (!result) return;
    const skippedNote = result.skipped.length
      ? `；${result.skipped.map((item) => `「${item.name}」${item.reason}`).join("、")}`
      : "";
    setNotice(
      `已加密存入 ${result.items.length} 个文件${skippedNote}。`,
    );
    await refreshEntries(currentFolderId);
  }

  function onDrop(event: DragEvent) {
    event.preventDefault();
    event.stopPropagation();
    setDragActive(false);
    const files = Array.from(event.dataTransfer?.files ?? []);
    void uploadFiles(files);
  }

  // ------------------------------------------------------------------ 视图

  if (phase === "loading") {
    return (
      <div className="page-stack vault-page">
        <header className="workspace-header">
          <div>
            <p className="eyebrow">加密文件柜</p>
            <h1>保险箱</h1>
          </div>
        </header>
        <p className="inline-message">正在读取保险箱状态…</p>
      </div>
    );
  }

  if (phase === "setup" || phase === "locked") {
    const settingUp = phase === "setup";
    return (
      <div className="page-stack vault-page">
        <header className="workspace-header">
          <div>
            <p className="eyebrow">加密文件柜</p>
            <h1>保险箱</h1><InfoHint text="加密完全在本机完成，不上传；忘记密码没有任何找回途径。" topic="vault" />
          </div>
        </header>
        <section
          aria-label={settingUp ? "设置保险箱密码" : "解锁保险箱"}
          className={`vault-gate ${settingUp ? "vault-gate-setup" : "vault-gate-locked"}`}
        >
          <span className="vault-gate-icon" aria-hidden="true">
            {settingUp ? <ShieldCheck size={30} /> : <Lock size={30} />}
          </span>
          <h2>{settingUp ? "为保险箱设置密码" : "保险箱已锁定"}</h2>
          <p className="vault-gate-hint">
            {settingUp
              ? "保险箱里的目录名与文件内容都会加密后落盘。密码至少 6 位；忘记密码没有任何找回途径，请务必牢记。"
              : "输入密码解锁；解锁后 15 分钟无操作会自动重新上锁。"}
          </p>
          <VaultPasswordForm
            busy={busy}
            confirm={settingUp}
            submitLabel={settingUp ? "创建保险箱" : "解锁"}
            onSubmit={async (password) => {
              const result = settingUp
                ? await run(() => api.setupVault!(password))
                : await run(() => api.unlockVault!(password));
              if (!result) return false;
              if (!result.unlocked) {
                setError("保险箱没有解锁，请重试。");
                return false;
              }
              setFolderTrail([]);
              setPhase("unlocked");
              return true;
            }}
            onError={setError}
          />
        </section>
        {error && (
          <p role="alert" className="inline-message error-message">
            {error}
          </p>
        )}
      </div>
    );
  }

  return (
    <div className="page-stack vault-page">
      <header className="workspace-header">
        <div>
          <p className="eyebrow">加密文件柜</p>
          <h1>保险箱</h1><InfoHint text="文件加密落盘，解锁 15 分钟无操作自动上锁；忘记密码没有任何找回途径。" topic="vault" />
        </div>
        <span className="status-pill">
          {currentFolder ? currentFolder.name : `${totalFiles} 个文件已加密`}
        </span>
      </header>

      <div className="vault-toolbar">
        <nav aria-label="目录路径" className="vault-breadcrumb">
          <button
            className="text-button"
            onClick={() => setFolderTrail([])}
            type="button"
          >
            <ShieldCheck aria-hidden="true" size={15} />
            保险箱
          </button>
          {folderTrail.map((folder, index) => (
            <span className="vault-breadcrumb-item" key={folder.id}>
              <span aria-hidden="true" className="vault-breadcrumb-sep">/</span>
              <button
                className="text-button"
                disabled={index === folderTrail.length - 1}
                onClick={() => setFolderTrail((trail) => trail.slice(0, index + 1))}
                type="button"
              >
                {folder.name}
              </button>
            </span>
          ))}
        </nav>
        <div className="vault-toolbar-actions">
          <button
            className="secondary-button"
            disabled={busy}
            onClick={() => {
              setCreatingFolder(true);
              setFolderNameDraft("");
            }}
            type="button"
          >
            <FolderPlus aria-hidden="true" size={15} />
            新建文件夹
          </button>
          <button
            className="primary-button"
            disabled={busy}
            onClick={() => fileInputRef.current?.click()}
            type="button"
          >
            <Upload aria-hidden="true" size={15} />
            添加文件
          </button>
          <button
            className="text-button"
            disabled={busy}
            onClick={() => setChangingPassword(true)}
            type="button"
          >
            <KeyRound aria-hidden="true" size={15} />
            修改密码
          </button>
          <button
            className="text-button"
            disabled={busy}
            onClick={() =>
              void run(async () => {
                await api.lockVault?.();
                setFolderTrail([]);
                setPhase("locked");
                setError("");
                setNotice("");
              })
            }
            type="button"
          >
            <Lock aria-hidden="true" size={15} />
            锁定
          </button>
        </div>
      </div>

      <input
        aria-hidden="true"
        className="sr-only"
        multiple
        onChange={(event) => {
          const files = Array.from(event.target.files ?? []);
          event.target.value = "";
          void uploadFiles(files);
        }}
        ref={fileInputRef}
        tabIndex={-1}
        type="file"
      />

      {creatingFolder && (
        <form
          className="vault-inline-form"
          onSubmit={(event) => void submitFolder(event)}
        >
          <Folder aria-hidden="true" size={16} />
          <label className="sr-only" htmlFor="vault-folder-name">文件夹名称</label>
          <input
            autoFocus
            id="vault-folder-name"
            maxLength={255}
            onChange={(event) => setFolderNameDraft(event.target.value)}
            placeholder="输入文件夹名称"
            value={folderNameDraft}
          />
          <button className="primary-button" disabled={busy || !folderNameDraft.trim()} type="submit">
            创建
          </button>
          <button
            className="text-button"
            onClick={() => setCreatingFolder(false)}
            type="button"
          >
            取消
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
      {busy && <p className="inline-message">正在处理（加解密可能需要几秒）…</p>}

      <section
        aria-label="保险箱内容"
        className={`vault-drop-zone${dragActive ? " vault-drop-active" : ""}`}
        onDragLeave={(event) => {
          if (dragHasFiles(event)) setDragActive(false);
        }}
        onDragOver={(event) => {
          if (!dragHasFiles(event)) return;
          event.preventDefault();
          event.stopPropagation();
          setDragActive(true);
        }}
        onDrop={onDrop}
      >
        {entries === null ? (
          <p className="vault-empty-hint">正在读取目录内容…</p>
        ) : entries.length === 0 ? (
          <div className="vault-empty-hint">
            <Upload aria-hidden="true" size={28} />
            <p>把文件拖到这里，或点「添加文件」；所有内容加密后保存。</p>
          </div>
        ) : (
          <ul className="vault-entry-list">
            {entries.map((entry) => (
              <li className="vault-entry-row" key={entry.id}>
                <span aria-hidden="true" className="vault-entry-icon">
                  {entry.kind === "folder" ? <Folder size={18} /> : <FileIcon size={18} />}
                </span>
                {entry.kind === "folder" ? (
                  <button
                    className="vault-entry-name"
                    onClick={() =>
                      setFolderTrail((trail) => {
                        const existing = trail.findIndex((item) => item.id === entry.id);
                        return existing >= 0
                          ? trail.slice(0, existing + 1)
                          : [...trail, entry];
                      })
                    }
                    type="button"
                  >
                    {entry.name}
                  </button>
                ) : (
                  <button
                    className="vault-entry-name"
                    onClick={() => setPreview(entry)}
                    title="预览"
                    type="button"
                  >
                    {entry.name}
                  </button>
                )}
                <span className="vault-entry-meta">
                  {entry.kind === "file" ? formatBytes(entry.size_bytes) : "文件夹"}
                </span>
                <span className="vault-entry-meta">
                  {new Date(entry.updated_at).toLocaleDateString()}
                </span>
                <span className="vault-entry-actions">
                  <button
                    className="text-button"
                    onClick={() => {
                      setRenaming(entry);
                      setRenameDraft(entry.name);
                    }}
                    type="button"
                  >
                    重命名
                  </button>
                  <button
                    className="text-button"
                    onClick={() => void openMoveDialog(entry)}
                    type="button"
                  >
                    移动到
                  </button>
                  <button
                    className="text-button"
                    onClick={() => setPendingRemove(entry)}
                    type="button"
                  >
                    删除
                  </button>
                </span>
              </li>
            ))}
          </ul>
        )}
        <p className="vault-upload-hint">
          可存入任意类型文件（文档 / 图片 / 音视频 / 压缩包等）·
          单个不超过 512MB，一次最多 200 个 ·
          文本、图片、PDF、Word（.docx）、Excel（.xlsx/.xls）可在线预览，
          老版 .doc/.ppt 建议先另存为新格式
        </p>
      </section>

      {preview && (
        <DialogBackdrop
          cardClassName="dialog-card document-preview"
          label="文件预览"
          onClose={() => setPreview(null)}
        >
          <header className="preview-header">
            <div>
              <p className="eyebrow">保险箱文件</p>
              <h2>{preview.name}</h2>
              <small>{formatBytes(preview.size_bytes)} · 解密后在线预览，不在磁盘留明文</small>
            </div>
            <div className="toolbar-actions">
              <a
                className="secondary-button"
                download={preview.name}
                href={vaultEntryContentUrl(preview.id)}
              >
                下载
              </a>
              <button
                aria-label="关闭预览"
                className="icon-button"
                onClick={() => setPreview(null)}
                type="button"
              >
                ✕
              </button>
            </div>
          </header>
          {(() => {
            const url = vaultEntryContentUrl(preview.id);
            const kind = vaultPreviewKind(preview.name);
            if (kind === "docx" || kind === "xlsx") {
              return <OriginalPreview url={url} format={kind} />;
            }
            if (kind === "iframe") {
              return <iframe className="preview-frame" src={url} title={`${preview.name} 预览`} />;
            }
            if (kind === "image") {
              return (
                <div className="preview-body vault-preview-center">
                  <img alt={preview.name} className="vault-preview-image" src={url} />
                </div>
              );
            }
            if (kind === "video") {
              return (
                <div className="preview-body vault-preview-center">
                  <video className="vault-preview-media" controls src={url} />
                </div>
              );
            }
            if (kind === "audio") {
              return (
                <div className="preview-body vault-preview-center">
                  <audio controls src={url} />
                </div>
              );
            }
            return (
              <div className="preview-body">
                <p className="preview-chunk">{vaultUnsupportedReason(preview.name)}</p>
              </div>
            );
          })()}
        </DialogBackdrop>
      )}

      {renaming && (
        <form className="vault-dialog-backdrop" onSubmit={(event) => void submitRename(event)}>
          <div className="vault-dialog" role="dialog" aria-label="重命名">
            <h2>重命名「{renaming.name}」</h2>
            <label className="sr-only" htmlFor="vault-rename-input">新名称</label>
            <input
              autoFocus
              id="vault-rename-input"
              maxLength={255}
              onChange={(event) => setRenameDraft(event.target.value)}
              value={renameDraft}
            />
            <div className="vault-dialog-actions">
              <button
                className="text-button"
                onClick={() => setRenaming(null)}
                type="button"
              >
                取消
              </button>
              <button
                className="primary-button"
                disabled={busy || !renameDraft.trim() || renameDraft.trim() === renaming.name}
                type="submit"
              >
                保存
              </button>
            </div>
          </div>
        </form>
      )}

      {moving && moveTargets !== null && (
        <form className="vault-dialog-backdrop" onSubmit={(event) => void submitMove(event)}>
          <div className="vault-dialog" role="dialog" aria-label="移动条目">
            <h2>移动「{moving.name}」到</h2>
            <label className="sr-only" htmlFor="vault-move-target">目标文件夹</label>
            <select
              autoFocus
              defaultValue={currentFolderId ?? ""}
              id="vault-move-target"
            >
              <option value="">保险箱（根目录）</option>
              {moveTargets.map((target) => (
                <option key={target.id} value={target.id}>
                  {target.path}
                </option>
              ))}
            </select>
            <div className="vault-dialog-actions">
              <button
                className="text-button"
                onClick={() => setMoving(null)}
                type="button"
              >
                取消
              </button>
              <button className="primary-button" disabled={busy} type="submit">
                移动
              </button>
            </div>
          </div>
        </form>
      )}

      {pendingRemove && (
        <ConfirmDialog
          title={`删除${pendingRemove.kind === "folder" ? "文件夹" : "文件"}「${pendingRemove.name}」？`}
          message={
            pendingRemove.kind === "folder"
              ? "将删除该文件夹及其中所有内容，加密数据会从磁盘彻底清除，无法恢复。"
              : "将删除该文件的加密数据，无法恢复。"
          }
          confirmLabel="彻底删除"
          onCancel={() => setPendingRemove(null)}
          onConfirm={() => {
            const item = pendingRemove;
            setPendingRemove(null);
            void run(async () => {
              await api.deleteVaultEntry?.(item.id);
              setNotice(`已删除「${item.name}」。`);
              await refreshEntries(currentFolderId);
            });
          }}
        />
      )}

      {changingPassword && (
        <VaultPasswordDialog
          busy={busy}
          onCancel={() => setChangingPassword(false)}
          onSubmit={async (currentPassword, newPassword) => {
            const result = await run(() =>
              api.changeVaultPassword!(currentPassword, newPassword),
            );
            if (!result) return false;
            setChangingPassword(false);
            setNotice("密码已更新，旧密码立即失效。");
            return true;
          }}
          onError={setError}
        />
      )}
    </div>
  );

  // ---------------------------------------------------------------- 事件处理

  async function submitFolder(event: FormEvent) {
    event.preventDefault();
    const name = folderNameDraft.trim();
    if (!name) return;
    const created = await run(() => api.createVaultFolder!(currentFolderId, name));
    if (!created) return;
    setCreatingFolder(false);
    setFolderNameDraft("");
    await refreshEntries(currentFolderId);
  }

  async function submitRename(event: FormEvent) {
    event.preventDefault();
    if (!renaming) return;
    const name = renameDraft.trim();
    if (!name || name === renaming.name) return;
    const updated = await run(() => api.renameVaultEntry!(renaming.id, name));
    if (!updated) return;
    setRenaming(null);
    setFolderTrail((trail) =>
      trail.map((folder) => (folder.id === updated.id ? updated : folder)),
    );
    await refreshEntries(currentFolderId);
  }

  async function openMoveDialog(entry: VaultEntry) {
    if (!api.listVaultFolders) return;
    const targets = await run(() =>
      api.listVaultFolders!(entry.kind === "folder" ? entry.id : undefined),
    );
    if (targets === null) return;
    setMoveTargets(targets);
    setMoving(entry);
  }

  async function submitMove(event: FormEvent) {
    event.preventDefault();
    if (!moving) return;
    const select = document.getElementById("vault-move-target") as HTMLSelectElement | null;
    const targetId = select?.value || null;
    const moved = await run(() => api.moveVaultEntry!(moving.id, targetId));
    if (!moved) return;
    const folderName = moving.name;
    setMoving(null);
    setNotice(`已移动「${folderName}」。`);
    await refreshEntries(currentFolderId);
  }
}

/** 设置/解锁共用的单密码表单（设置时需要输两次确认）。 */
function VaultPasswordForm({
  busy,
  confirm,
  submitLabel,
  onSubmit,
  onError,
}: {
  busy: boolean;
  confirm: boolean;
  submitLabel: string;
  onSubmit: (password: string) => Promise<boolean>;
  onError: (message: string) => void;
}) {
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");

  return (
    <form
      className="vault-gate-form"
      onSubmit={async (event) => {
        event.preventDefault();
        if (password.length < 6) {
          onError("密码至少需要 6 位。");
          return;
        }
        if (confirm && password !== confirmation) {
          onError("两次输入的密码不一致。");
          return;
        }
        const ok = await onSubmit(password);
        if (ok) {
          setPassword("");
          setConfirmation("");
        } else {
          setPassword("");
          setConfirmation("");
        }
      }}
    >
      <label className="sr-only" htmlFor="vault-password">保险箱密码</label>
      <input
        autoComplete="new-password"
        id="vault-password"
        maxLength={128}
        minLength={6}
        onChange={(event) => setPassword(event.target.value)}
        placeholder="密码（至少 6 位）"
        type="password"
        value={password}
      />
      {confirm && (
        <>
          <label className="sr-only" htmlFor="vault-password-confirm">确认密码</label>
          <input
            autoComplete="new-password"
            id="vault-password-confirm"
            maxLength={128}
            minLength={6}
            onChange={(event) => setConfirmation(event.target.value)}
            placeholder="再输入一次确认"
            type="password"
            value={confirmation}
          />
        </>
      )}
      <button className="primary-button" disabled={busy} type="submit">
        {submitLabel}
      </button>
    </form>
  );
}

/** 修改密码对话框：当前密码 + 新密码两次。 */
function VaultPasswordDialog({
  busy,
  onCancel,
  onSubmit,
  onError,
}: {
  busy: boolean;
  onCancel: () => void;
  onSubmit: (currentPassword: string, newPassword: string) => Promise<boolean>;
  onError: (message: string) => void;
}) {
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");

  return (
    <form
      className="vault-dialog-backdrop"
      onSubmit={async (event) => {
        event.preventDefault();
        if (newPassword.length < 6) {
          onError("新密码至少需要 6 位。");
          return;
        }
        if (newPassword !== confirmation) {
          onError("两次输入的新密码不一致。");
          return;
        }
        const ok = await onSubmit(currentPassword, newPassword);
        if (ok) {
          setCurrentPassword("");
          setNewPassword("");
          setConfirmation("");
        }
      }}
    >
      <div className="vault-dialog" role="dialog" aria-label="修改保险箱密码">
        <h2>修改保险箱密码</h2>
        <label className="sr-only" htmlFor="vault-current-password">当前密码</label>
        <input
          autoFocus
          id="vault-current-password"
          onChange={(event) => setCurrentPassword(event.target.value)}
          placeholder="当前密码"
          type="password"
          value={currentPassword}
        />
        <label className="sr-only" htmlFor="vault-new-password">新密码</label>
        <input
          id="vault-new-password"
          maxLength={128}
          minLength={6}
          onChange={(event) => setNewPassword(event.target.value)}
          placeholder="新密码（至少 6 位）"
          type="password"
          value={newPassword}
        />
        <label className="sr-only" htmlFor="vault-new-password-confirm">确认新密码</label>
        <input
          id="vault-new-password-confirm"
          maxLength={128}
          minLength={6}
          onChange={(event) => setConfirmation(event.target.value)}
          placeholder="再输入一次新密码"
          type="password"
          value={confirmation}
        />
        <div className="vault-dialog-actions">
          <button className="text-button" onClick={onCancel} type="button">
            取消
          </button>
          <button
            className="primary-button"
            disabled={busy || !currentPassword || !newPassword}
            type="submit"
          >
            更新密码
          </button>
        </div>
      </div>
    </form>
  );
}
