import { FolderSymlink, MousePointer2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

import type { ShellIntegrationStatus } from "../../api/types";

export interface ShellApi {
  getShellIntegration?(): Promise<ShellIntegrationStatus>;
  installShellIntegration?(): Promise<ShellIntegrationStatus>;
  uninstallShellIntegration?(): Promise<ShellIntegrationStatus>;
}

/** 资源管理器右键集成面板（功能 2）：设置页开关，HKCU 注册，全程免管理员。 */
export function ShellIntegrationPanel({ api }: { api: ShellApi }) {
  const [status, setStatus] = useState<ShellIntegrationStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const loadStatus = useCallback(async () => {
    if (!api.getShellIntegration) return;
    try {
      setStatus(await api.getShellIntegration());
    } catch {
      setError("右键菜单状态读取失败，请稍后重试。");
    }
  }, [api]);

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  async function toggle(install: boolean) {
    if (!api.installShellIntegration || !api.uninstallShellIntegration) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const next = install
        ? await api.installShellIntegration()
        : await api.uninstallShellIntegration();
      setStatus(next);
      if (install && !next.script_found) {
        setError("菜单已注册，但通知脚本缺失，右键动作暂时无法执行。");
      } else if (install) {
        setNotice("已加入右键菜单：文件或文件夹右键即可「加入文件库」「用 MKB 搜索内容」。");
      } else {
        setNotice("右键菜单已移除，立即生效（无需重启资源管理器）。");
      }
    } catch {
      setError(install ? "注册右键菜单失败，请确认当前用户可写注册表。" : "移除右键菜单失败，请稍后重试。");
    } finally {
      setBusy(false);
    }
  }

  if (!api.getShellIntegration && !api.installShellIntegration) return null;

  return <section className="settings-section" aria-label="资源管理器右键菜单">
    <div className="settings-heading"><MousePointer2 aria-hidden="true" /><div>
      <h2>资源管理器右键菜单</h2>
      <p>在文件或文件夹的右键菜单里加入「加入文件库」和「用 MKB 搜索内容」（写入当前用户注册表，无需管理员）。</p>
    </div></div>
    {error && <p className="inline-message error-message" role="alert">{error}</p>}
    {notice && <p className="inline-message success-message" role="status">{notice}</p>}
    {status && <>
      <label className="switch-row">
        <span>
          <strong>启用右键菜单</strong>
          <small>
            {status.installed
              ? `已启用（${status.keys_present}/${status.keys_total} 项）。导入不会移动源文件，可在任务中心跟踪。`
              : `未启用（${status.keys_present}/${status.keys_total} 项）。`}
            {status.installed && !status.script_found ? " 通知脚本缺失，请重新部署后重试。" : ""}
          </small>
        </span>
        <span className="ios-switch">
          <input
            checked={status.installed}
            disabled={busy}
            onChange={(event) => void toggle(event.target.checked)}
            type="checkbox"
          />
          <span aria-hidden="true" className="ios-switch-knob" />
        </span>
      </label>
      <p className="setting-note"><FolderSymlink aria-hidden="true" size={13} /> 多选文件会合并为一条导入任务；Windows 11 的菜单项位于「显示更多选项」二级菜单。卸载 MKB 时菜单会一并移除。</p>
      <p className="setting-note">命令预览（排查固定路径依赖用）：<code>{status.command_preview}</code></p>
    </>}
  </section>;
}
