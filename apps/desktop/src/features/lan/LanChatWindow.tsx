import {
  ArrowDown,
  Ban,
  Check,
  ExternalLink,
  FileArchive,
  FolderOpen,
  KeyRound,
  LoaderCircle,
  MessagesSquare,
  Paperclip,
  RefreshCw,
  Search,
  Send,
  Settings2,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Users,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";

import type {
  LanConversation,
  LanMessage,
  LanPeer,
  LanStatus,
  LanTransfer,
} from "../../api/types";
import type { LanApi } from "./LanPage";
import { transferErrorText } from "./transfer-errors";
import { isTauriEnvironment } from "../../api/env";
const MESSAGE_LIMIT = 50;
const DANMAKU_SCALE_MIN = 0.7;
const DANMAKU_SCALE_MAX = 2.0;

// 弹幕配色色板（与后端 pet_quote_card.DANMAKU_THEMES 同名成套；swatch 仅展示用）。
// danmaku_theme 也接受 #RRGGBB(AA) 自定义色，由末尾取色器写入。
const DANMAKU_THEME_SWATCHES: Array<{
  key: string;
  label: string;
  swatch: string;
}> = [
  { key: "dark", label: "深色", swatch: "#12161F" },
  { key: "ocean", label: "海洋蓝", swatch: "#0C4A6E" },
  { key: "light", label: "浪花白", swatch: "#FCFDFF" },
  { key: "pink", label: "樱花粉", swatch: "#F472B6" },
];

type PickerMode = "attach" | "dm";

const transferStatusText: Record<LanTransfer["status"], string> = {
  accepted: "等待传输",
  transferring: "传输中",
  done: "已完成",
  failed: "传输失败",
  rejected: "已拒绝",
  waiting_confirm: "等待接收",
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

function formatClock(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
}

function formatDay(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const today = new Date();
  if (
    date.getFullYear() === today.getFullYear() &&
    date.getMonth() === today.getMonth() &&
    date.getDate() === today.getDate()
  ) {
    return "今天";
  }
  return date.toLocaleDateString("zh-CN", { month: "numeric", day: "numeric" });
}

function formatListTime(iso: string | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  if (date.toDateString() === now.toDateString()) return formatClock(iso);
  const diff = now.getTime() - date.getTime();
  if (diff < 7 * 24 * 3600 * 1000) {
    return date.toLocaleDateString("zh-CN", { weekday: "short" });
  }
  return date.toLocaleDateString("zh-CN", { month: "numeric", day: "numeric" });
}

function itemsSummary(transfer: LanTransfer): string {
  const count = transfer.items.length;
  const first = transfer.items[0]?.name ?? "文件";
  return count > 1 ? `${first} 等 ${count} 个文件` : first;
}

function progressOf(transfer: LanTransfer): number {
  if (transfer.status === "done") return 100;
  if (transfer.total_bytes <= 0) return 0;
  return Math.max(
    0,
    Math.min(100, Math.round((transfer.done_bytes / transfer.total_bytes) * 100)),
  );
}

function initialOf(value: string): string {
  const text = value.trim();
  return text ? text.slice(0, 1).toUpperCase() : "?";
}

function mergeMessages(
  current: LanMessage[],
  incoming: LanMessage[],
  conversationId: string,
): LanMessage[] {
  const byId = new Map<string, LanMessage>();
  for (const item of current) {
    if (item.conversation_id === conversationId || item.id.startsWith("local-")) {
      byId.set(item.id, item);
    }
  }
  for (const item of incoming) {
    const existing = byId.get(item.id);
    if (existing && existing.id.startsWith("local-")) {
      byId.delete(existing.id);
    }
    byId.set(item.id, item);
  }
  return [...byId.values()].sort((left, right) => {
    const delta =
      new Date(left.created_at).getTime() - new Date(right.created_at).getTime();
    if (delta !== 0) return delta;
    return left.id.localeCompare(right.id);
  });
}

export function LanChatWindow({
  api,
  onPickFiles,
  onReveal,
  onOpenWindow,
}: {
  api: LanApi;
  onPickFiles?: () => Promise<string[]>;
  onReveal?: (path: string) => void;
  onOpenWindow?: (view: string) => void;
}) {
  const [status, setStatus] = useState<LanStatus | null>(null);
  const [conversations, setConversations] = useState<LanConversation[]>([]);
  const [peers, setPeers] = useState<LanPeer[]>([]);
  const [transfers, setTransfers] = useState<LanTransfer[]>([]);
  const [activeId, setActiveId] = useState("");
  const [messages, setMessages] = useState<LanMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState("");
  // 拖文件进窗口直接发送：dragover 时高亮提示，drop 拿到本地路径后走发送
  const [dragOver, setDragOver] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [hasMore, setHasMore] = useState(false);
  const [search, setSearch] = useState("");
  const [pickerFor, setPickerFor] = useState<PickerMode | null>(null);
  // 桌面全屏弹幕：开关与字号都是服务端设置，聊天窗口只负责展示控制入口。
  const [danmakuEnabled, setDanmakuEnabled] = useState(true);
  const [danmakuScale, setDanmakuScale] = useState(1.0);
  const [danmakuTheme, setDanmakuTheme] = useState<string>("dark");
  // 自定义取色器的本地值（input type=color 只吃 #RRGGBB）
  const [danmakuCustomColor, setDanmakuCustomColor] = useState("#38BDF8");
  const danmakuCommitTimer = useRef<number | null>(null);
  const [danmakuPanelOpen, setDanmakuPanelOpen] = useState(false);
  // 本机身份：头像（blob URL 展示）与昵称（行内编辑）；IP 只读。
  const [myAvatarUrl, setMyAvatarUrl] = useState<string | null>(null);
  const [editingName, setEditingName] = useState(false);
  const [nameDraft, setNameDraft] = useState("");
  // 对端头像：device_id -> blob URL（版本变化时刷新）
  const [avatarUrls, setAvatarUrls] = useState<Record<string, string>>({});
  // LAN 迟迟未就绪：30s 后亮出诊断卡（防火墙放行/错误信息），不再无限转圈
  const [startupTimedOut, setStartupTimedOut] = useState(false);
  const [repairing, setRepairing] = useState(false);
  const [restarting, setRestarting] = useState(false);

  const listRef = useRef<HTMLDivElement | null>(null);
  const stickRef = useRef(true);
  const seenRef = useRef<Set<string>>(new Set());
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  // 首屏历史尚未到达前不做贴底判定：切会话/首载时列表被清空，DOM 高度
  // 突变会触发一次 scroll 事件，把 stickRef 误写成 false，等历史到达就
  // 不再自动滚到底（用户实测「打开聊天页，历史等一会儿才出来且停在上面」）。
  const bootstrapRef = useRef(true);
  // 是否显示「回到底部」按钮：不在贴底状态且有消息时展示。
  const [jumpVisible, setJumpVisible] = useState(false);

  // 挂载时读一次设置，同步开关与字号初始值，并加载本机头像。
  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const result = await api.getLanSettings();
        if (active) {
          setDanmakuEnabled(result.settings.danmaku_enabled);
          setDanmakuScale(result.settings.danmaku_font_scale);
          const theme = result.settings.danmaku_theme ?? "dark";
          setDanmakuTheme(theme);
          if (/^#[0-9a-f]{6}([0-9a-f]{2})?$/i.test(theme)) {
            setDanmakuCustomColor(theme.slice(0, 7).toLowerCase());
          }
        }
      } catch {
        // 读取失败保持默认值。
      }
      if (api.lanAvatarUrl && status?.device_id) {
        const url = await api.lanAvatarUrl(status.device_id);
        if (active && url) setMyAvatarUrl(url);
      }
    })();
    return () => {
      active = false;
      if (danmakuCommitTimer.current !== null) {
        window.clearTimeout(danmakuCommitTimer.current);
      }
    };
  }, [api, status?.device_id]);

  // 独立窗口靠标题去重（mkb-open-window.ps1 按 MainWindowTitle 查找）。
  useEffect(() => {
    const previous = document.title;
    document.title = "MKB 聊天";
    return () => {
      document.title = previous;
    };
  }, []);

  const refreshStatus = useCallback(async () => {
    try {
      const next = await api.getLanStatus();
      setStatus(next);
    } catch {
      setError("局域网状态暂时无法读取，本机服务可能还在启动。");
    }
  }, [api]);

  const refreshConversations = useCallback(async () => {
    try {
      const items = await api.listLanConversations();
      setConversations(items);
    } catch {
      // 会话列表失败不打断聊天，下一轮再试。
    }
  }, [api]);

  const refreshPeers = useCallback(async () => {
    try {
      const items = await api.listLanPeers();
      setPeers(items);
      if (!api.lanAvatarUrl) return;
      for (const peer of items) {
        const broadcast = peer.avatar_version ?? 0;
        const cached = peer.avatar_cached_version ?? 0;
        const key = peer.device_id;
        if (broadcast <= 0 || cached < broadcast) continue;
        void api.lanAvatarUrl(key).then((url) => {
          if (url) {
            setAvatarUrls((current) =>
              current[key] ? current : { ...current, [key]: url },
            );
          }
        });
      }
    } catch {
      // 设备列表失败时沿用上一次结果。
    }
  }, [api]);

  useEffect(() => {
    void refreshStatus();
    void refreshConversations();
    void refreshPeers();
    const statusTimer = window.setInterval(() => void refreshStatus(), 5000);
    const conversationTimer = window.setInterval(
      () => void refreshConversations(),
      2000,
    );
    const peerTimer = window.setInterval(() => void refreshPeers(), 5000);
    return () => {
      window.clearInterval(statusTimer);
      window.clearInterval(conversationTimer);
      window.clearInterval(peerTimer);
    };
  }, [refreshStatus, refreshConversations, refreshPeers]);

  const groupId = status?.group_id ?? "";

  // 首次拿到状态后默认进群聊。
  useEffect(() => {
    if (!activeId && groupId) setActiveId(groupId);
  }, [activeId, groupId]);

  // LAN 30 秒还没就绪：不再无限转圈，亮出诊断卡（防火墙一键放行 + 错误详情）。
  useEffect(() => {
    if (status?.running) {
      setStartupTimedOut(false);
      return;
    }
    const timer = window.setTimeout(() => setStartupTimedOut(true), 30_000);
    return () => window.clearTimeout(timer);
  }, [status?.running, status?.enabled]);

  // 状态接口本身连不上（token 丢失/服务未起）时，10 秒内给出可见错误，
  // 不能只留一个空壳窗口让用户以为「点了没反应」。
  useEffect(() => {
    if (status) return;
    const timer = window.setTimeout(() => {
      setError((current) => current || "10 秒内没有连上本机服务。");
    }, 10_000);
    return () => window.clearTimeout(timer);
  }, [status]);

  async function repairLan() {
    setRepairing(true);
    setError("");
    try {
      await api.repairLanFirewall();
      setNotice("已提交防火墙放行请求。如果 Windows 弹出确认框，请点「是」。");
    } catch {
      setError("自动放行没有成功，可以在主窗口的局域网页手动处理。");
    } finally {
      setRepairing(false);
    }
  }

  // LAN 30s 仍未监听：不再无限转圈，亮出自助诊断卡（WiFi 常见坑是
  // 网络被归为「公用网络」拦了广播，或装机时防火墙 UAC 没点允许）。
  useEffect(() => {
    if (!status || status.running) return;
    const timer = window.setTimeout(() => setStartupTimedOut(true), 30_000);
    return () => window.clearTimeout(timer);
  }, [status?.running]);


  /** 重新启动 LAN 服务；身份密钥权限异常时后端会自动重建身份。 */
  async function restartService() {
    setRestarting(true);
    setError("");
    try {
      const next = await api.restartLan();
      setStatus(next);
      if (next.running) {
        setStartupTimedOut(false);
        setNotice("局域网服务已重新启动，正在等同事上线。");
        void refreshPeers();
      } else if (next.last_error) {
        setError(`重新启动仍未成功：${next.last_error}`);
      } else {
        setNotice("已重新启动，正在等待网络就绪…");
      }
    } catch {
      setError("重新启动失败，请稍后再试。");
    } finally {
      setRestarting(false);
    }
  }

  /** 标记消息为已看（弹幕由桌面横幅负责，聊天窗口内不再飘屏）。 */
  const markSeen = useCallback((items: LanMessage[]) => {
    for (const item of items) {
      seenRef.current.add(item.id);
    }
  }, []);

  // 当前会话：2s 轮询；只在窗口可见时标记已读。首屏历史直接标记为已看，不刷弹幕。
  useEffect(() => {
    if (!activeId) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let firstLoad = true;
    // 请求代际号：慢响应回来时可能已经切了会话/发了新消息，
    // 直接 set 会把别会话的数据覆盖进来或顶掉乐观消息（加载慢的放大器）。
    let requestId = 0;
    setMessages([]);
    setHasMore(false);
    stickRef.current = true;
    bootstrapRef.current = true;
    const load = async () => {
      const currentRequest = ++requestId;
      try {
        const page = await api.listLanMessages(undefined, MESSAGE_LIMIT, activeId);
        if (!active || currentRequest !== requestId) return;
        setHasMore(page.total >= MESSAGE_LIMIT);
        setMessages((current) => mergeMessages(current, page.items, activeId));
        if (firstLoad) {
          for (const item of page.items) seenRef.current.add(item.id);
          firstLoad = false;
        } else {
          markSeen(page.items);
        }
        setError("");
        if (page.unread > 0 && document.visibilityState === "visible") {
          try {
            await api.markLanRead(activeId);
            if (!active || currentRequest !== requestId) return;
            setConversations((current) =>
              current.map((item) =>
                item.conversation_id === activeId ? { ...item, unread: 0 } : item,
              ),
            );
          } catch {
            // 标记已读失败不影响消息展示。
          }
        }
      } catch {
        if (active && currentRequest === requestId) {
          setError("消息暂时无法读取，正在重试。");
        }
      }
      if (active) timer = setTimeout(() => void load(), 2000);
    };
    void load();
    return () => {
      active = false;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [api, activeId, markSeen]);

  // 贴底判定：只信「真的读到底了」。
  // - 引导期（切会话/首载，列表刚清空再填充）忽略 scroll 事件：DOM 高度
  //   突变会先触发一次程序化 scroll，把 stickRef 误写成 false，历史到达
  //   后就不再自动滚到底；
  // - 程序化滚动（scrollTop=scrollHeight）会在几帧内连续触发 scroll，
  //   最后一帧已稳定在底部，120px 阈值吸收惯性/平滑滚动的中间态。
  useEffect(() => {
    const list = listRef.current;
    if (!list) return;
    const onScroll = () => {
      if (bootstrapRef.current) return;
      const distance =
        list.scrollHeight - list.scrollTop - list.clientHeight;
      if (distance < 120) {
        stickRef.current = true;
        setJumpVisible(false);
      } else {
        stickRef.current = false;
        setJumpVisible(true);
      }
    };
    list.addEventListener("scroll", onScroll, { passive: true });
    return () => list.removeEventListener("scroll", onScroll);
  }, []);

  // 自动滚动：贴底（或引导期）时新消息到达后跟随到底部。
  // 双 rAF：等浏览器完成布局/图片占位后再量高度，否则量到的高度偏小，
  // 「滚到底」停在差一点的位置，下一轮判成「用户离开了底部」。
  useEffect(() => {
    const list = listRef.current;
    if (!list || messages.length === 0) return;
    if (!bootstrapRef.current && !stickRef.current) return;
    const frame = requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        list.scrollTop = list.scrollHeight;
        if (bootstrapRef.current) {
          // 首屏历史已渲染并滚到位：引导结束，之后才允许用户意图改写贴底。
          bootstrapRef.current = false;
          stickRef.current = true;
          setJumpVisible(false);
        }
      });
    });
    return () => cancelAnimationFrame(frame);
  }, [messages, transfers]);

  function scrollToBottom() {
    const list = listRef.current;
    if (!list) return;
    stickRef.current = true;
    setJumpVisible(false);
    list.scrollTop = list.scrollHeight;
  }

  // 文件传输没有消息落库：按 peer_id 合进私聊时间线。
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      let running = false;
      try {
        const items = await api.listLanTransfers(50);
        if (!active) return;
        setTransfers(items);
        running = items.some(
          (item) => item.status === "transferring" || item.status === "accepted",
        );
      } catch {
        // 忽略：下一轮再试。
      }
      if (active) timer = setTimeout(() => void load(), running ? 1200 : 4000);
    };
    void load();
    return () => {
      active = false;
      if (timer !== undefined) clearTimeout(timer);
    };
  }, [api]);

  const onlinePeers = useMemo(
    () => peers.filter((peer) => peer.online && !peer.blocked && peer.visible),
    [peers],
  );

  const peerById = useMemo(() => {
    const map = new Map<string, LanPeer>();
    for (const peer of peers) map.set(peer.device_id, peer);
    return map;
  }, [peers]);

  // 服务端会话列表只包含「有消息落库」的会话；刚点开同事准备聊第一句时，
  // dm 会话不在列表里，必须用在线设备表就地合成，否则 activeConversation
  // 为 null：标题错乱、发送时丢失 to_device_id，私聊消息全落进群聊（实测踩坑）。
  const activeConversation = useMemo(() => {
    const found = conversations.find((item) => item.conversation_id === activeId);
    if (found) return found;
    if (!activeId.startsWith("dm:")) return null;
    const peerId = activeId.slice(3);
    const peer = peerById.get(peerId);
    if (!peer) return null;
    return {
      conversation_id: activeId,
      kind: "dm" as const,
      peer_id: peerId,
      title: peer.display_name || peer.hostname || "同事",
      preview: "",
      last_at: null,
      unread: 0,
    };
  }, [conversations, activeId, peerById]);

  const activePeer = useMemo(() => {
    if (activeConversation?.kind === "dm" && activeConversation.peer_id) {
      return peerById.get(activeConversation.peer_id) ?? null;
    }
    return null;
  }, [activeConversation, peerById]);

  const activeTitle = useMemo(() => {
    if (activeConversation?.kind === "dm") {
      const peer = activeConversation.peer_id
        ? peerById.get(activeConversation.peer_id)
        : null;
      return (
        peer?.display_name ||
        activeConversation.title ||
        (activeConversation.peer_id ? `同事 ${activeConversation.peer_id.slice(0, 6)}` : "私聊")
      );
    }
    return "局域网群聊";
  }, [activeConversation, peerById]);

  // 群聊置顶；私聊按最近消息倒序；没有历史但已在线的同事也列出来，方便直接开聊。
  const listItems = useMemo(() => {
    const items = [...conversations];
    const known = new Set(items.map((item) => item.conversation_id));
    for (const peer of onlinePeers) {
      const id = `dm:${peer.device_id}`;
      if (known.has(id)) continue;
      items.push({
        conversation_id: id,
        kind: "dm",
        peer_id: peer.device_id,
        title: peer.display_name || peer.hostname || "同事",
        preview: "",
        last_at: null,
        unread: 0,
      });
    }
    const keyword = search.trim().toLowerCase();
    return items
      .filter((item) => {
        if (!keyword) return true;
        const peer = item.peer_id ? peerById.get(item.peer_id) : null;
        return `${item.title} ${peer?.display_name ?? ""} ${peer?.hostname ?? ""}`
          .toLowerCase()
          .includes(keyword);
      })
      .sort((left, right) => {
        if (left.kind === "group") return -1;
        if (right.kind === "group") return 1;
        const leftAt = left.last_at ? new Date(left.last_at).getTime() : 0;
        const rightAt = right.last_at ? new Date(right.last_at).getTime() : 0;
        if (leftAt !== rightAt) return rightAt - leftAt;
        return left.title.localeCompare(right.title);
      });
  }, [conversations, onlinePeers, peerById, search]);

  const activeTransfers = useMemo(() => {
    // 群聊时间线显示所有入站传输（群发的文件大家都能看到卡片：
    // 发送方名字 + 进度/完成 + 打开文件夹）；私聊只看与该同事的传输。
    if (activeId && groupId && activeId === groupId) {
      return transfers.filter((item) => item.direction === "in");
    }
    if (!activePeer) return [];
    return transfers.filter((item) => item.peer_id === activePeer.device_id);
  }, [transfers, activePeer, activeId, groupId]);

  const timeline = useMemo(() => {
    type Entry =
      | { key: string; at: string; message: LanMessage }
      | { key: string; at: string; transfer: LanTransfer };
    const entries: Entry[] = messages.map((message) => ({
      key: `m-${message.id}`,
      at: message.created_at,
      message,
    }));
    for (const transfer of activeTransfers) {
      entries.push({
        key: `t-${transfer.id}`,
        at: transfer.created_at,
        transfer,
      });
    }
    return entries.sort((left, right) => {
      const delta = new Date(left.at).getTime() - new Date(right.at).getTime();
      if (delta !== 0) return delta;
      return left.key.localeCompare(right.key);
    });
  }, [messages, activeTransfers]);

  const totalUnread = useMemo(
    () => conversations.reduce((sum, item) => sum + item.unread, 0),
    [conversations],
  );

  function selectConversation(id: string) {
    if (id === activeId) return;
    setActiveId(id);
    setNotice("");
    setError("");
  }

  /** 会话级发文件：私聊发给对方，群聊群发全部在线设备。 */
  async function sendFilesInConversation(
    conversationId: string,
    peerName: string,
    droppedPaths?: string[],
  ) {
    if (!onPickFiles && !droppedPaths) {
      setError("当前环境不能选择文件。");
      return;
    }
    setBusy("attach");
    setError("");
    try {
      const paths = droppedPaths ?? (await onPickFiles?.()) ?? [];
      if (paths.length === 0) return;
      setNotice(`正在把 ${paths.length} 个文件发给 ${peerName || "同事"}…`);
      // 会话级发送：后端逐台传输，无论成败都会落一条 kind=file 消息进会话。
      const result = await (api.sendLanPathsToConversation
        ? api.sendLanPathsToConversation(conversationId, paths)
        : null);
      if (result === null) {
        // 兼容路径：老的 API 桥（测试 stub / 旧窗口）没有该方法。
        setNotice(`已发送 ${paths.length} 个文件。`);
        void refreshConversations();
        return;
      }
      const saved = result.record;
      if (activeId === conversationId) {
        setMessages((current) =>
          current.some((item) => item.id === saved.id) ? current : [...current, saved],
        );
      }
      seenRef.current.add(saved.id);
      setError("");
      if (result.mode === "conversation") {
        const failed = Object.entries(result.results).filter(([, code]) => code !== "done");
        if (failed.length === Object.keys(result.results).length) {
          setNotice("");
          setError(`文件没有发送成功（对方可能不在线或拒绝了接收）：${saved.body}`);
        } else {
          setNotice(
            failed.length > 0
              ? `文件已发送给部分同事（${failed.length} 台失败）。`
              : `已发送 ${paths.length} 个文件给 ${peerName || "同事"}。`,
          );
        }
      }
      void refreshConversations();
    } catch {
      setError("文件没有发送出去，请确认对方在线后重试。");
    } finally {
      setBusy("");
    }
  }

  // 拖文件进聊天窗口直接发送。两条路径：
  // - Tauri 环境：onDragDropEvent 给本地绝对路径，直接走发送；
  // - 浏览器环境（聊天窗口是 Edge --app 开的网页）：dataTransfer 只能给
  //   File 对象，先上传到本机服务落盘拿路径，再走同一条发送链路。
  const sendDroppedRef = useRef<(conversationId: string, peerName: string, paths: string[]) => void>(
    () => {},
  );
  sendDroppedRef.current = (conversationId, peerName, paths) => {
    if (paths.length === 0) return;
    void sendFilesInConversation(conversationId, peerName, paths);
  };

  const handleDroppedFilesRef = useRef<(files: File[]) => void>(() => {});
  handleDroppedFilesRef.current = (files: File[]) => {
    if (files.length === 0) {
      setError("拖拽诊断：drop 已收到，但文件列表为空。");
      return;
    }
    if (!activeId) {
      setError(`拖拽诊断：drop 已收到 ${files.length} 个文件，但当前没有选中的会话。`);
      return;
    }
    const name =
      activeConversation?.kind === "dm"
        ? activeConversation.title
        : "全部在线同事";
    if (!api.uploadLanDroppedFiles) {
      setError("当前窗口不支持拖拽发送，请用附件按钮选择文件。");
      return;
    }
    setBusy("attach");
    setError("");
    setNotice(`[1/3] 已收到拖入的 ${files.length} 个文件，上传中…`);
    api
      .uploadLanDroppedFiles(files)
      .then((paths) => {
        setNotice(`[2/3] 上传完成 ${paths.length} 个，发送给 ${name}…`);
        sendDroppedRef.current(activeId, name, paths);
      })
      .catch((uploadError: unknown) => {
        setBusy("");
        setNotice("");
        const detail =
          uploadError instanceof Error && uploadError.message
            ? uploadError.message
            : "未知错误";
        setError(`拖拽诊断：上传失败 —— ${detail}`);
      });
  };

  useEffect(() => {
    // Tauri 环境：webview 级拖拽事件带本地绝对路径
    if (!isTauriEnvironment() || !activeId) return;
    let unlisten: (() => void) | null = null;
    let cancelled = false;
    void import("@tauri-apps/api/webviewWindow")
      .then(({ getCurrentWebviewWindow }) => {
        if (cancelled) return null;
        return getCurrentWebviewWindow().onDragDropEvent((event) => {
          if (event.payload.type === "over") {
            setDragOver(true);
            return;
          }
          if (event.payload.type === "leave") {
            setDragOver(false);
            return;
          }
          setDragOver(false);
          const paths = [...event.payload.paths];
          if (paths.length === 0) return;
          const name =
            activeConversation?.kind === "dm"
              ? activeConversation.title
              : "全部在线同事";
          sendDroppedRef.current(activeId, name, paths);
        });
      })
      .then((fn) => {
        if (typeof fn === "function") unlisten = fn;
      })
      .catch(() => {});
    return () => {
      cancelled = true;
      if (unlisten) unlisten();
    };
  }, [activeId, activeConversation]);

  // 浏览器环境：HTML drop 事件拿 File 对象上传
  useEffect(() => {
    if (isTauriEnvironment()) return;
    const onDrop = (event: DragEvent) => {
      if (!Array.from(event.dataTransfer?.types ?? []).includes("Files")) return;
      event.preventDefault();
      setDragOver(false);
      const files = Array.from(event.dataTransfer?.files ?? []);
      handleDroppedFilesRef.current(files);
    };
    const onDragOver = (event: DragEvent) => {
      if (!Array.from(event.dataTransfer?.types ?? []).includes("Files")) return;
      event.preventDefault();
      setDragOver(true);
    };
    const onDragLeave = (event: DragEvent) => {
      // relatedTarget 为空 = 光标已离开本窗口：计数里的历史 +1 再也不会被
      // 对应的 dragenter 抵消，必须整笔清零收遮罩，否则拖出去后高亮常驻，
      // 下次再拖时遮罩忽闪忽灭（视觉上就是「窗口一直在闪烁」）。
      if (!event.relatedTarget) setDragOver(false);
    };
    document.addEventListener("drop", onDrop);
    document.addEventListener("dragover", onDragOver);
    document.addEventListener("dragleave", onDragLeave);
    return () => {
      document.removeEventListener("drop", onDrop);
      document.removeEventListener("dragover", onDragOver);
      document.removeEventListener("dragleave", onDragLeave);
    };
  }, []);

  function attach() {
    if (activeId) {
      // 群聊/私聊都直接发：群聊 = 群发给全部在线设备。
      // dm 的目标由 conversationId 直接携带，不依赖 activeConversation
      //（它可能因会话列表暂缺而为 null），私聊文件不会误发进群聊。
      const name =
        activeConversation?.kind === "dm"
          ? activeConversation.title
          : "全部在线同事";
      void sendFilesInConversation(activeId, name);
      return;
    }
    setPickerFor("attach");
  }

  // 自定义色：拖动取色器时 onChange 连发，防抖后再写服务端
  function commitDanmakuTheme(next: string) {
    const previous = danmakuTheme;
    setDanmakuTheme(next);
    if (danmakuCommitTimer.current !== null) {
      window.clearTimeout(danmakuCommitTimer.current);
    }
    danmakuCommitTimer.current = window.setTimeout(() => {
      void api
        .updateLanSettings({ danmaku_theme: next })
        .catch(() => setDanmakuTheme(previous));
    }, 400);
  }

  async function pickAvatar() {    if (!onPickFiles || busy === "avatar") return;
    setBusy("avatar");
    setError("");
    try {
      const paths = await onPickFiles();
      if (paths.length === 0) return;
      // 服务端读图并统一转 256px PNG（浏览器进程没有文件读取桥）
      await api.uploadLanAvatarFromPath?.(paths[0]);
      const url = await api.lanAvatarUrl?.(status?.device_id ?? "");
      if (url) {
        if (myAvatarUrl) URL.revokeObjectURL(myAvatarUrl);
        setMyAvatarUrl(url);
      }
      setNotice("头像已更新，同事那边稍后会自动刷新。");
    } catch {
      setError("头像没有保存成功，请换一张图片试试。");
    } finally {
      setBusy("");
    }
  }

  async function submitDisplayName() {
    const next = nameDraft.trim().slice(0, 24);
    setEditingName(false);
    if (!next || next === status?.display_name) return;
    setBusy("name");
    try {
      const result = await api.updateLanSettings({ display_name: next });
      setStatus(result.status);
      setNotice("昵称已更新，同事那边几秒内会自动刷新。");
    } catch {
      setError("昵称没有保存成功，稍后再试。");
    } finally {
      setBusy("");
    }
  }

  async function submitMessage(event?: FormEvent) {
    event?.preventDefault();
    const text = draft.trim();
    if (!text || busy === "send" || !activeId) return;
    // 目标直接从 activeId 推导：不经过 activeConversation（它可能因
    // 会话列表暂缺而为 null），保证私聊消息绝不误发到群聊。
    const target = activeId.startsWith("dm:") ? activeId.slice(3) : null;
    setBusy("send");
    stickRef.current = true;
    const optimistic: LanMessage = {
      id: `local-${Date.now()}`,
      conversation_id: activeId,
      group_id: groupId,
      sender_id: status?.device_id ?? "me",
      sender_name: status?.display_name || "我",
      direction: "out",
      seq: null,
      kind: "text",
      body: text,
      attachment_id: null,
      status: "sending",
      created_at: new Date().toISOString(),
      read_at: null,
    };
    setMessages((current) => [...current, optimistic]);
    setDraft("");
    // 自己的消息立刻上弹幕：轮询回来时 id 已在 seenRef 里，不会重复飘。
    markSeen([optimistic]);
    try {
      const saved = await api.sendLanMessage(text, undefined, target ?? undefined);
      seenRef.current.add(saved.id);
      setMessages((current) =>
        current.map((item) => (item.id === optimistic.id ? saved : item)),
      );
      setError("");
      void refreshConversations();
    } catch {
      setMessages((current) =>
        current.map((item) =>
          item.id === optimistic.id ? { ...item, status: "failed" } : item,
        ),
      );
      setError("消息没有发出去，检查网络后再试。");
    } finally {
      setBusy("");
      inputRef.current?.focus();
    }
  }

  async function resend(message: LanMessage) {
    setBusy(`resend-${message.id}`);
    const target = activeId.startsWith("dm:") ? activeId.slice(3) : null;
    try {
      const saved = await api.sendLanMessage(
        message.body,
        undefined,
        target ?? undefined,
      );
      setMessages((current) =>
        current.map((item) => (item.id === message.id ? saved : item)),
      );
      seenRef.current.add(saved.id);
      markSeen([saved]);
      setError("");
    } catch {
      setError("重发失败，稍后再试。");
    } finally {
      setBusy("");
    }
  }

  async function loadEarlier() {
    const first = messages[0];
    if (!first || !activeId) return;
    setBusy("earlier");
    try {
      const page = await api.listLanMessages(first.created_at, MESSAGE_LIMIT, activeId);
      // 加载更早的消息会在顶部插入内容：保持当前视口位置不跳动。
      const list = listRef.current;
      const previousHeight = list?.scrollHeight ?? 0;
      const previousTop = list?.scrollTop ?? 0;
      setMessages((current) => mergeMessages(current, page.items, activeId));
      setHasMore(page.total >= MESSAGE_LIMIT);
      requestAnimationFrame(() => {
        if (!list) return;
        list.scrollTop = previousTop + (list.scrollHeight - previousHeight);
      });
    } catch {
      setError("更早的消息暂时读不到。");
    } finally {
      setBusy("");
    }
  }

  async function confirmTransfer(transfer: LanTransfer, accept: boolean) {
    setBusy(`transfer-${transfer.id}`);
    try {
      if (accept) await api.confirmLanTransfer(transfer.id, true);
      else await api.declineLanTransfer(transfer.id);
      const items = await api.listLanTransfers(50);
      setTransfers(items);
      setNotice(accept ? "已接收文件，正在传输。" : "已拒绝这次传输。");
    } catch {
      setError("确认操作没有成功，请稍后再试。");
    } finally {
      setBusy("");
    }
  }

  async function cancelTransfer(transfer: LanTransfer) {
    setBusy(`transfer-${transfer.id}`);
    try {
      await api.cancelLanTransfer(transfer.id);
      setTransfers(await api.listLanTransfers(50));
    } catch {
      setError("取消传输失败。");
    } finally {
      setBusy("");
    }
  }

  async function enableLan() {
    setBusy("enable");
    try {
      const result = await api.updateLanSettings({ enabled: true });
      setStatus(result.status);
      setError("");
    } catch {
      setError("开启失败，请在主窗口的设置里再试一次。");
    } finally {
      setBusy("");
    }
  }

  function openMainWindow() {
    if (onOpenWindow) {
      onOpenWindow("lan");
      return;
    }
    const params = new URLSearchParams(window.location.search);
    params.set("view", "lan");
    params.delete("message");
    window.open(`${window.location.pathname}?${params.toString()}`, "_blank", "noopener");
  }

  function onDraftKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== "Enter" || event.shiftKey) return;
    if (event.nativeEvent.isComposing) return;
    event.preventDefault();
    void submitMessage();
  }

  function choosePeer(peer: LanPeer) {
    const mode = pickerFor;
    setPickerFor(null);
    if (mode === "attach") {
      // 从设备列表选中某同事发文件：切进对应私聊再发，文件消息落在私聊里。
      const conversationId = `dm:${peer.device_id}`;
      setActiveId(conversationId);
      void sendFilesInConversation(conversationId, peer.display_name);
      return;
    }
    selectConversation(`dm:${peer.device_id}`);
    inputRef.current?.focus();
  }

  // 状态接口完全连不上：明确告诉用户，并给重试/主窗口入口。
  if (!status && error) {
    return (
      <div className="lan-chat-gate">
        <div className="lan-chat-gate-card">
          <WifiOff aria-hidden="true" size={34} />
          <h1>聊天窗口连不上本机服务</h1>
          <p>
            本机 MKB 服务可能还在启动，或者打开窗口时没有拿到授权。
            点「重试」；如果一直不行，回到主窗口的局域网页。
          </p>
          <p className="lan-chat-gate-error">{error}</p>
          <button
            className="primary-button"
            onClick={() => {
              setError("");
              void refreshStatus();
            }}
            type="button"
          >
            <RefreshCw aria-hidden="true" size={16} /> 重试
          </button>
          <button className="text-button" onClick={openMainWindow} type="button">
            打开主窗口的局域网页
          </button>
        </div>
      </div>
    );
  }

  // 服务还在启动（status 未返回且没有报错）：给出明确的加载中画面，
  // 不要渲染空壳——独立聊天窗口在没有这层时会白屏好几秒，用户以为
  // 窗口坏了（首次启动 / 服务重启时实测）。
  if (!status && !error) {
    return (
      <div className="lan-chat-gate">
        <div className="lan-chat-gate-card">
          <LoaderCircle aria-hidden="true" size={34} className="lan-chat-loading-icon" />
          <h1>MKB 正在启动…</h1>
          <p>
            正在连接本机服务。首次启动（或刚更新后）需要解包和初始化，
            可能要 1-2 分钟；这个窗口就绪后会自动进入聊天。
          </p>
        </div>
      </div>
    );
  }

  if (status && !status.licensed) {
    return (
      <div className="lan-chat-gate">
        <div className="lan-chat-gate-card">
          <MessagesSquare aria-hidden="true" size={34} />
          <h1>局域网聊天是专业版功能</h1>
          <p>
            同一个 Wi-Fi 下的同事自动出现在这里，文字、私聊、文件互传都在聊天窗口完成。
            新安装的 MKB 自带 14 天完整试用；试用期结束后需要专业版继续使用。
          </p>
          <p className="lan-chat-gate-price">
            专业版 ¥249 / 年 · ¥599 终身；团队版 ¥499 / 席位 / 年（5 席起）
          </p>
          <button className="primary-button" onClick={openMainWindow} type="button">
            <KeyRound aria-hidden="true" size={16} /> 打开主窗口查看价格并购买
          </button>
          <small>
            <ShieldCheck aria-hidden="true" size={13} /> 授权码本机离线校验；付款后也可以把机器码发给服务商人工发码。
          </small>
        </div>
      </div>
    );
  }

  if (status && !status.enabled) {
    return (
      <div className="lan-chat-gate">
        <div className="lan-chat-gate-card">
          <WifiOff aria-hidden="true" size={34} />
          <h1>局域网协作已关闭</h1>
          <p>开启后，同一个局域网里的 MKB 会自动组成一个群聊，也可以私聊和传文件。</p>
          <button
            className="primary-button"
            disabled={busy === "enable"}
            onClick={() => void enableLan()}
            type="button"
          >
            {busy === "enable" ? "正在开启…" : "开启局域网协作"}
          </button>
          <button className="text-button" onClick={openMainWindow} type="button">
            打开主窗口设置
          </button>
        </div>
      </div>
    );
  }

  // LAN 一直没就绪（试用有效、开关也开着，但服务起不来）：诊断卡自助处理。
  if (status && !status.running && startupTimedOut) {
    return (
      <div className="lan-chat-gate">
        <div className="lan-chat-gate-card">
          <ShieldAlert aria-hidden="true" size={34} />
          <h1>局域网服务没能启动</h1>
          <p>
            聊天需要本机的局域网服务。最常见的原因是 Windows 防火墙拦住了它。
            点下面的按钮放行；如果 Windows 弹出确认框，请点「是」。
          </p>
          {status.last_error && (
            <p className="lan-chat-gate-error">
              技术信息：{status.last_error}
            </p>
          )}
          <button
            className="primary-button"
            disabled={repairing}
            onClick={() => void repairLan()}
            type="button"
          >
            {repairing ? (
              <>
                <LoaderCircle aria-hidden="true" className="spin" size={16} /> 正在放行…
              </>
            ) : (
              <>
                <ShieldCheck aria-hidden="true" size={16} /> 一键允许局域网访问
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
                <LoaderCircle aria-hidden="true" className="spin" size={16} /> 重启中…
              </>
            ) : (
              "重新启动局域网服务"
            )}
          </button>
          <button className="text-button" onClick={openMainWindow} type="button">
            打开主窗口的局域网页查看详细诊断
          </button>
        </div>
      </div>
    );
  }

  return (
    <div
      className="lan-chat-app"
      data-drag-over={dragOver || undefined}
      aria-label={dragOver ? "拖入文件区" : undefined}
    >
      {dragOver && (
        <div className="lan-chat-drop-overlay" aria-hidden="true">
          <div className="lan-chat-drop-card">
            <p>松开鼠标，把文件发给同事</p>
          </div>
        </div>
      )}
      <aside aria-label="会话列表" className="lan-chat-sidebar">
        <div className="lan-chat-brand">
          <div>
            <strong>MKB 聊天</strong>
            <span>
              {status?.running ? (
                <>
                  <Wifi aria-hidden="true" size={12} /> {status.online} 台在线
                </>
              ) : (
                <>
                  <LoaderCircle aria-hidden="true" className="spin" size={12} />{" "}
                  正在连接
                </>
              )}
            </span>
          </div>
          <button
            className="lan-chat-icon"
            onClick={openMainWindow}
            title="打开主窗口"
            type="button"
          >
            <ExternalLink aria-hidden="true" size={16} />
          </button>
        </div>

        <label className="lan-chat-search">
          <Search aria-hidden="true" size={15} />
          <input
            aria-label="搜索会话"
            onChange={(event) => setSearch(event.target.value)}
            placeholder="搜索同事"
            value={search}
          />
          {search && (
            <button
              aria-label="清空搜索"
              className="lan-chat-search-clear"
              onClick={() => setSearch("")}
              type="button"
            >
              <X aria-hidden="true" size={13} />
            </button>
          )}
        </label>

        <div className="lan-chat-list" role="listbox" aria-label="会话">
          {listItems.length === 0 ? (
            <div className="lan-chat-list-empty">
              <Users aria-hidden="true" size={26} />
              <p>还没有发现同事的电脑</p>
              <span>让同事也打开 MKB，连同一个 Wi-Fi 或网线。</span>
            </div>
          ) : (
            listItems.map((item) => {
              const peer = item.peer_id ? peerById.get(item.peer_id) : null;
              const online = item.kind === "group" ? true : Boolean(peer?.online);
              const title =
                item.kind === "dm"
                  ? peer?.display_name ||
                    item.title ||
                    (item.peer_id ? `同事 ${item.peer_id.slice(0, 6)}` : "私聊")
                  : "局域网群聊";
              return (
                <button
                  aria-selected={item.conversation_id === activeId}
                  className="lan-chat-list-item"
                  data-active={item.conversation_id === activeId}
                  key={item.conversation_id}
                  onClick={() => selectConversation(item.conversation_id)}
                  role="option"
                  type="button"
                >
                  <span
                    className="lan-chat-avatar"
                    data-kind={item.kind}
                    data-online={online}
                  >
                    {item.kind === "group" ? (
                      <Users aria-hidden="true" size={18} />
                    ) : item.peer_id && avatarUrls[item.peer_id] ? (
                      <img alt="" src={avatarUrls[item.peer_id]} />
                    ) : (
                      initialOf(title)
                    )}
                    {item.kind === "dm" && (
                      <i aria-hidden="true" data-online={online} className="lan-chat-dot" />
                    )}
                  </span>
                  <span className="lan-chat-list-body">
                    <span className="lan-chat-list-top">
                      <strong>{title}</strong>
                      <time>{formatListTime(item.last_at)}</time>
                    </span>
                    <span className="lan-chat-list-bottom">
                      <span>{item.preview || (item.kind === "group" ? "和大家说句话" : "开始私聊")}</span>
                      {item.unread > 0 && (
                        <b className="lan-chat-unread">
                          {item.unread > 99 ? "99+" : item.unread}
                        </b>
                      )}
                    </span>
                  </span>
                </button>
              );
            })
          )}
        </div>

        <div className="lan-chat-me">
          <button
            aria-label="修改头像"
            className="lan-chat-avatar lan-chat-avatar-btn"
            data-kind="me"
            disabled={busy === "avatar"}
            onClick={() => void pickAvatar()}
            title="点击修改头像（PNG，64–256px）"
            type="button"
          >
            {myAvatarUrl ? (
              <img alt="" src={myAvatarUrl} />
            ) : (
              initialOf(status?.display_name || "我")
            )}
            <i aria-hidden="true" className="lan-chat-avatar-edit">✎</i>
          </button>
          <span>
            {editingName ? (
              <input
                aria-label="修改昵称"
                autoFocus
                maxLength={24}
                onBlur={() => setEditingName(false)}
                onChange={(event) => setNameDraft(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") void submitDisplayName();
                  if (event.key === "Escape") setEditingName(false);
                }}
                value={nameDraft}
              />
            ) : (
              <button
                aria-label="修改昵称"
                className="lan-chat-name-btn"
                onClick={() => {
                  setNameDraft(status?.display_name || "");
                  setEditingName(true);
                }}
                title="点击修改昵称"
                type="button"
              >
                <strong>{status?.display_name || "我"}</strong>
                <i aria-hidden="true">✎</i>
              </button>
            )}
            {/* IP 由局域网分配，只读不可改 */}
            <small title="IP 由网络自动分配，不可修改">{status?.ip || "本机"}</small>
          </span>
          {totalUnread > 0 && <b className="lan-chat-unread">{totalUnread}</b>}
        </div>
      </aside>

      <main className="lan-chat-main">
        <header className="lan-chat-header">
          <div className="lan-chat-header-title">
            <h1>{activeTitle}</h1>
            <p>
              {activeConversation?.kind === "group" ? (
                status?.running ? (
                  `${status.online} 位同事在线 · 消息会发给同一局域网里的所有人`
                ) : (
                  "正在连接局域网…"
                )
              ) : activePeer ? (
                activePeer.online ? (
                  `在线 · ${activePeer.ip}`
                ) : (
                  "离线 · 消息会在对方上线后送达"
                )
              ) : (
                "私聊"
              )}
            </p>
          </div>
          <div className="lan-chat-header-actions">
            <div className="lan-chat-danmaku-ctrl">
              <button
                aria-expanded={danmakuPanelOpen}
                aria-pressed={danmakuEnabled}
                className="lan-chat-pill"
                data-active={danmakuEnabled}
                onClick={() => {
                  const next = !danmakuEnabled;
                  setDanmakuEnabled(next);
                  // 桌面全屏弹幕走服务端设置（宠物线程读取），立即生效。
                  void api
                    .updateLanSettings({ danmaku_enabled: next })
                    .catch(() => {
                      // 失败回滚，用户下次点击再试。
                      setDanmakuEnabled(!next);
                    });
                }}
                title={danmakuEnabled ? "关闭桌面弹幕" : "打开桌面弹幕"}
                type="button"
              >
                <Sparkles aria-hidden="true" size={14} /> 弹幕
              </button>
              <button
                aria-label="弹幕设置"
                aria-expanded={danmakuPanelOpen}
                className="lan-chat-icon lan-chat-danmaku-gear"
                onClick={() => setDanmakuPanelOpen((value) => !value)}
                title="弹幕字号"
                type="button"
              >
                <Settings2 aria-hidden="true" size={13} />
              </button>
              {danmakuPanelOpen && (
                <div
                  aria-label="弹幕字号设置"
                  className="lan-chat-danmaku-panel"
                  role="group"
                >
                  <span>弹幕字号</span>
                  <button
                    aria-label="缩小弹幕"
                    disabled={danmakuScale <= DANMAKU_SCALE_MIN}
                    onClick={() => {
                      const next = Math.max(
                        DANMAKU_SCALE_MIN,
                        Math.round((danmakuScale - 0.1) * 10) / 10,
                      );
                      setDanmakuScale(next);
                      void api
                        .updateLanSettings({ danmaku_font_scale: next })
                        .catch(() => setDanmakuScale(danmakuScale));
                    }}
                    type="button"
                  >
                    −
                  </button>
                  <b>{Math.round(danmakuScale * 100)}%</b>
                  <button
                    aria-label="放大弹幕"
                    disabled={danmakuScale >= DANMAKU_SCALE_MAX}
                    onClick={() => {
                      const next = Math.min(
                        DANMAKU_SCALE_MAX,
                        Math.round((danmakuScale + 0.1) * 10) / 10,
                      );
                      setDanmakuScale(next);
                      void api
                        .updateLanSettings({ danmaku_font_scale: next })
                        .catch(() => setDanmakuScale(danmakuScale));
                    }}
                    type="button"
                  >
                    ＋
                  </button>
                  <span className="lan-chat-danmaku-sep" />
                  <span title="只影响你自己发的消息的弹幕颜色">我的弹幕</span>
                  {DANMAKU_THEME_SWATCHES.map((theme) => (
                    <button
                      aria-label={`我的弹幕 ${theme.label}`}
                      className="lan-chat-danmaku-swatch"
                      data-active={danmakuTheme === theme.key}
                      key={theme.key}
                      onClick={() => {
                        const previous = danmakuTheme;
                        setDanmakuTheme(theme.key);
                        void api
                          .updateLanSettings({ danmaku_theme: theme.key })
                          .catch(() => setDanmakuTheme(previous));
                      }}
                      style={{ background: theme.swatch }}
                      title={`${theme.label}（只影响你自己发的消息）`}
                      type="button"
                    />
                  ))}
                  <input
                    aria-label="我的弹幕 自定义颜色"
                    className="lan-chat-danmaku-swatch lan-chat-danmaku-custom"
                    data-active={danmakuTheme.startsWith("#")}
                    onChange={(event) => {
                      const next = event.target.value.toLowerCase();
                      setDanmakuCustomColor(next);
                      commitDanmakuTheme(next);
                    }}
                    title="自定义颜色（只影响你自己发的消息）"
                    type="color"
                    value={
                      /^#[0-9a-f]{6}$/i.test(danmakuCustomColor)
                        ? danmakuCustomColor
                        : "#38BDF8"
                    }
                  />
                </div>
              )}
            </div>
            <button
              className="lan-chat-icon"
              onClick={() => {
                void refreshStatus();
                void refreshConversations();
                void refreshPeers();
              }}
              title="刷新"
              type="button"
            >
              <RefreshCw aria-hidden="true" size={16} />
            </button>
            <button
              className="lan-chat-icon"
              onClick={openMainWindow}
              title="局域网设置"
              type="button"
            >
              <Settings2 aria-hidden="true" size={16} />
            </button>
          </div>
        </header>

        {(error || notice) && (
          <div className="lan-chat-banner" data-kind={error ? "error" : "notice"}>
            <span>{error || notice}</span>
            <button
              aria-label="关闭提示"
              onClick={() => {
                setError("");
                setNotice("");
              }}
              type="button"
            >
              <X aria-hidden="true" size={13} />
            </button>
          </div>
        )}

        <div className="lan-chat-timeline">
          <div
            aria-label="聊天记录"
            aria-live="polite"
            className="lan-chat-body"
            ref={listRef}
            role="log"
          >
            {hasMore && (
              <button
                className="lan-chat-load-earlier"
                disabled={busy === "earlier"}
                onClick={() => void loadEarlier()}
                type="button"
              >
                {busy === "earlier" ? "正在加载…" : "加载更早的消息"}
              </button>
            )}

          {timeline.length === 0 ? (
            <div className="lan-chat-empty">
              <MessagesSquare aria-hidden="true" size={40} />
              <h2>
                {activeConversation?.kind === "group"
                  ? "局域网群聊"
                  : `和 ${activeTitle} 的私聊`}
              </h2>
              <p>
                {activeConversation?.kind === "group"
                  ? "同一个 Wi-Fi 或网线下的 MKB 会自动出现在这里，不需要加好友。"
                  : "私聊只有你们两个人能看到。点输入框旁边的回形针可以发文件。"}
              </p>
            </div>
          ) : (
            timeline.map((entry, index) => {
              if ("transfer" in entry) {
                return (
                  <TransferCard
                    busy={busy === `transfer-${entry.transfer.id}`}
                    key={entry.key}
                    onCancel={() => void cancelTransfer(entry.transfer)}
                    onConfirm={(accept) => void confirmTransfer(entry.transfer, accept)}
                    onReveal={onReveal}
                    peerName={
                      peerById.get(entry.transfer.peer_id)?.display_name ||
                      activePeer?.display_name ||
                      "同事"
                    }
                    transfer={entry.transfer}
                  />
                );
              }
              const message = entry.message;
              const previous = timeline[index - 1];
              const showDay =
                !previous ||
                !("message" in previous) ||
                formatDay(previous.message.created_at) !== formatDay(message.created_at);
              return (
                <div
                  className="lan-chat-row"
                  data-direction={message.direction}
                  key={entry.key}
                >
                  {showDay && <div className="lan-chat-day">{formatDay(message.created_at)}</div>}
                  <article
                    className="lan-chat-message"
                    data-direction={message.direction}
                    data-status={message.status}
                    data-testid="lan-chat-message"
                  >
                    {message.direction === "in" && (
                      <span className="lan-chat-avatar" data-kind="dm">
                        {message.sender_id && avatarUrls[message.sender_id] ? (
                          <img alt="" src={avatarUrls[message.sender_id]} />
                        ) : (
                          initialOf(message.sender_name)
                        )}
                      </span>
                    )}
                    <div className="lan-chat-message-main">
                      {message.direction === "in" && (
                        <span className="lan-chat-sender">
                          {message.sender_name || "同事"}
                        </span>
                      )}
                      <div
                        className="lan-chat-bubble"
                        data-kind={message.kind === "file" ? "file" : undefined}
                      >
                        {message.kind === "file" ? (
                          <span className="lan-chat-file-note">
                            <Paperclip aria-hidden="true" size={13} />
                            {message.body}
                            {message.status === "sending" && " · 发送中"}
                            {message.status === "failed" && " · 失败"}
                          </span>
                        ) : (
                          message.body
                        )}
                        {message.status === "failed" && message.kind !== "file" && (
                          <span className="lan-chat-failed">
                            未送达
                            <button
                              disabled={busy === `resend-${message.id}`}
                              onClick={() => void resend(message)}
                              type="button"
                            >
                              <RefreshCw aria-hidden="true" size={11} /> 重发
                            </button>
                          </span>
                        )}
                      </div>
                      <time className="lan-chat-time">{formatClock(message.created_at)}</time>
                    </div>
                    {message.direction === "out" && (
                      <span className="lan-chat-avatar" data-kind="me">
                        {myAvatarUrl ? (
                          <img alt="" src={myAvatarUrl} />
                        ) : (
                          initialOf(status?.display_name || "我")
                        )}
                      </span>
                    )}
                  </article>
                </div>
              );
            })
          )}
          </div>
          {jumpVisible && (
            <button
              aria-label="回到底部"
              className="lan-chat-jump"
              onClick={scrollToBottom}
              title="回到底部"
              type="button"
            >
              <ArrowDown aria-hidden="true" size={16} />
            </button>
          )}
        </div>

        <form className="lan-chat-composer" onSubmit={(event) => void submitMessage(event)}>
          <textarea
            aria-label="消息内容"
            maxLength={4000}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={onDraftKeyDown}
            placeholder={
              activeConversation?.kind === "dm"
                ? `发消息给 ${activeTitle}，Enter 发送，Shift+Enter 换行`
                : "和大家说点什么，Enter 发送，Shift+Enter 换行"
            }
            ref={inputRef}
            rows={1}
            value={draft}
          />
          <div className="lan-chat-composer-actions">
            <button
              aria-label="发送文件"
              className="lan-chat-attach"
              disabled={busy === "attach"}
              onClick={attach}
              title={activePeer ? "发送文件" : "选择一位同事发送文件"}
              type="button"
            >
              {busy === "attach" ? (
                <LoaderCircle aria-hidden="true" className="spin" size={20} />
              ) : (
                <Paperclip aria-hidden="true" size={20} />
              )}
            </button>
            <button
              aria-label="发送"
              className="lan-chat-send"
              disabled={busy === "send" || draft.trim() === "" || !activeId}
              type="submit"
            >
              {busy === "send" ? (
                <LoaderCircle aria-hidden="true" className="spin" size={18} />
              ) : (
                <Send aria-hidden="true" size={18} />
              )}
              <span>发送</span>
            </button>
          </div>
        </form>
      </main>

      {pickerFor && (
        <div
          aria-label="选择同事"
          aria-modal="true"
          className="lan-chat-picker-backdrop"
          role="dialog"
        >
          <div className="lan-chat-picker">
            <header>
              <div>
                <h2>{pickerFor === "attach" ? "把文件发给谁？" : "和谁私聊？"}</h2>
                <p>文件会直接在这条私聊里显示进度。</p>
              </div>
              <button
                aria-label="关闭"
                className="lan-chat-icon"
                onClick={() => setPickerFor(null)}
                type="button"
              >
                <X aria-hidden="true" size={16} />
              </button>
            </header>
            {onlinePeers.length === 0 ? (
              <div className="lan-chat-picker-empty">
                <WifiOff aria-hidden="true" size={24} />
                <p>现在还没有同事在线。</p>
              </div>
            ) : (
              <div className="lan-chat-picker-list">
                {onlinePeers.map((peer) => (
                  <button
                    className="lan-chat-picker-item"
                    key={peer.device_id}
                    onClick={() => choosePeer(peer)}
                    type="button"
                  >
                    <span className="lan-chat-avatar" data-kind="dm" data-online="true">
                      {initialOf(peer.display_name || peer.hostname || "同事")}
                    </span>
                    <span>
                      <strong>{peer.display_name || peer.hostname || "同事"}</strong>
                      <small>{peer.ip}</small>
                    </span>
                    {pickerFor === "attach" ? (
                      <FileArchive aria-hidden="true" size={16} />
                    ) : (
                      <MessagesSquare aria-hidden="true" size={16} />
                    )}
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function TransferCard({
  transfer,
  peerName,
  busy,
  onConfirm,
  onCancel,
  onReveal,
}: {
  transfer: LanTransfer;
  peerName: string;
  busy: boolean;
  onConfirm: (accept: boolean) => void;
  onCancel: () => void;
  onReveal?: (path: string) => void;
}) {
  const progress = progressOf(transfer);
  const outgoing = transfer.direction === "out";
  const active = transfer.status === "transferring" || transfer.status === "accepted";
  return (
    <article className="lan-chat-transfer" data-direction={transfer.direction}>
      <div className="lan-chat-transfer-icon">
        <FileArchive aria-hidden="true" size={20} />
      </div>
      <div className="lan-chat-transfer-main">
        <div className="lan-chat-transfer-head">
          <strong>{itemsSummary(transfer)}</strong>
          <span>{formatBytes(transfer.total_bytes)}</span>
        </div>
        <p>
          {outgoing ? "我发送的文件" : `${peerName} 发来文件`} ·{" "}
          {transferStatusText[transfer.status]}
        </p>
        {active && (
          <div
            aria-label={`传输进度 ${progress}%`}
            aria-valuemax={100}
            aria-valuemin={0}
            aria-valuenow={progress}
            className="lan-chat-progress"
            role="progressbar"
          >
            <span style={{ width: `${progress}%` }} />
          </div>
        )}
        <div className="lan-chat-transfer-actions">
          {transfer.status === "waiting_confirm" && !outgoing && (
            <>
              <button
                className="lan-chat-action primary"
                disabled={busy}
                onClick={() => onConfirm(true)}
                type="button"
              >
                <Check aria-hidden="true" size={13} /> 接收
              </button>
              <button
                className="lan-chat-action"
                disabled={busy}
                onClick={() => onConfirm(false)}
                type="button"
              >
                <Ban aria-hidden="true" size={13} /> 拒绝
              </button>
            </>
          )}
          {active && outgoing && (
            <button
              className="lan-chat-action"
              disabled={busy}
              onClick={onCancel}
              type="button"
            >
              <X aria-hidden="true" size={13} /> 取消
            </button>
          )}
          {transfer.status === "done" && transfer.save_dir && !outgoing && onReveal && (
            <button
              className="lan-chat-action"
              onClick={() => onReveal(transfer.save_dir ?? "")}
              type="button"
            >
              <FolderOpen aria-hidden="true" size={13} /> 打开文件夹
            </button>
          )}
          {transfer.status === "failed" && transfer.error_code && (
            <span className="lan-chat-transfer-error">
              {transferErrorText(transfer.error_code)}
            </span>
          )}
        </div>
      </div>
    </article>
  );
}
