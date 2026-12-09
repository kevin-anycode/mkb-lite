import { Keyboard } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import type { HotkeyConfig } from "../../api/types";

export interface HotkeyApi {
  getHotkey?(): Promise<HotkeyConfig>;
  updateHotkey?(input: {
    enabled: boolean;
    launch_window: boolean;
    accelerator: string;
    quick_enabled: boolean;
    quick_accelerator: string;
  }): Promise<HotkeyConfig>;
}

const MODIFIER_ORDER: Array<[string, string]> = [
  ["ctrlKey", "Ctrl"],
  ["altKey", "Alt"],
  ["shiftKey", "Shift"],
  ["metaKey", "Win"],
];

/** 浏览器 KeyboardEvent → "Ctrl+Alt+K" 规范键位串；不支持的按键返回 null。 */
export function acceleratorFromKeyboardEvent(event: {
  ctrlKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
  metaKey: boolean;
  key: string;
}): string | null {
  const key = event.key;
  if (["Control", "Alt", "Shift", "Meta", "AltGraph"].includes(key)) {
    return null; // 只按了修饰键，继续等待主键
  }
  let mainKey: string | null = null;
  if (/^[a-z]$/i.test(key)) mainKey = key.toUpperCase();
  else if (/^[0-9]$/.test(key)) mainKey = key;
  else if (/^F([1-9]|1[0-9]|2[0-4])$/.test(key)) mainKey = key;
  else if (key === " ") mainKey = "Space";
  if (mainKey === null) return null;

  const modifiers = MODIFIER_ORDER.filter(([property]) => event[property as never]).map(
    ([, label]) => label,
  );
  if (modifiers.length === 0) return null; // 必须至少一个修饰键
  return [...modifiers, mainKey].join("+");
}

