import {
  ArrowDownToLine,
  ArrowUpFromLine,
  BellOff,
  CheckCircle2,
  Copy,
  EyeOff,
  FolderOpen,
  LoaderCircle,
  MessagesSquare,
  Monitor,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type {
  LanConversation,
  LanConversationSendResult,
  LanDiagnostics,
  LanFirewallRepair,
  LanNetworkCheck,
  LanMessage,
  LanPeer,
  LanSettings,
  LanSettingsUpdate,
  LanStatus,
  LanTransfer,
} from "../../api/types";
import { InfoHint } from "../../components/InfoHint";
import { transferErrorText } from "./transfer-errors";

export interface LanApi {
  getLanStatus(): Promise<LanStatus>;
  updateLanSettings(patch: LanSettingsUpdate): Promise<{ settings: LanSettings; status: LanStatus }>;
  getLanSettings(): Promise<{ settings: LanSettings; status: LanStatus }>;
  listLanPeers(): Promise<LanPeer[]>;
  blockLanPeer(deviceId: string, blocked: boolean): Promise<void>;
  listLanConversations(): Promise<LanConversation[]>;
  listLanMessages(before?: string, limit?: number, conversationId?: string): Promise<{ items: LanMessage[]; total: number; unread: number }>;
  sendLanMessage(body: string, replyTo?: string, toDeviceId?: string): Promise<LanMessage>;
  markLanRead(conversationId?: string): Promise<number>;
  listLanTransfers(limit?: number): Promise<LanTransfer[]>;
  lanAvatarUrl?(deviceId: string): Promise<string | null>;
  uploadLanAvatarFromPath?(path: string): Promise<unknown>;
  confirmLanTransfer(id: string, accept: boolean): Promise<unknown>;
  declineLanTransfer(id: string): Promise<unknown>;
  cancelLanTransfer(id: string): Promise<unknown>;
  sendLanPaths(deviceId: string, paths: string[], note?: string): Promise<LanTransfer>;
  sendLanPathsToConversation?(conversationId: string, paths: string[], note?: string): Promise<LanConversationSendResult>;
  uploadLanDroppedFiles?(files: File[]): Promise<string[]>;
  getLanDiagnostics(): Promise<LanDiagnostics>;
  runLanNetworkCheck(): Promise<LanNetworkCheck>;
  restartLan(): Promise<LanStatus>;
  repairLanFirewall(): Promise<LanFirewallRepair>;
}

type Tab = "devices" | "transfers";

const transferStatusText: Record<LanTransfer["status"], string> = {
  accepted: "等待传输",
  transferring: "传输中",
  done: "已完成",
  failed: "失败",
  rejected: "已拒绝",
  waiting_confirm: "等待确认",
};

function formatBytes(value: number): string {
  if (!Number.isFinite(value) || value <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let size = value;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${size >= 100 || unit === 0 ? Math.round(size) : size.toFixed(1)} ${units[unit]}`;
}

function formatSpeed(bytesPerSecond: number): string {
  if (!Number.isFinite(bytesPerSecond) || bytesPerSecond <= 0) return "";
  return `${formatBytes(bytesPerSecond)}/s`;
}

function formatLastSeen(peer: LanPeer): string {
  if (peer.online) return "在线";
  if (!peer.last_seen_at) return "从未上线";
  const date = new Date(peer.last_seen_at);
  if (Number.isNaN(date.getTime())) return "离线";
  const minutes = Math.max(1, Math.round((Date.now() - date.getTime()) / 60_000));
  if (minutes < 60) return `${minutes} 分钟前在线`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} 小时前在线`;
  return `${Math.round(hours / 24)} 天前在线`;
}

function etaText(transfer: LanTransfer, speed: number): string {
  if (!speed || transfer.status !== "transferring") return "";
  const remaining = transfer.total_bytes - transfer.done_bytes;
  if (remaining <= 0) return "";
  const seconds = Math.round(remaining / speed);
  if (seconds < 60) return `约 ${seconds} 秒`;
  return `约 ${Math.round(seconds / 60)} 分钟`;
}

function progressOf(transfer: LanTransfer): number {
  if (transfer.status === "done") return 100;
  if (transfer.total_bytes <= 0) return 0;
  return Math.max(0, Math.min(100, Math.round((transfer.done_bytes / transfer.total_bytes) * 100)));
}

function itemsSummary(transfer: LanTransfer): string {
  const count = transfer.items.length;
  const first = transfer.items[0]?.name ?? "文件";
  const label = count > 1 ? `${first} 等 ${count} 个文件` : first;
  return `${label} · ${formatBytes(transfer.total_bytes)}`;
}

export function LanPage({
  api,
  onPickFiles,
  onPickFolder,
  onReveal,
  onOpenChat,
  initialMessageId,
}: {
  api: LanApi;
  onPickFiles?: () => Promise<string[]>;
  onPickFolder?: () => Promise<string | null>;
  onReveal?: (path: string) => void;
  onOpenChat?: () => void;
  initialMessageId?: string;
}) {
  const [tab, setTab] = useState<Tab>("devices");
  const [status, setStatus] = useState<LanStatus | null>(null);
  const [settings, setSettings] = useState<LanSettings | null>(null);
  const [peers, setPeers] = useState<LanPeer[]>([]);
  const [transfers, setTransfers] = useState<LanTransfer[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const [diagnostics, setDiagnostics] = useState<LanDiagnostics | null>(null);
  const [diagnosticsBusy, setDiagnosticsBusy] = useState(false);
  const [networkCheck, setNetworkCheck] = useState<LanNetworkCheck | null>(null);
  const [networkCheckBusy, setNetworkCheckBusy] = useState(false);
  const [restarting, setRestarting] = useState(false);
  const [repairing, setRepairing] = useState(false);
  const speedsRef = useRef<Map<string, { bytes: number; at: number }>>(new Map());

  const refreshStatus = useCallback(async () => {
    try {
      const next = await api.getLanStatus();
      setStatus(next);
      setError("");
    } catch {
      setError("局域网状态暂时无法读取，本机服务可能还在启动。");
    }
  }, [api]);


  const refreshSettings = useCallback(async () => {
    try {
      const result = await api.getLanSettings();
      setSettings(result.settings);
      setStatus(result.status);
    } catch {
      // 旧版本服务没有该接口时，设置区退化为只读提示。
    }
  }, [api]);

  useEffect(() => {
    void refreshStatus();
    void refreshSettings();
    const timer = window.setInterval(() => void refreshStatus(), 5000);
    return () => window.clearInterval(timer);
  }, [refreshStatus, refreshSettings]);

  // 设备页在线状态：进入设备页时 3s 刷新，离开后停掉，避免无意义轮询。
  useEffect(() => {
    if (tab !== "devices") return;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      try {
        const items = await api.listLanPeers();
        if (!active) return;
        setPeers(items);
      } catch {
        if (active) setError("设备列表暂时无法读取。");
      }
      if (active) timer = setTimeout(() => void load(), 3000);
    };
    void load();
    return () => {
      active = false;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [api, tab]);


  // 传输页：有进行中的任务时 1s 刷新，否则 5s。
  useEffect(() => {
    if (tab !== "transfers") return;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      let running = false;
      try {
        const items = await api.listLanTransfers();
        if (!active) return;
        setTransfers(items);
        running = items.some(
          (item) => item.status === "transferring" || item.status === "accepted",
        );
      } catch {
        if (active) setError("传输记录暂时无法读取。");
      }
      if (active) timer = setTimeout(() => void load(), running ? 1000 : 5000);
    };
    void load();
    return () => {
      active = false;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [api, tab]);

  const onlinePeers = useMemo(() => peers.filter((peer) => peer.online && !peer.blocked), [peers]);

  const applySettings = useCallback(
    async (patch: LanSettingsUpdate, message = "") => {
      setBusy("settings");
      try {
        const result = await api.updateLanSettings(patch);
        setSettings(result.settings);
        setStatus(result.status);
        setError("");
        if (message) setNotice(message);
      } catch {
        setError("设置没有保存成功，请稍后重试。");
      } finally {
        setBusy("");
      }
    },
    [api],
  );

  async function pickAndSend(deviceId: string) {
    if (!onPickFiles) return;
    setBusy(`send:${deviceId}`);
    try {
      const paths = await onPickFiles();
      if (paths.length === 0) return;
      await api.sendLanPaths(deviceId, paths);
      setNotice(`已开始发送 ${paths.length} 个文件。`);
      setTab("transfers");
    } catch {
      setError("文件没有发送出去，请确认对方在线后重试。");
    } finally {
      setBusy("");
    }
  }


  async function toggleBlock(peer: LanPeer) {
    setBusy(`block:${peer.device_id}`);
    try {
      await api.blockLanPeer(peer.device_id, !peer.blocked);
      setPeers((current) =>
        current.map((item) =>
          item.device_id === peer.device_id ? { ...item, blocked: !item.blocked } : item,
        ),
      );
      setNotice(peer.blocked ? `已解除对 ${peer.display_name} 的屏蔽。` : `已屏蔽 ${peer.display_name}。`);
    } catch {
      setError("屏蔽操作失败，请稍后重试。");
    } finally {
      setBusy("");
    }
  }

  async function confirmTransfer(transfer: LanTransfer, accept: boolean) {
    setBusy(`confirm:${transfer.id}`);
    try {
      if (accept) await api.confirmLanTransfer(transfer.id, true);
      else await api.declineLanTransfer(transfer.id);
      const items = await api.listLanTransfers();
      setTransfers(items);
      setNotice(accept ? "已接收文件，正在传输。" : "已拒绝这次传输。");
    } catch {
      setError("确认操作失败，请稍后重试。");
    } finally {
      setBusy("");
    }
  }

  async function cancelTransfer(transfer: LanTransfer) {
    setBusy(`cancel:${transfer.id}`);
    try {
      await api.cancelLanTransfer(transfer.id);
      const items = await api.listLanTransfers();
      setTransfers(items);
    } catch {
      setError("取消失败，请稍后重试。");
    } finally {
      setBusy("");
    }
  }

  async function runDiagnostics() {
    setDiagnosticsBusy(true);
    try {
      setDiagnostics(await api.getLanDiagnostics());
      setError("");
    } catch {
      setError("排查没有完成，本机服务可能还在启动，稍后再试一次。");
    } finally {
      setDiagnosticsBusy(false);
    }
  }

  async function runNetworkCheck() {
    setNetworkCheckBusy(true);
    try {
      setNetworkCheck(await api.runLanNetworkCheck());
      setError("");
    } catch {
      setError("网络体检没有完成，本机服务可能还没起来，稍后再试一次。");
    } finally {
      setNetworkCheckBusy(false);
    }
  }

  async function restartService() {
    setRestarting(true);
    try {
      const next = await api.restartLan();
      setStatus(next);
      setNetworkCheck(null);
      if (next.running) {
        setError("");
        setNotice("局域网服务已重新启动，正在等同事上线。");
      } else if (next.last_error) {
        setNotice("");
        setError(`重新启动仍未成功：${next.last_error}`);
        setNetworkCheck(await api.runLanNetworkCheck());
      } else {
        setNotice("已重新启动，正在等待网络就绪…");
      }
    } catch {
      setError("重新启动失败，请稍后再试。");
    } finally {
      setRestarting(false);
    }
  }

  async function repairFirewall() {
    setRepairing(true);
    try {
      const result = await api.repairLanFirewall();
      setDiagnostics(await api.getLanDiagnostics());
      await refreshStatus();
      if (result.state === "rule_present") {
        setError("");
        setNotice("已经允许 MKB 使用网络，同事很快就能看到你了。");
      } else if (result.needs_admin) {
        setNotice("");
        setError("还没有获得允许。可以再点一次「允许访问」，在系统弹窗里点「是」。");
      } else {
        setNotice("");
        setError("这次没有成功。可以再点一次「允许访问」；如果一直不行，请 IT 同事看看「高级信息」。");
      }
    } catch {
      setError("没有成功，请稍后再点一次「允许访问」。");
    } finally {
      setRepairing(false);
    }
  }

  // 速率 = 两次轮询之间 done_bytes 的增量；没有进度时保留上次采样点，避免被
  // 轮询间隔摊薄成「0 B/s」。
  const speeds = useMemo(() => {
    const now = Date.now();
    const result = new Map<string, number>();
    for (const item of transfers) {
      const previous = speedsRef.current.get(item.id);
      if (previous && item.done_bytes > previous.bytes) {
        const elapsed = Math.max(0.3, (now - previous.at) / 1000);
        result.set(item.id, (item.done_bytes - previous.bytes) / elapsed);
        speedsRef.current.set(item.id, { bytes: item.done_bytes, at: now });
      } else if (!previous) {
        speedsRef.current.set(item.id, { bytes: item.done_bytes, at: now });
      }
    }
    return result;
  }, [transfers]);

  const muted = Boolean(status?.muted_until && new Date(status.muted_until).getTime() > Date.now());
  const waitingConfirm = transfers.filter(
    (item) => item.direction === "in" && item.status === "waiting_confirm",
  ).length;
  const unread = status?.unread ?? 0;
  // 兜底入口：不依赖后端开窗脚本/浏览器，直接在当前窗口切到聊天视图。
  const chatWindowUrl = useMemo(() => {
    const params = new URLSearchParams(window.location.search);
    params.set("view", "chat");
    params.delete("message");
    return `${window.location.pathname}?${params.toString()}`;
  }, []);

  // 旧消息高亮深链：内嵌聊天已移除，直接带过去独立聊天窗。
  const navigatedForMessageRef = useRef(false);
  useEffect(() => {
    if (!initialMessageId || navigatedForMessageRef.current) return;
    navigatedForMessageRef.current = true;
    window.location.href = chatWindowUrl;
  }, [initialMessageId, chatWindowUrl]);

  return (
    <div className="page-stack lan-page">
      <header className="workspace-header">
        <div>
          <p className="eyebrow">局域网协作</p>
          <h1>局域网</h1>
          <InfoHint
            text="同一局域网内的 MKB 会自动出现在这里，不需要加好友或配对。消息和文件只在本机与对方之间直连传输。"
            topic="lan"
          />
        </div>
        <div className="lan-header-meta">
          {onOpenChat && (
            <>
              <button
                className="primary-button lan-open-chat"
                onClick={onOpenChat}
                type="button"
              >
                <MessagesSquare aria-hidden="true" size={15} /> 打开聊天
                {unread > 0 && (
                  <span aria-label={`${unread} 条未读`} className="tab-badge">
                    {unread > 99 ? "99+" : unread}
                  </span>
                )}
              </button>
              <a className="text-button lan-open-chat-inline" href={chatWindowUrl}>
                在当前窗口打开
                {unread > 0 && (
                  <span aria-label={`${unread} 条未读`} className="tab-badge">
                    {unread > 99 ? "99+" : unread}
                  </span>
                )}
              </a>
            </>
          )}
          {muted && (
            <span className="lan-chip">
              <BellOff aria-hidden="true" size={13} /> 免打扰
            </span>
          )}
          {status && !status.visible && (
            <span className="lan-chip">
              <EyeOff aria-hidden="true" size={13} /> 隐身
            </span>
          )}
          <span className="status-pill" data-live={status?.running ?? false}>
            {!status ? (
              <>
                <LoaderCircle aria-hidden="true" className="spin" size={14} /> 正在读取
              </>
            ) : status.running ? (
              <>
                <Wifi aria-hidden="true" size={14} /> {status.online} 台在线
              </>
            ) : status.last_error ? (
              // LAN 线程报了启动错误：不是还在启动，把真相亮出来
              <>
                <ShieldAlert aria-hidden="true" size={14} /> 启动失败，原因见下方
              </>
            ) : status.enabled ? (
              // 服务刚启动时 LAN 线程还在握手/绑定端口，先别急着说「未开启」。
              <>
                <LoaderCircle aria-hidden="true" className="spin" size={14} /> 正在启动
              </>
            ) : (
              <>
                <WifiOff aria-hidden="true" size={14} /> 未开启
              </>
            )}
          </span>
        </div>
      </header>

      {status?.last_error && (
        <section aria-label="局域网启动失败" className="lan-startup-error" role="alert">
          <div className="lan-startup-error-head">
            <ShieldAlert aria-hidden="true" size={20} />
            <div>
              <strong>局域网服务没能启动，聊天暂时不可用</strong>
              <p>常见原因：身份密钥文件被只读/权限限制（例如 C 盘迁移过的电脑），或 Windows 防火墙拦截。</p>
            </div>
          </div>
          <p className="lan-startup-error-detail">{status.last_error}</p>
          <div className="lan-startup-error-actions">
            <button
              className="primary-button"
              disabled={repairing}
              onClick={() => void repairFirewall()}
              type="button"
            >
              {repairing ? (
                <>
                  <LoaderCircle aria-hidden="true" className="spin" size={15} /> 正在请求…
                </>
              ) : (
                <>
                  <ShieldCheck aria-hidden="true" size={15} /> 允许网络访问
                </>
              )}
            </button>
            <button
              className="text-button"
              disabled={networkCheckBusy}
              onClick={() => void runNetworkCheck()}
              type="button"
            >
              {networkCheckBusy ? (
                <>
                  <LoaderCircle aria-hidden="true" className="spin" size={14} /> 体检中…
                </>
              ) : (
                <>
                  <RefreshCw aria-hidden="true" size={14} /> 运行网络体检
                </>
              )}
            </button>
            <button
              className="text-button"
              disabled={restarting}
              onClick={() => void restartService()}
              type="button"
            >
              {restarting ? (
                <>
                  <LoaderCircle aria-hidden="true" className="spin" size={14} /> 重启中…
                </>
              ) : (
                "重新启动服务"
              )}
            </button>
          </div>
          {networkCheck && (
            <ul aria-label="网络体检结果" className="lan-check-list">
              {networkCheck.checks.map((item) => (
                <li data-ok={item.ok} key={item.key}>
                  {item.ok ? (
                    <CheckCircle2 aria-hidden="true" size={15} />
                  ) : (
                    <ShieldAlert aria-hidden="true" size={15} />
                  )}
                  <div>
                    <strong>{item.label}</strong>
                    <small>{item.detail}</small>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {error && (
        <p className="inline-message error-message" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="inline-message lan-notice" role="status">
          {notice}
          <button
            aria-label="关闭提示"
            className="lan-notice-close"
            onClick={() => setNotice("")}
            type="button"
          >
            <X aria-hidden="true" size={14} />
          </button>
        </p>
      )}

      {status && !status.enabled ? (
        <section className="task-panel lan-disabled">
          <div className="detail-empty">
            <WifiOff aria-hidden="true" />
            <h3>局域网协作已关闭</h3>
            <p>开启后，同一局域网的 MKB 会自动组成一个群聊，可以直接发消息和文件。</p>
            <button
              className="primary-button"
              disabled={busy === "settings"}
              onClick={() => void applySettings({ enabled: true }, "局域网协作已开启。")}
              type="button"
            >
              开启局域网协作
            </button>
          </div>
        </section>
      ) : (
        <>
          <div className="mail-tabs lan-tabs" role="tablist" aria-label="局域网功能区">
            <button
              aria-selected={tab === "devices"}
              className="mail-tab"
              data-active={tab === "devices"}
              onClick={() => setTab("devices")}
              role="tab"
              type="button"
            >
              设备
              {onlinePeers.length > 0 && <span className="tab-count">{onlinePeers.length}</span>}
            </button>
            <button
              aria-selected={tab === "transfers"}
              className="mail-tab"
              data-active={tab === "transfers"}
              onClick={() => setTab("transfers")}
              role="tab"
              type="button"
            >
              传输
              {waitingConfirm > 0 && (
                <span aria-label={`${waitingConfirm} 个文件等待确认`} className="tab-badge">
                  {waitingConfirm}
                </span>
              )}
            </button>
          </div>


          {tab === "devices" && (
            <div className="lan-device-stack">
              <section aria-label="本机信息" className="task-panel lan-local-card">
                <div className="panel-heading">
                  <div>
                    <h2>本机</h2>
                    <p>{status?.display_name}</p>
                  </div>
                </div>
                {settings && (
                  <div className="lan-settings">
                    <label className="lan-switch" htmlFor="lan-visible">
                      <span>
                        <strong>隐身</strong>
                        <small>别人看不到你，但你仍能看到别人并主动发消息。</small>
                      </span>
                      <input
                        checked={!settings.visible}
                        disabled={busy === "settings"}
                        id="lan-visible"
                        onChange={(event) =>
                          void applySettings(
                            { visible: !event.target.checked },
                            event.target.checked ? "已隐身。" : "已恢复可见。",
                          )
                        }
                        type="checkbox"
                      />
                    </label>
                    <label className="lan-switch" htmlFor="lan-auto-accept">
                      <span>
                        <strong>自动接收高风险文件</strong>
                        <small>
                          可执行文件（.exe/.bat/.ps1 等）与单个大于 2GB 的文件默认需要点确认，
                          打开后自动接收。
                        </small>
                      </span>
                      <input
                        checked={settings.auto_accept_high_risk}
                        disabled={busy === "settings"}
                        id="lan-auto-accept"
                        onChange={(event) =>
                          void applySettings(
                            { auto_accept_high_risk: event.target.checked },
                            event.target.checked
                              ? "高风险文件将自动接收。"
                              : "高风险文件改为需要确认。",
                          )
                        }
                        type="checkbox"
                      />
                    </label>
                    <div className="lan-settings-row">
                      <span>
                        <strong>免打扰</strong>
                        <small>不冒泡、不闪烁、不晃头；消息照常入库，高风险确认卡仍会显示。</small>
                      </span>
                      <div className="lan-inline-actions">
                        <button
                          className="text-button"
                          disabled={busy === "settings"}
                          onClick={() =>
                            void applySettings(
                              { muted_until: new Date(Date.now() + 30 * 60_000).toISOString() },
                              "已开启 30 分钟免打扰。",
                            )
                          }
                          type="button"
                        >
                          30 分钟
                        </button>
                        <button
                          className="text-button"
                          disabled={busy === "settings"}
                          onClick={() => {
                            const end = new Date();
                            end.setHours(23, 59, 59, 0);
                            void applySettings(
                              { muted_until: end.toISOString() },
                              "今天不再打扰。",
                            );
                          }}
                          type="button"
                        >
                          今天
                        </button>
                        {muted && (
                          <button
                            className="text-button"
                            disabled={busy === "settings"}
                            onClick={() => void applySettings({ clear_mute: true }, "已取消免打扰。")}
                            type="button"
                          >
                            取消
                          </button>
                        )}
                      </div>
                    </div>
                    <div className="lan-settings-row">
                      <span>
                        <strong>接收目录</strong>
                        <small>{settings.receive_dir || "默认：下载\\MKB 接收\\<发送方>\\<日期>"}</small>
                      </span>
                      {onPickFolder && (
                        <button
                          className="text-button"
                          disabled={busy === "settings"}
                          onClick={async () => {
                            const path = await onPickFolder();
                            if (path) void applySettings({ receive_dir: path }, "接收目录已更新。");
                          }}
                          type="button"
                        >
                          更改
                        </button>
                      )}
                    </div>
                    <div className="lan-settings-row">
                      <span>
                        <strong>关闭协作</strong>
                        <small>停止监听与发现，已收消息和记录保留。</small>
                      </span>
                      <button
                        className="text-button danger-text"
                        disabled={busy === "settings"}
                        onClick={() => void applySettings({ enabled: false }, "局域网协作已关闭。")}
                        type="button"
                      >
                        关闭
                      </button>
                    </div>
                  </div>
                )}
              </section>

              <section aria-label="在线设备" className="task-panel lan-peers">
                <div className="panel-heading">
                  <div>
                    <h2>设备</h2>
                    <p>在线设备会自动出现；屏蔽后不再接收它的消息与文件请求。</p>
                  </div>
                  <button
                    className="text-button lan-icon-button"
                    disabled={diagnosticsBusy}
                    onClick={() => void runDiagnostics()}
                    type="button"
                  >
                    {diagnosticsBusy ? (
                      <LoaderCircle aria-hidden="true" className="spin" size={15} />
                    ) : (
                      <Wifi aria-hidden="true" size={15} />
                    )}
                    还是看不到？
                  </button>
                </div>
                {peers.length === 0 ? (
                  <div className="detail-empty lan-peer-empty">
                    <Monitor aria-hidden="true" />
                    <h3>还没有发现同事的电脑</h3>
                    <p>
                      让同事也打开 MKB，连同一个 Wi-Fi 或网线，
                      <br />
                      几秒后就会自动出现在这里，不用加好友。
                    </p>
                    <div className="lan-empty-actions">
                      {status?.firewall !== "rule_present" && (
                        <button
                          className="primary-button"
                          disabled={repairing}
                          onClick={() => void repairFirewall()}
                          type="button"
                        >
                          {repairing ? (
                            <>
                              <LoaderCircle aria-hidden="true" className="spin" size={15} /> 正在请求…
                            </>
                          ) : (
                            <>
                              <ShieldCheck aria-hidden="true" size={15} /> 允许访问
                            </>
                          )}
                        </button>
                      )}
                      <button
                        className="text-button"
                        disabled={diagnosticsBusy}
                        onClick={() => void runDiagnostics()}
                        type="button"
                      >
                        {status?.firewall === "rule_present" ? "还是看不到？" : "帮我看看"}
                      </button>
                    </div>
                  </div>
                ) : (
                  <ul className="lan-peer-list">
                    {[...peers]
                      .sort((a, b) => Number(b.online) - Number(a.online))
                      .map((peer) => (
                        <li
                          className="lan-peer"
                          data-blocked={peer.blocked}
                          data-online={peer.online}
                          key={peer.device_id}
                        >
                          <span aria-hidden="true" className="lan-peer-dot" />
                          <div className="lan-peer-main">
                            <strong>{peer.display_name || peer.hostname}</strong>
                            <small>
                              {formatLastSeen(peer)}
                              {peer.blocked ? " · 已屏蔽" : ""}
                            </small>
                          </div>
                          <div className="lan-peer-actions">
                            <button
                              className="text-button"
                              disabled={!peer.online || peer.blocked || busy === `send:${peer.device_id}`}
                              onClick={() => void pickAndSend(peer.device_id)}
                              type="button"
                            >
                              发文件
                            </button>
                            <button
                              className="text-button"
                              disabled={busy === `block:${peer.device_id}`}
                              onClick={() => void toggleBlock(peer)}
                              type="button"
                            >
                              {peer.blocked ? "解除屏蔽" : "屏蔽"}
                            </button>
                          </div>
                        </li>
                      ))}
                  </ul>
                )}
                {diagnostics && (
                  <DiagnosticsPanel
                    data={diagnostics}
                    onClose={() => setDiagnostics(null)}
                    onRepair={repairFirewall}
                    repairing={repairing}
                  />
                )}
              </section>
            </div>
          )}

          {tab === "transfers" && (
            <section aria-label="文件传输" className="task-panel lan-transfers">
              <div className="panel-heading">
                <div>
                  <h2>文件传输</h2>
                  <p>
                    接收的文件保存在「下载\MKB 接收\发送方\日期」。默认自动接收，
                    高风险文件需要确认。
                  </p>
                </div>
                {onlinePeers.length > 0 && onPickFiles && (
                  <div className="lan-send-actions">
                    <select aria-label="选择接收设备" defaultValue="" id="lan-send-target">
                      <option disabled value="">
                        选择设备…
                      </option>
                      {onlinePeers.map((peer) => (
                        <option key={peer.device_id} value={peer.device_id}>
                          {peer.display_name}
                        </option>
                      ))}
                    </select>
                    <button
                      className="primary-button"
                      onClick={() => {
                        const select = document.getElementById("lan-send-target") as HTMLSelectElement | null;
                        const target = select?.value ?? "";
                        if (target) void pickAndSend(target);
                      }}
                      type="button"
                    >
                      <ArrowUpFromLine aria-hidden="true" size={15} /> 发送文件
                    </button>
                  </div>
                )}
              </div>
              {transfers.length === 0 ? (
                <div className="detail-empty">
                  <ArrowDownToLine aria-hidden="true" />
                  <h3>还没有传输记录</h3>
                  <p>收到或发出文件后，这里会显示进度、速率和保存位置。</p>
                </div>
              ) : (
                <ul className="lan-transfer-list">
                  {transfers.map((transfer) => {
                    const percent = progressOf(transfer);
                    const speed = speeds.get(transfer.id) ?? 0;
                    const waiting =
                      transfer.direction === "in" && transfer.status === "waiting_confirm";
                    return (
                      <li className="lan-transfer" data-status={transfer.status} key={transfer.id}>
                        <div className="lan-transfer-icon" data-direction={transfer.direction}>
                          {transfer.direction === "in" ? (
                            <ArrowDownToLine aria-hidden="true" size={16} />
                          ) : (
                            <ArrowUpFromLine aria-hidden="true" size={16} />
                          )}
                        </div>
                        <div className="lan-transfer-main">
                          <div className="lan-transfer-title">
                            <strong>{itemsSummary(transfer)}</strong>
                            <span>
                              {transfer.direction === "in" ? "来自" : "发往"} {transfer.peer_name}
                            </span>
                          </div>
                          {waiting ? (
                            <div className="lan-confirm-row">
                              <span className="lan-risk">
                                <ShieldAlert aria-hidden="true" size={14} />
                                可执行文件或超大文件，确认后才开始接收
                              </span>
                              <button
                                className="primary-button"
                                disabled={busy === `confirm:${transfer.id}`}
                                onClick={() => void confirmTransfer(transfer, true)}
                                type="button"
                              >
                                接收
                              </button>
                              <button
                                className="text-button"
                                disabled={busy === `confirm:${transfer.id}`}
                                onClick={() => void confirmTransfer(transfer, false)}
                                type="button"
                              >
                                拒绝
                              </button>
                            </div>
                          ) : (
                            <>
                              <div
                                aria-label={`进度 ${percent}%`}
                                aria-valuemax={100}
                                aria-valuemin={0}
                                aria-valuenow={percent}
                                className="progress-track lan-progress"
                                role="progressbar"
                              >
                                <span style={{ width: `${percent}%` }} />
                              </div>
                              <div className="lan-transfer-meta">
                                <span>{transferStatusText[transfer.status]}</span>
                                <span>
                                  {formatBytes(transfer.done_bytes)} / {formatBytes(transfer.total_bytes)}
                                </span>
                                {speed > 0 && <span>{formatSpeed(speed)}</span>}
                                {speed > 0 && <span>{etaText(transfer, speed)}</span>}
                                {transfer.error_code && (
                                  <span>错误：{transferErrorText(transfer.error_code)}</span>
                                )}
                              </div>
                            </>
                          )}
                        </div>
                        <div className="lan-transfer-actions">
                          {(transfer.status === "transferring" || transfer.status === "accepted") && (
                            <button
                              className="text-button"
                              disabled={busy === `cancel:${transfer.id}`}
                              onClick={() => void cancelTransfer(transfer)}
                              type="button"
                            >
                              取消
                            </button>
                          )}
                          {transfer.status === "done" && transfer.save_dir && (
                            <button
                              className="text-button lan-icon-button"
                              onClick={() => onReveal?.(transfer.save_dir!)}
                              type="button"
                            >
                              <FolderOpen aria-hidden="true" size={15} /> 打开
                            </button>
                          )}
                          {transfer.status === "done" && (
                            <CheckCircle2 aria-hidden="true" className="lan-done" size={18} />
                          )}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          )}
        </>
      )}
    </div>
  );
}


const FIREWALL_FALLBACK_COMMANDS = [
  'netsh advfirewall firewall add rule name="MKB LAN" dir=in action=allow protocol=TCP localport=7491-7500 profile=any',
  'netsh advfirewall firewall add rule name="MKB LAN" dir=in action=allow protocol=UDP localport=47821 profile=any',
];

function DiagnosticsPanel({
  data,
  onClose,
  onRepair,
  repairing,
}: {
  data: LanDiagnostics;
  onClose: () => void;
  onRepair: () => Promise<void>;
  repairing: boolean;
}) {
  const [copied, setCopied] = useState("");
  const commands = data.firewall_commands?.length ? data.firewall_commands : FIREWALL_FALLBACK_COMMANDS;
  const allowed = data.firewall === "rule_present";
  const peersSeen = data.discovery?.peers_seen ?? 0;

  async function copy(text: string, label: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(label);
      window.setTimeout(() => setCopied(""), 2500);
    } catch {
      setCopied("复制失败");
    }
  }

  return (
    <div aria-label="网络排查结果" className="lan-diagnostics" role="region">
      <div className="lan-diagnostics-head">
        <strong>网络排查</strong>
        <button
          aria-label="关闭排查"
          className="lan-notice-close"
          onClick={onClose}
          type="button"
        >
          <X aria-hidden="true" size={14} />
        </button>
      </div>

      <ul className="lan-checks">
        <li data-state="ok">
          <CheckCircle2 aria-hidden="true" size={18} />
          <div>
            <strong>本机已经连上网络</strong>
            <small>
              地址 {data.local_ip}，和同事在同一个网络（{data.group_label}）。
            </small>
          </div>
        </li>
        <li data-state={peersSeen > 0 ? "ok" : "warn"}>
          {peersSeen > 0 ? (
            <CheckCircle2 aria-hidden="true" size={18} />
          ) : (
            <WifiOff aria-hidden="true" size={18} />
          )}
          <div>
            <strong>
              {peersSeen > 0
                ? `已经收到 ${peersSeen} 台同事的回应`
                : "还没有收到同事的回应"}
            </strong>
            <small>
              {peersSeen > 0
                ? "网络是通的，稍等几秒对方就会出现在设备列表里。"
                : "先确认同事也打开了 MKB，并且连的是同一个 Wi-Fi 或同一根网线。"}
            </small>
          </div>
        </li>
        <li data-state={allowed ? "ok" : "warn"}>
          {allowed ? (
            <ShieldCheck aria-hidden="true" size={18} />
          ) : (
            <ShieldAlert aria-hidden="true" size={18} />
          )}
          <div>
            <strong>
              {allowed
                ? "Windows 已经允许 MKB 使用网络"
                : data.firewall === "unknown"
                  ? "无法确认 Windows 的网络设置"
                  : "Windows 还没有允许 MKB 使用网络"}
            </strong>
            <small>
              {allowed
                ? "同事可以发现你，也能给你发消息和文件。"
                : data.firewall === "unknown"
                  ? "如果同事能看到你，这项可以忽略；看不到就点下面的「允许访问」。"
                  : "点下面的「允许访问」，在系统弹窗里点「是」就好，只需要一次。"}
            </small>
          </div>
        </li>
      </ul>

      {!allowed && (
        <div className="lan-allow">
          <button
            className="primary-button"
            disabled={repairing}
            onClick={() => void onRepair()}
            type="button"
          >
            {repairing ? (
              <>
                <LoaderCircle aria-hidden="true" className="spin" size={15} /> 正在请求…
              </>
            ) : (
              <>
                <ShieldCheck aria-hidden="true" size={15} /> 允许访问
              </>
            )}
          </button>
          <p>系统会弹出一个窗口，点「是」就行，只需要一次。</p>
        </div>
      )}

      <details className="lan-advanced">
        <summary>高级信息（IT 管理员）</summary>
        <dl className="lan-diagnostics-grid">
          <div>
            <dt>本机地址</dt>
            <dd>
              {data.local_ip}:{data.port}
            </dd>
          </div>
          <div>
            <dt>群组</dt>
            <dd>{data.group_label}</dd>
          </div>
          <div>
            <dt>设备标识</dt>
            <dd className="lan-mono">{data.device_id.slice(0, 16)}…</dd>
          </div>
          <div>
            <dt>证书指纹</dt>
            <dd className="lan-mono">{data.fingerprint.slice(0, 16)}…</dd>
          </div>
        </dl>
        <table className="lan-interface-table">
          <thead>
            <tr>
              <th scope="col">网卡</th>
              <th scope="col">地址</th>
              <th scope="col">状态</th>
            </tr>
          </thead>
          <tbody>
            {data.interfaces.map((item) => (
              <tr data-participates={item.participates} key={`${item.name}-${item.address}`}>
                <td>{item.name}</td>
                <td className="lan-mono">{item.address}</td>
                <td>
                  {item.participates ? "参与发现" : item.is_virtual ? "虚拟网卡，已忽略" : "未启用"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="lan-diagnostics-note">
          发现包：发送 {data.discovery?.sent ?? 0} / 收到 {data.discovery?.received ?? 0}，已见设备{" "}
          {data.discovery?.peers_seen ?? 0} 台
          {data.discovery?.last_error ? `；最近错误：${data.discovery.last_error}` : ""}
          {data.server_error ? `；监听错误：${data.server_error}` : ""}
        </p>
        <div className="lan-firewall" data-state={data.firewall}>
          <div className="lan-firewall-head">
            <strong>Windows 网络放行状态</strong>
            <span>{allowed ? "已放行" : data.firewall === "missing" ? "未放行" : "状态未知"}</span>
          </div>
          <p className="lan-diagnostics-note">
            {allowed
              ? "入站规则 MKB LAN 已存在（TCP 7491-7500、UDP 47821）。"
              : `尚未添加 MKB LAN 入站规则，其他设备可能看不到本机。${
                  data.firewall_error ? `（${data.firewall_error}）` : ""
                }`}
          </p>
          {!allowed && (
            <>
              <div className="lan-firewall-actions">
                <button
                  className="text-button"
                  onClick={() => void copy(commands.join("\n"), "已复制命令")}
                  type="button"
                >
                  <Copy aria-hidden="true" size={14} />
                  {copied === "已复制命令" ? "已复制" : "复制命令"}
                </button>
              </div>
              <pre className="lan-command-block">{commands.join("\n")}</pre>
              <p className="lan-diagnostics-note">
                把上面的命令交给 IT 管理员，在「管理员命令提示符」里执行即可。
              </p>
            </>
          )}
        </div>
        <div className="lan-diagnostics-foot">
          <button
            className="text-button"
            onClick={() => void copy(JSON.stringify(data, null, 2), "已复制诊断")}
            type="button"
          >
            <Copy aria-hidden="true" size={14} />
            {copied === "已复制诊断" ? "已复制" : "复制诊断信息"}
          </button>
        </div>
      </details>
    </div>
  );
}
