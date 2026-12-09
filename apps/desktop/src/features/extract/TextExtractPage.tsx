import { useCallback, useEffect, useState } from "react";
import {
  Download,
  FileAudio,
  FileImage,
  FileVideo,
  FolderOpen,
  LoaderCircle,
  ScanText,
  Trash2,
  XCircle,
} from "lucide-react";

import type { TextExtractJob } from "../../api/types";

export interface TextExtractApi {
  submitTextExtract(paths: string[]): Promise<{ items: TextExtractJob[] }>;
  listTextExtracts(): Promise<{ items: TextExtractJob[] }>;
  cancelTextExtract(jobId: string): Promise<TextExtractJob>;
  deleteTextExtract?(jobId: string): Promise<void>;
  textExtractExportUrl?(jobIds: string[], format: "docx" | "pdf"): string;
}

const KIND_META: Record<string, { label: string; icon: typeof ScanText }> = {
  image: { label: "图片", icon: FileImage },
  audio: { label: "音频", icon: FileAudio },
  video: { label: "视频", icon: FileVideo },
};

const STATUS_TEXT: Record<string, string> = {
  pending: "排队中",
  running: "提取中",
  done: "已完成",
  failed: "失败",
  cancelled: "已取消",
};

function baseName(path: string): string {
  return path.split(/[\\/]/).pop() ?? path;
}

export function TextExtractPage({
  api,
  onPickFiles,
}: {
  api: TextExtractApi;
  onPickFiles?: () => Promise<string[]>;
}) {
  const [jobs, setJobs] = useState<TextExtractJob[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [expandedId, setExpandedId] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const page = await api.listTextExtracts();
      setJobs(page.items);
    } catch {
      setError("提取任务暂时无法读取，请稍后重试。");
    }
  }, [api]);

  useEffect(() => {
    void load();
    const timer = window.setInterval(load, 1500);
    return () => window.clearInterval(timer);
  }, [load]);

  async function pickAndSubmit() {
    if (!onPickFiles) return;
    setBusy(true);
    setError("");
    try {
      const paths = await onPickFiles();
      if (paths.length > 0) {
        await api.submitTextExtract(paths);
        await load();
      }
    } catch (submitError) {
      setError(
        submitError instanceof Error && submitError.message
          ? submitError.message
          : "提交失败，请重试。",
      );
    } finally {
      setBusy(false);
    }
  }

  function download(jobId: string, format: "docx" | "pdf") {
    if (!api.textExtractExportUrl) return;
    const url = api.textExtractExportUrl([jobId], format);
    if (url) window.open(url, "_blank");
  }

  return (
    <div className="page-stack">
      <header className="workspace-header">
        <div>
          <p className="eyebrow">文字提取</p>
          <h1>文字提取</h1>
        </div>
        <span className="status-pill">图片 OCR · 音视频转写 · 导出 Word/PDF</span>
      </header>

      {error && (
        <p className="inline-message error-message" role="alert">
          {error}
        </p>
      )}

      <section aria-label="上传文件" className="task-panel extract-upload">
        <div className="extract-upload-row">
          <button
            className="primary-button"
            disabled={busy || !onPickFiles}
            onClick={() => void pickAndSubmit()}
            type="button"
          >
            {busy ? (
              <LoaderCircle aria-hidden="true" className="spin" size={16} />
            ) : (
              <FolderOpen aria-hidden="true" size={16} />
            )}
            选择视频 / 音频 / 图片
          </button>
          <p className="extract-hint">
            支持 mp4/mkv/mov · mp3/wav/m4a · jpg/png 等常见格式，可多选；
            音频视频首次使用会自动下载语音模型（约 480MB，一次性）。
          </p>
        </div>
      </section>

      <section aria-label="提取任务" className="task-panel extract-jobs">
        <div className="panel-heading">
          <h2>提取任务</h2>
          <p>{jobs.length} 个任务</p>
        </div>
        {jobs.length === 0 ? (
          <div className="detail-empty">
            <ScanText aria-hidden="true" size={22} />
            <p>还没有任务，点上方按钮选择文件开始提取。</p>
          </div>
        ) : (
          <div className="extract-list">
            {jobs.map((job) => {
              const meta = KIND_META[job.kind] ?? KIND_META.image;
              const Icon = meta.icon;
              const expanded = expandedId === job.id;
              return (
                <article className="extract-row" data-status={job.status} key={job.id}>
                  <span className="extract-kind" title={meta.label}>
                    <Icon aria-hidden="true" size={17} />
                  </span>
                  <div className="extract-main">
                    <strong title={job.source_path}>{baseName(job.source_path)}</strong>
                    <small>
                      {STATUS_TEXT[job.status] ?? job.status}
                      {job.engine && ` · ${job.engine}`}
                      {job.status === "running" && ` · ${job.progress}%`}
                      {job.error && ` · ${job.error}`}
                    </small>
                    {job.status === "running" && (
                      <div className="progress-track">
                        <span style={{ width: `${job.progress}%` }} />
                      </div>
                    )}
                    {expanded && (
                      <div className="extract-preview">
                        {job.segments.length === 0 && <p>（暂无内容）</p>}
                        {job.segments.map((segment, index) => (
                          <p key={index}>
                            {segment.start && (
                              <em className="extract-ts">
                                [{segment.start}–{segment.end}]
                              </em>
                            )}
                            {segment.text}
                          </p>
                        ))}
                      </div>
                    )}
                  </div>
                  <div className="toolbar-actions">
                    {job.status === "done" && (
                      <>
                        <button
                          className="secondary-button compact-button"
                          onClick={() => setExpandedId(expanded ? null : job.id)}
                          type="button"
                        >
                          {expanded ? "收起" : "查看文字"}
                        </button>
                        <button
                          className="secondary-button compact-button"
                          onClick={() => download(job.id, "docx")}
                          type="button"
                        >
                          <Download aria-hidden="true" size={14} /> Word
                        </button>
                        <button
                          className="secondary-button compact-button"
                          onClick={() => download(job.id, "pdf")}
                          type="button"
                        >
                          <Download aria-hidden="true" size={14} /> PDF
                        </button>
                      </>
                    )}
                    {(job.status === "pending" || job.status === "running") && (
                      <button
                        aria-label="取消任务"
                        className="icon-button danger-button"
                        onClick={() => void api.cancelTextExtract(job.id).then(load)}
                        title="取消"
                        type="button"
                      >
                        <XCircle aria-hidden="true" size={16} />
                      </button>
                    )}
                    {api.deleteTextExtract && (job.status === "done" || job.status === "failed" || job.status === "cancelled") && (
                      <button
                        aria-label="删除任务"
                        className="icon-button danger-button"
                        onClick={() => void api.deleteTextExtract?.(job.id).then(load)}
                        title="删除"
                        type="button"
                      >
                        <Trash2 aria-hidden="true" size={16} />
                      </button>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}