export function HotkeyPanel({ api }: { api: HotkeyApi }) {
  const [config, setConfig] = useState<HotkeyConfig | null>(null);
  const [recording, setRecording] = useState(false);
  const [quickRecording, setQuickRecording] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const loadConfig = useCallback(async () => {
    if (!api.getHotkey) return;
    try {
      const next = await api.getHotkey();
      setConfig(next);
    } catch {
      setError("划词搜索配置读取失败，请稍后重试。");
    }
  }, [api]);

  useEffect(() => {
    void loadConfig();
  }, [loadConfig]);

  async function apply(patch: Partial<{ enabled: boolean; launch_window: boolean; accelerator: string }>) {
    if (!api.updateHotkey || !config) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = await api.updateHotkey({
        enabled: patch.enabled ?? config.enabled,
        launch_window: patch.launch_window ?? config.launch_window,
        accelerator: patch.accelerator ?? config.accelerator,
        quick_enabled: config.quick_enabled,
        quick_accelerator: config.quick_accelerator,
      });
      setConfig(next);
      if (next.conflict) {
        setError(next.error ?? "快捷键已被其他程序占用，请换一个组合。");
      } else if (next.enabled && next.registered) {
        setNotice(`快捷键 ${next.accelerator} 已生效，去任意应用选中文字试一试。`);
      } else if (!next.enabled) {
        setNotice("划词搜索已停用，按快捷键不会有任何反应。");
      } else if (next.error) {
        setError(next.error);
      }
    } catch (updateError) {
      setError(updateError instanceof Error && updateError.message ? updateError.message : "保存失败，请稍后重试。");
    } finally {
      setBusy(false);
    }
  }

  async function applyQuick(patch: Partial<{ quick_enabled: boolean; quick_accelerator: string }>) {
    if (!api.updateHotkey || !config) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = await api.updateHotkey({
        enabled: config.enabled,
        launch_window: config.launch_window,
        accelerator: config.accelerator,
        quick_enabled: patch.quick_enabled ?? config.quick_enabled,
        quick_accelerator: patch.quick_accelerator ?? config.quick_accelerator,
      });
      setConfig(next);
      if (next.quick_enabled) {
        setNotice(`快速搜索热键 ${next.quick_accelerator} 已保存，任意界面按下即可即搜。`);
      } else {
        setNotice("快速搜索热键已停用。");
      }
    } catch (updateError) {
      setError(updateError instanceof Error && updateError.message ? updateError.message : "保存失败，请稍后重试。");
    } finally {
      setBusy(false);
    }
  }

  function handleQuickRecordingKeyDown(event: React.KeyboardEvent) {
    event.preventDefault();
    event.stopPropagation();
    if (event.key === "Escape") {
      setQuickRecording(false);
      return;
    }
    const accelerator = acceleratorFromKeyboardEvent(event);
    if (accelerator === null) return;
    setQuickRecording(false);
    void applyQuick({ quick_accelerator: accelerator });
  }

  async function testHotkey() {
    setError("");
    setNotice("");
    const latest = api.getHotkey ? await api.getHotkey().catch(() => null) : null;
    if (!latest) {
      setError("无法读取快捷键状态，请稍后重试。");
      return;
    }
    setConfig(latest);
    if (latest.enabled && latest.registered) {
      setNotice(`自检通过：快捷键 ${latest.accelerator} 已注册生效。`);
    } else if (latest.conflict) {
      setError(latest.error ?? `快捷键 ${latest.accelerator} 已被其他程序占用。`);
    } else if (!latest.enabled) {
      setNotice("划词搜索当前已停用。");
    } else if (latest.error) {
      setError(latest.error);
    }
  }

  function handleRecordingKeyDown(event: React.KeyboardEvent) {
    event.preventDefault();
    event.stopPropagation();
    if (event.key === "Escape") {
      setRecording(false);
      return;
    }
    const accelerator = acceleratorFromKeyboardEvent(event);
    if (accelerator === null) return; // 仅修饰键或不支持的按键：继续等待
    setRecording(false);
    void apply({ accelerator });
  }

  if (!api.getHotkey && !api.updateHotkey) return null;

  return <section className="settings-section" aria-label="划词搜索">
    <div className="settings-heading"><Keyboard aria-hidden="true" /><div>
      <h2>划词搜索</h2>
      <p>在任意应用选中文字后按全局快捷键，MKB 自动搜索选中内容（纯文本会自动恢复剪贴板）。</p>
    </div></div>
    {error && <p className="inline-message error-message" role="alert">{error}</p>}
    {notice && <p className="inline-message success-message" role="status">{notice}</p>}
    <div className="hotkey-row">
      <div className="hotkey-display" aria-live="polite">{config?.accelerator ?? "…"}</div>
      {recording ? (
        <button
          autoFocus
          className="secondary-button compact-button hotkey-recorder"
          data-recording="true"
          onKeyDown={handleRecordingKeyDown}
          onClick={() => setRecording(false)}
          type="button"
        >
          按下新的快捷键（Esc 取消）
        </button>
      ) : (
        <button
          className="secondary-button compact-button"
          disabled={busy || !config}
          onClick={() => {
            setNotice("");
            setError("");
            setRecording(true);
          }}
          type="button"
        >
          修改快捷键
        </button>
      )}
      <button className="text-button" disabled={busy || !config} onClick={() => void testHotkey()} type="button">
        测试快捷键
      </button>
    </div>
    {config && <div className="hotkey-row">
      <div className="hotkey-display" aria-live="polite">{config.quick_accelerator ?? "…"}</div>
      {quickRecording ? (
        <button
          autoFocus
          className="secondary-button compact-button hotkey-recorder"
          data-recording="true"
          onKeyDown={handleQuickRecordingKeyDown}
          onClick={() => setQuickRecording(false)}
          type="button"
        >
          按下新的快捷键（Esc 取消）
        </button>
      ) : (
        <button
          className="secondary-button compact-button"
          disabled={busy || !config}
          onClick={() => {
            setNotice("");
            setError("");
            setQuickRecording(true);
          }}
          type="button"
        >
          修改快捷键
        </button>
      )}
    </div>}
    {config && <label className="switch-row"><span><strong>启用快速搜索热键</strong><small>任意界面按下该键，直接弹出快速搜索小窗即搜文件库。</small></span><span className="ios-switch"><input checked={config.quick_enabled} disabled={busy} onChange={(event) => void applyQuick({ quick_enabled: event.target.checked })} type="checkbox" /><span aria-hidden="true" className="ios-switch-knob" /></span></label>}
    {config && <>
      <label className="switch-row"><span><strong>启用划词搜索</strong><small>停用后快捷键不再响应，配置会保留。</small></span><span className="ios-switch"><input checked={config.enabled} disabled={busy} onChange={(event) => void apply({ enabled: event.target.checked })} type="checkbox" /><span aria-hidden="true" className="ios-switch-knob" /></span></label>
      <label className="switch-row"><span><strong>未开窗时自动打开 MKB 窗口</strong><small>关闭后仅在后台记录，下次打开窗口时再展示搜索结果。</small></span><span className="ios-switch"><input checked={config.launch_window} disabled={busy} onChange={(event) => void apply({ launch_window: event.target.checked })} type="checkbox" /><span aria-hidden="true" className="ios-switch-knob" /></span></label>
      <p className="setting-note">注意：取词依赖复制操作，会临时改写剪贴板。剪贴板里是纯文本时会自动恢复原内容；如果是图片、文件等非文本内容，划词后将被选中的文字覆盖且无法恢复。个别权限较高的窗口（如以管理员运行的应用）无法自动取词，会给出明确提示。</p>
    </>}
  </section>;
}
