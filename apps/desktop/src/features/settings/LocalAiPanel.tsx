import { CheckCircle2, Cpu, Download, HardDrive, Lock, Pause, Play, RotateCcw, ShieldCheck } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import type { ExperienceProfile, ModelCatalog, ModelInstallation } from "../../api/types";

export interface ModelApi {
  getModelCatalog(): Promise<ModelCatalog>;
  getModelInstallation(): Promise<ModelInstallation>;
  startModelInstallation(profile: ExperienceProfile): Promise<ModelInstallation>;
  pauseModelInstallation(): Promise<ModelInstallation>;
  resumeModelInstallation(): Promise<ModelInstallation>;
  retryModelInstallation(): Promise<ModelInstallation>;
}

const activeStatuses = new Set(["PENDING", "DOWNLOADING", "VERIFYING", "ACTIVATING"]);

function formatBytes(bytes: number): string {
  if (bytes <= 0) return "0 GB";
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}

function statusCopy(installation: ModelInstallation): string {
  if (installation.status === "PENDING") return "正在准备安装";
  if (installation.status === "DOWNLOADING") return `正在下载${installation.component_label ?? "模型文件"}`;
  if (installation.status === "PAUSED") return "下载已暂停";
  if (installation.status === "VERIFYING") return "正在校验文件完整性";
  if (installation.status === "ACTIVATING") return "正在启动本地 AI";
  return "";
}

function progressValue(installation: ModelInstallation): number {
  if (installation.status === "VERIFYING") return 96;
  if (installation.status === "ACTIVATING") return 99;
  if (installation.status === "READY") return 100;
  if (installation.bytes_total <= 0) return 0;
  return Math.min(95, Math.round((installation.bytes_downloaded / installation.bytes_total) * 95));
}

