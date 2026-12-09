import { HardDrive, LockKeyhole, MonitorCog, Palette } from "lucide-react";

import type { LicenseStatus } from "../../api/types";
import { type Accent, type Density, type Theme, type TypeScale, useAppearanceStore } from "../../settings/appearance-store";
import { CloudModelPanel, type CloudModelApi } from "./CloudModelPanel";
import { HotkeyPanel, type HotkeyApi } from "./HotkeyPanel";
import { LicensePanel, type LicenseApi } from "./LicensePanel";
import { LocalAiPanel, type ModelApi } from "./LocalAiPanel";
import { PetPanel, type PetApi } from "./PetPanel";
import { ShellIntegrationPanel, type ShellApi } from "./ShellIntegrationPanel";
import { StoragePanel, type StorageApi } from "./StoragePanel";

const themes: Array<{ value: Theme; label: string; colors: string[] }> = [
  { value: "spruce-blue", label: "iOS 经典", colors: ["#f2f2f7", "#007aff"] },
  { value: "paper-warm", label: "纸张暖色", colors: ["#f7f4ed", "#8b6b45"] },
  { value: "midnight-blue", label: "深夜蓝", colors: ["#111827", "#60a5fa"] },
  { value: "high-contrast", label: "高对比度", colors: ["#ffffff", "#000000"] },
];
const accents: Array<{ value: Accent; label: string; color: string }> = [
  { value: "blue", label: "蓝色", color: "#007aff" }, { value: "teal", label: "青色", color: "#0f766e" }, { value: "green", label: "绿色", color: "#15803d" }, { value: "orange", label: "橙色", color: "#c2410c" }, { value: "rose", label: "玫红", color: "#be123c" }, { value: "violet", label: "紫色", color: "#7c3aed" },
];

export function SettingsPage({ api, cloudApi, storageApi, hotkeyApi, petApi, shellApi, licenseApi, onLicenseChange, onPickFolder, serviceState }: { api: ModelApi; cloudApi?: CloudModelApi; storageApi?: StorageApi; hotkeyApi?: HotkeyApi; petApi?: PetApi; shellApi?: ShellApi; licenseApi?: LicenseApi; onLicenseChange?: (status: LicenseStatus) => void; onPickFolder: () => Promise<string | null>; serviceState: string }) {
  const appearance = useAppearanceStore();
  return <div className="settings-page page-stack">
    <header className="workspace-header"><div><p className="eyebrow">个性化与隐私</p><h1>设置</h1></div><span className="status-pill"><HardDrive aria-hidden="true" size={15} />{serviceState}</span></header>
    {licenseApi && <LicensePanel api={licenseApi} onChange={onLicenseChange} />}
    <LocalAiPanel api={api} />
    {cloudApi && <CloudModelPanel api={cloudApi} />}
    {storageApi && <StoragePanel api={storageApi} onPickFolder={onPickFolder} />}
    {hotkeyApi && <HotkeyPanel api={hotkeyApi} />}
    {petApi && <PetPanel api={petApi} />}
    {shellApi && <ShellIntegrationPanel api={shellApi} />}
    <section className="settings-section"><div className="settings-heading"><Palette aria-hidden="true" /><div><h2>界面外观</h2><p>更改会立即生效，并在下次启动时保留。</p></div></div>
      <label className="switch-row"><span><strong>跟随 Windows 深浅色</strong><small>系统切换到深色时自动使用深夜蓝。</small></span><span className="ios-switch"><input checked={appearance.followSystem} onChange={(event) => appearance.update({ followSystem: event.target.checked })} type="checkbox" /><span aria-hidden="true" className="ios-switch-knob" /></span></label>
      <fieldset className="setting-field"><legend>主题</legend><div className="theme-grid">{themes.map((theme) => <label className="theme-option" data-selected={appearance.theme === theme.value} key={theme.value}><input checked={appearance.theme === theme.value} name="theme" onChange={() => appearance.update({ theme: theme.value, followSystem: false })} type="radio" /><span className="theme-preview" style={{ background: theme.colors[0] }}><i style={{ background: theme.colors[1] }} /></span><strong>{theme.label}</strong></label>)}</div></fieldset>
      <fieldset className="setting-field"><legend>强调色</legend><div className="accent-row">{accents.map((accent) => <label aria-label={accent.label} className="accent-option" data-selected={appearance.accent === accent.value} key={accent.value} style={{ background: accent.color }}><input checked={appearance.accent === accent.value} name="accent" onChange={() => appearance.update({ accent: accent.value })} type="radio" /><span className="sr-only">{accent.label}</span></label>)}</div></fieldset>
      <div className="setting-columns"><fieldset className="setting-field"><legend>界面密度</legend><div className="segmented-control">{([['comfortable', '舒适'], ['compact', '紧凑']] as Array<[Density, string]>).map(([value, label]) => <label data-selected={appearance.density === value} key={value}><input checked={appearance.density === value} name="density" onChange={() => appearance.update({ density: value })} type="radio" />{label}</label>)}</div></fieldset><label className="select-setting" htmlFor="type-scale"><span>文字大小</span><select id="type-scale" onChange={(event) => appearance.update({ typeScale: Number(event.target.value) as TypeScale })} value={appearance.typeScale}>{[90, 100, 110, 125, 150].map((scale) => <option key={scale} value={scale}>{scale}%</option>)}</select></label></div>
    </section>
    <section className="settings-section"><div className="settings-heading"><LockKeyhole aria-hidden="true" /><div><h2>本地隐私</h2><p>文档内容默认不会离开这台电脑。只有你主动配置联网模型或第三方连接后，相应内容才会按你的设置发送。</p></div></div><div className="privacy-card"><MonitorCog aria-hidden="true" /><span><strong>本机知识服务</strong><small>{serviceState} · 仅监听 127.0.0.1，并由应用内部授权访问。</small></span></div></section>
  </div>;
}
