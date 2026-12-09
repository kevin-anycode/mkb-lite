import { Cloud, PlugZap, RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";

import type { CloudModelPreset, CloudModelStatus, CloudModelTestResult } from "../../api/types";
import { InfoHint } from "../../components/InfoHint";

export interface CloudModelApi {
  getCloudModelPresets(): Promise<CloudModelPreset[]>;
  getCloudModel(): Promise<CloudModelStatus>;
  updateCloudModel(input: {
    provider: string;
    baseUrl: string;
    model: string;
    path?: string;
    enabled: boolean;
    apiKey?: string;
  }): Promise<CloudModelStatus>;
  clearCloudModel(): Promise<void>;
  testCloudModel(): Promise<CloudModelTestResult>;
  listCloudModels(input?: { baseUrl?: string; apiKey?: string }): Promise<string[]>;
}

export function CloudModelPanel({ api }: { api: CloudModelApi }) {
  const [presets, setPresets] = useState<CloudModelPreset[]>([]);
  const [status, setStatus] = useState<CloudModelStatus | null>(null);
  const [provider, setProvider] = useState("deepseek");
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [enabled, setEnabled] = useState(false);
  const [models, setModels] = useState<string[]>([]);
  const [modelNote, setModelNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [testResult, setTestResult] = useState("");

  useEffect(() => {
    let active = true;
    Promise.all([api.getCloudModelPresets(), api.getCloudModel()])
      .then(([nextPresets, nextStatus]) => {
        if (!active) return;
        setPresets(nextPresets);
        setStatus(nextStatus);
        setProvider(nextStatus.provider || "deepseek");
        // 未配置过时，直接把默认服务商的预设地址/模型真正填入表单，
        // 避免用户看到的是占位符却以为已填好、按钮全部灰着。
        if (nextStatus.base_url && nextStatus.model) {
          setBaseUrl(nextStatus.base_url);
          setModel(nextStatus.model);
        } else {
          const fallback =
            nextPresets.find((item) => item.id === (nextStatus.provider || "deepseek")) ??
            nextPresets.find((item) => item.id === "deepseek");
          if (fallback) {
            setProvider(fallback.id);
            setBaseUrl(fallback.base_url);
            setModel(fallback.model);
          }
        }
        setEnabled(nextStatus.enabled);
      })
      .catch(() => active && setError("云端模型配置暂时读取不到，请稍后重试。"));
    return () => { active = false; };
  }, [api]);

  function pickPreset(id: string) {
    setProvider(id);
    const preset = presets.find((item) => item.id === id);
    if (preset) {
      setBaseUrl(preset.base_url);
      setModel(preset.model);
    }
    // 服务商变了，之前拉到的模型列表不再适用。
    setModels([]);
    setModelNote("");
  }

  async function fetchModels() {
    setBusy(true);
    setModelNote("");
    setError("");
    try {
      const list = await api.listCloudModels({ baseUrl, apiKey: apiKey || undefined });
      setModels(list);
      // 已经填过的模型名列表里也有 → 保持选中；没填 → 直接选中第一个。
      setModel((current) => (current && list.includes(current) ? current : current || list[0]));
      setModelNote(`已获取 ${list.length} 个可用模型，下拉即可选择；要自己填别的名字就点「手动输入」。`);
    } catch (fetchError) {
      setModels([]);
      const reason = fetchError instanceof Error && fetchError.message ? fetchError.message : "";
      setModelNote(reason ? `获取模型列表没有成功：${reason} 仍可手动填写模型名。` : "获取模型列表没有成功，仍可手动填写模型名。");
    } finally {
      setBusy(false);
    }
  }

  async function save(nextEnabled: boolean) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = await api.updateCloudModel({
        provider,
        baseUrl,
        model,
        enabled: nextEnabled,
        apiKey: apiKey || undefined,
      });
      setStatus(next);
      setEnabled(next.enabled);
      setApiKey("");
      setNotice(next.enabled ? "已启用：AI 问答将优先使用云端模型，回答旁会标出「云端」。" : next.has_key ? "已停用云端回答，配置已保留。" : "已保存云端模型配置。");
    } catch (saveError) {
      setError(saveError instanceof Error && saveError.message ? saveError.message : "保存没有成功，请检查后重试。");
    } finally {
      setBusy(false);
    }
  }

  async function removeConfig() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api.clearCloudModel();
      const fresh = await api.getCloudModel();
      setStatus(fresh);
      setEnabled(false);
      setTestResult("");
      setNotice("已清除云端模型配置和 API Key。");
    } catch {
      setError("清除没有成功，请稍后重试。");
    } finally {
      setBusy(false);
    }
  }

  async function runTest() {
    setBusy(true);
    setTestResult("");
    setError("");
    try {
      // 先保存（不启用），测试才有配置可用。
      await api.updateCloudModel({
        provider, baseUrl, model, enabled: enabled && false, apiKey: apiKey || undefined,
      });
      setStatus(await api.getCloudModel());
      const result = await api.testCloudModel();
      setTestResult(`连接正常，${(result.latency_ms / 1000).toFixed(1)} 秒返回：「${result.sample}」`);
    } catch {
      setTestResult("");
      setError("连接测试没有成功，请检查 API Key、模型名和网络后重试。");
    } finally {
      setBusy(false);
    }
  }

  const active = status?.enabled === true;

  return (
    <section className="settings-section">
      <div className="settings-heading">
        <Cloud aria-hidden="true" />
        <div><h2>云端模型（可选）</h2><p>本地 AI 慢？配置一个互联网模型 API，AI 问答会优先走云端，失败自动回落本机。</p></div>
        <span className={active ? "status-pill cloud-on" : "status-pill"}>{active ? "已启用云端回答" : "未启用（使用本机模型）"}</span>
      </div>

      {error && <p className="inline-message error-message" role="alert">{error}</p>}
      {notice && <p className="inline-message success-message" role="status">{notice}</p>}

      <div className="cloud-form">
        <label className="cloud-field" htmlFor="cloud-provider"><span>服务商</span>
          <select id="cloud-provider" onChange={(event) => pickPreset(event.target.value)} value={provider}>
            {presets.map((preset) => <option key={preset.id} value={preset.id}>{preset.label}</option>)}
          </select>
        </label>
        <label className="cloud-field" htmlFor="cloud-base-url"><span>接口地址{provider === "custom" ? "" : "（预设）"}</span>
          <input id="cloud-base-url" onChange={(event) => { setBaseUrl(event.target.value); setModels([]); setModelNote(""); setProvider("custom"); }} placeholder="https://api.deepseek.com/v1" value={baseUrl} />
        </label>
        <div className="cloud-field">
          <span>模型名称</span>
          <div className="cloud-field-row">
            {models.length > 0 ? (
              <select
                id="cloud-model-name"
                onChange={(event) => setModel(event.target.value)}
                value={model}
              >
                {!models.includes(model) && <option value={model}>{model}（当前填写）</option>}
                {models.map((item) => <option key={item} value={item}>{item}</option>)}
              </select>
            ) : (
              <input
                id="cloud-model-name"
                onChange={(event) => { setModel(event.target.value); setProvider("custom"); }}
                placeholder="deepseek-chat"
                value={model}
              />
            )}
            {models.length > 0 ? (
              <>
                <button
                  className="secondary-button"
                  disabled={busy || !baseUrl || (!apiKey && !status?.has_key)}
                  onClick={fetchModels}
                  title="重新从服务商拉取模型列表"
                  type="button"
                ><RefreshCw aria-hidden="true" size={15} />刷新列表</button>
                <button
                  className="secondary-button"
                  disabled={busy}
                  onClick={() => { setModels([]); setModelNote(""); }}
                  title="隐藏列表，恢复手动填写模型名"
                  type="button"
                >手动输入</button>
              </>
            ) : (
              <button
                className="secondary-button"
                disabled={busy || !baseUrl || (!apiKey && !status?.has_key)}
                onClick={fetchModels}
                title={!apiKey && !status?.has_key ? "先填写 API Key（或已保存过 Key）才能获取模型列表" : "从服务商拉取当前可用的模型"}
                type="button"
              ><RefreshCw aria-hidden="true" size={15} />获取模型列表</button>
            )}
          </div>
          {modelNote && <small className="cloud-model-note">{modelNote}</small>}
        </div>
        <label className="cloud-field" htmlFor="cloud-api-key"><span>API Key{status?.has_key ? `（已保存 ${status.key_preview}）` : ""}<InfoHint text="密钥仅保存在本机，不会上传；启用云端后，仅「AI 问答」请求会发送给你选择的服务商。" topic="privacy" /></span>
          <input autoComplete="off" id="cloud-api-key" onChange={(event) => setApiKey(event.target.value)} placeholder={status?.has_key ? "留空则继续使用已保存的 Key" : "sk-…"} type="password" value={apiKey} />
        </label>

        <label className="cloud-toggle">
          <input checked={enabled} onChange={(event) => {
            const next = event.target.checked;
            if (next && !apiKey && !status?.has_key) {
              event.preventDefault();
              setError("请先在上方填写 API Key，再开启云端回答。");
              (document.querySelector("#cloud-api-key") as HTMLInputElement | null)?.focus();
              return;
            }
            setError("");
            setEnabled(next);
            void save(next);
          }} type="checkbox" />
          <span><strong>优先使用云端模型回答</strong><small>{status?.configured ? "勾选立即生效：AI 问答走云端（通常 2–6 秒）；云端不可用时自动回落本机。仅「AI 问答」使用云端，邮件分析始终在本机完成。" : "先保存服务商、模型名和 API Key 后，即可勾选启用。"}</small></span>
        </label>

        <p className="cloud-privacy">隐私提示：启用后，你在「AI 问答」中的问题和检索到的资料片段会发送给你选择的服务商。不启用时，一切数据仍然不出本机。</p>

        <div className="cloud-actions">
          <button className="secondary-button" disabled={busy || !baseUrl || !model} onClick={runTest} type="button"><PlugZap aria-hidden="true" size={16} />测试连接</button>
          <button className="primary-button compact-button" disabled={busy || !baseUrl || !model} onClick={() => save(enabled)} type="button">保存配置</button>
          {status?.has_key && <button className="inline-link" disabled={busy} onClick={removeConfig} type="button">清除云端配置</button>}
        </div>
        {!status?.has_key && !apiKey && <p className="cloud-key-hint">输入 API Key 后即可勾选启用（勾选即保存并生效）；不填 Key 也可先「保存配置」。</p>}
        {testResult && <p className="cloud-test-result" role="status">{testResult}</p>}
      </div>
    </section>
  );
}