export function LocalAiPanel({ api }: { api: ModelApi }) {
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null);
  const [installation, setInstallation] = useState<ModelInstallation | null>(null);
  const [selected, setSelected] = useState<ExperienceProfile>("BALANCED");
  const [busy, setBusy] = useState(false);
  const [loadError, setLoadError] = useState("");

  useEffect(() => {
    let current = true;
    Promise.all([api.getModelCatalog(), api.getModelInstallation()])
      .then(([nextCatalog, nextInstallation]) => {
        if (!current) return;
        setCatalog(nextCatalog);
        setInstallation(nextInstallation);
        const initial = nextInstallation.profile
          ?? nextCatalog.profiles.find((profile) => profile.recommended)?.profile
          ?? nextCatalog.profiles.find((profile) => profile.available)?.profile;
        if (initial) setSelected(initial);
      })
      .catch(() => current && setLoadError("暂时无法读取本地 AI 状态，请稍后重试。"));
    return () => { current = false; };
  }, [api]);

  useEffect(() => {
    if (!installation) return;
    // Active installs poll fast; NOT_INSTALLED polls slowly so a bundled
    // background import (first launch) is picked up without user action.
    const interval = activeStatuses.has(installation.status)
      ? 1_000
      : installation.status === "NOT_INSTALLED"
        ? 3_000
        : null;
    if (interval === null) return;
    let current = true;
    const timer = window.setTimeout(() => {
      api.getModelInstallation()
        .then((next) => current && setInstallation(next))
        .catch(() => undefined);
    }, interval);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [api, installation]);

  const selectedProfile = useMemo(
    () => catalog?.profiles.find((profile) => profile.profile === selected) ?? null,
    [catalog, selected],
  );

  async function run(action: () => Promise<ModelInstallation>) {
    setBusy(true);
    setLoadError("");
    try {
      setInstallation(await action());
    } catch {
      setLoadError("操作没有完成，请检查网络和磁盘空间后重试。");
    } finally {
      setBusy(false);
    }
  }

  const ready = installation?.status === "READY" && installation.ai_available;
  const installing = installation !== null && (activeStatuses.has(installation.status) || installation.status === "PAUSED");
  const progress = installation ? progressValue(installation) : 0;
  // 内嵌模型清单，展示给用户看（如 Qwen3-4B-Instruct-2507（本地问答能力）· BGE-small-zh-v1.5（本地搜索能力））
  const modelNames = (installation?.models ?? [])
    .map((model) => `${model.name}（${model.role}）`)
    .join(" · ");

  return (
    <section className="settings-section local-ai-section">
      <div className="settings-heading">
        <Cpu aria-hidden="true" />
        <div><h2>本地 AI</h2><p>模型只在这台电脑上运行。安装完成后，AI 问答和语义搜索都不会把文档发到互联网。</p></div>
      </div>

      {loadError ? <p className="inline-message error-message" role="alert">{loadError}</p> : null}
      {!catalog || !installation ? (!loadError ? <p className="local-ai-loading">正在检测电脑配置…</p> : null) : ready ? (
        <div className="local-ai-ready">
          <CheckCircle2 aria-hidden="true" />
          <div>
            <strong>本地 AI 已就绪</strong>
            {modelNames ? <small>内置模型：{modelNames}</small> : null}
            <small>现在可以直接到“AI 问答”中询问已导入的资料。</small>
          </div>
          <span className="local-ai-locked" title="内置 AI 组件随应用一起安装，保证开箱即用，不能卸载。"><Lock aria-hidden="true" size={14} />内置组件不可卸载</span>
        </div>
      ) : installing ? (
        <div className="local-ai-progress-card">
          <div className="local-ai-progress-heading"><span><Download aria-hidden="true" size={18} /><strong>{statusCopy(installation)}</strong></span><b>{progress}%</b></div>
          <div aria-label="本地 AI 安装进度" aria-valuemax={100} aria-valuemin={0} aria-valuenow={progress} className="local-ai-progress" role="progressbar"><span style={{ width: `${progress}%` }} /></div>
          <div className="local-ai-progress-meta"><span>{formatBytes(installation.bytes_downloaded)} / {formatBytes(installation.bytes_total)}</span><span>关闭窗口也会继续下载</span></div>
          <div className="local-ai-actions">
            {installation.status === "DOWNLOADING" ? <button className="secondary-button" disabled={busy} onClick={() => run(() => api.pauseModelInstallation())} type="button"><Pause aria-hidden="true" size={16} />暂停下载</button> : null}
            {installation.status === "PAUSED" ? <button className="primary-button compact-button" disabled={busy} onClick={() => run(() => api.resumeModelInstallation())} type="button"><Play aria-hidden="true" size={16} />继续下载</button> : null}
          </div>
        </div>
      ) : installation.status === "FAILED" ? (
        <div className="local-ai-failed">
          <p className="inline-message error-message" role="alert">{installation.error_message || "安装没有完成，请检查网络和磁盘空间后重试。"}</p>
          <button className="primary-button compact-button" disabled={busy} onClick={() => run(() => api.retryModelInstallation())} type="button"><RotateCcw aria-hidden="true" size={16} />重试安装</button>
        </div>
      ) : (
        <>
          <fieldset className="local-ai-profiles"><legend>选择体验</legend>
            {catalog.profiles.map((profile) => (
              <label data-disabled={!profile.available} data-selected={selected === profile.profile} key={profile.profile}>
                <input checked={selected === profile.profile} disabled={!profile.available} name="ai-profile" onChange={() => setSelected(profile.profile)} type="radio" />
                <span><strong>{profile.label}{profile.recommended ? <em>推荐</em> : null}</strong><small>下载约 {formatBytes(profile.download_bytes)} · 安装占用约 {formatBytes(profile.install_bytes)}</small></span>
                {!profile.available ? <i>当前版本暂未开放</i> : null}
              </label>
            ))}
          </fieldset>
          <div className="local-ai-recommendation"><ShieldCheck aria-hidden="true" size={18} /><span><strong>已根据电脑配置推荐</strong><small>{catalog.recommendation_reason}</small></span></div>
          <div className="local-ai-footer"><span><HardDrive aria-hidden="true" size={17} />磁盘可用 {formatBytes(catalog.free_disk_bytes)}</span><button className="primary-button" disabled={busy || !catalog.install_allowed || !selectedProfile?.available} onClick={() => run(() => api.startModelInstallation(selected))} type="button">安装本地 AI</button></div>
        </>
      )}
    </section>
  );
}
