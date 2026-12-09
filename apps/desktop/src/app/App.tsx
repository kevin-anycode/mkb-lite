import {
  BookOpenText,
  Bot,
  CalendarDays,
  CircleHelp,
  Radio,
  CheckCircle2,
  Copy,
  FileDiff,
  FileSpreadsheet,
  FileText,
  KeyRound,
  Mail,
  MessagesSquare,
  ScanText,
  Search,
  Settings,
  ShieldCheck,
  Sparkles,
  Star,
  Wrench,
} from "lucide-react";
import { open } from "@tauri-apps/plugin-dialog";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { isTauriEnvironment } from "../api/env";
import { captureShellActionId, pickFilesInBrowser, storedToken, uploadFilesForImport } from "../api/fetch-transport";
import type { NotificationFeed, SelectionSearchPoll, ShellAction,
  ShellIntegrationStatus,
  TaskNotification,
  LicenseStatus,
} from "../api/types";
import { TaskToast } from "../components/TaskToast";
import { notifyUser } from "../notify";

import type { LibraryApi } from "../features/libraries/LibraryPage";
import type { CloudModelApi } from "../features/settings/CloudModelPanel";
import type { HotkeyApi } from "../features/settings/HotkeyPanel";
import type { PetApi } from "../features/settings/PetPanel";
import type { ReminderApi } from "../features/settings/ReminderPanel";
import { LibraryPage } from "../features/libraries/LibraryPage";
import type { MailApi } from "../features/mail/MailPage";
import { MailPage } from "../features/mail/MailPage";
import type { AskApi } from "../features/ask/AskPage";
import { AskPage } from "../features/ask/AskPage";
import type { SearchApi } from "../features/search/SearchPage";
import { QuickSearchPage } from "../features/search/QuickSearchPage";
import { TextExtractPage, type TextExtractApi } from "../features/extract/TextExtractPage";
import { SearchPage } from "../features/search/SearchPage";
import { BriefingPage, type BriefingApi } from "../features/briefing/BriefingPage";
import { SettingsPage } from "../features/settings/SettingsPage";
import { LicenseGate } from "../features/settings/LicenseGate";
import type { LicenseApi } from "../features/settings/LicensePanel";
import type { StorageApi } from "../features/settings/StoragePanel";
import type { ModelApi } from "../features/settings/LocalAiPanel";
import type { TaskApi } from "../features/tasks/TaskCenterPage";
import { TaskCenterPage } from "../features/tasks/TaskCenterPage";
import { FavoritesPage, type FavoritesApi } from "../features/favorites/FavoritesPage";
import type { WebClipsApi } from "../features/favorites/WebClipsPanel";
import { VaultPage, type VaultApi } from "../features/vault/VaultPage";
import { WorkLogPage, type WorklogApi } from "../features/worklog/WorkLogPage";
import { ComparePage, type CompareApi } from "../features/compare/ComparePage";
import { ExcelQueryPage, type ExcelApi } from "../features/excel/ExcelQueryPage";
import { DuplicatesPage, type DuplicateApi } from "../features/duplicates/DuplicatesPage";
import { HelpCenterPage } from "../features/help/HelpCenterPage";
import type { LanApi } from "../features/lan/LanPage";
import { LanPage } from "../features/lan/LanPage";
import { LanChatWindow } from "../features/lan/LanChatWindow";
import { TodayPage, type TodayApi } from "../features/today/TodayPage";
import { MeetingsPage, type MeetingsApi } from "../features/meetings/MeetingsPage";
import { FileToolsPage, type FileToolsApi } from "../features/tools/FileToolsPage";
import { HelpProvider } from "../features/help/helpContext";
import { OnboardingPage } from "../onboarding/OnboardingPage";

// iOS 设置风格的侧栏：每个目的地一个彩色圆角方块图标（tile）。
const destinations = [
  { id: "home", label: "今日总览", icon: Sparkles, tile: "#0a84ff" },
  { id: "search", label: "搜索", icon: Search, tile: "#32ade6" },
  { id: "ask", label: "AI 问答", icon: Bot, tile: "#5e5ce6" },
  { id: "libraries", label: "文件库", icon: BookOpenText, tile: "#ff9500" },
  { id: "compare", label: "文档对比", icon: FileDiff, tile: "#ff375f" },
  { id: "excel", label: "查表格", icon: FileSpreadsheet, tile: "#32ade6" },
  { id: "duplicates", label: "重复文件", icon: Copy, tile: "#64d2ff" },
  { id: "mail", label: "邮件", icon: Mail, tile: "#05c8bf" },
  { id: "lan", label: "局域网", icon: MessagesSquare, tile: "#0a84ff" },
  { id: "meetings", label: "会议纪要", icon: CalendarDays, tile: "#ff9500" },
  { id: "tools", label: "文件工具箱", icon: Wrench, tile: "#5e5ce6" },
  { id: "favorites", label: "收藏", icon: Star, tile: "#ffb300" },
  { id: "vault", label: "保险箱", icon: ShieldCheck, tile: "#30d158" },
  { id: "briefing", label: "每日简报", icon: Radio, tile: "#7c5cff" },
  { id: "extract", label: "文字提取", icon: ScanText, tile: "#ff6482" },
  { id: "tasks", label: "任务", icon: CheckCircle2, tile: "#34c759" },
  { id: "worklog", label: "工作日志", icon: FileText, tile: "#bf5af2" },
] as const;

// 设置不属于可拖拽的主导航：与帮助一起固定沉底，且排在帮助后面。
type Destination = typeof destinations[number]["id"] | "settings";

const NAV_ORDER_STORAGE_KEY = "mkb.nav.order";
const NAV_ORDER_VERSION_KEY = "mkb.nav.order.version";
// 后台任务通知：记录已提醒过的事件 id，避免轮询/重启后重复打扰。
const NOTIFICATION_SEEN_KEY = "mkb.notifications.seen.v1";
const NOTIFICATION_SEEN_LIMIT = 200;
// v1 会把升级新增的入口追加到末尾；v2 一次性把它们挪回默认邻居旁边。
const NAV_ORDER_VERSION = 2;
const NAV_ORDER_ADDED_IN_V2 = ["home", "meetings", "tools"] as const;

// 已提醒过的事件 id：null 表示本机还没有基线（首次启动只记录、不补弹历史通知）。
function loadSeenNotifications(): Set<string> | null {
  try {
    const raw = localStorage.getItem(NOTIFICATION_SEEN_KEY);
    if (raw === null) return null;
    const saved: unknown = JSON.parse(raw);
    if (!Array.isArray(saved)) return new Set();
    return new Set(saved.filter((id): id is string => typeof id === "string"));
  } catch {
    return new Set();
  }
}

function saveSeenNotifications(ids: Set<string>): void {
  try {
    localStorage.setItem(
      NOTIFICATION_SEEN_KEY,
      JSON.stringify([...ids].slice(-NOTIFICATION_SEEN_LIMIT)),
    );
  } catch {
    // 存储不可用时仅在本次会话内去重。
  }
}

// 读取持久化的导航顺序；过滤已下线的入口。升级新增的入口按默认顺序
// 插到相邻入口旁边，而不是沉到侧栏最底部（否则用户会以为还是旧版）。
function loadNavOrder(): Destination[] {
  const defaultOrder: Destination[] = destinations.map((item) => item.id);
  const ids: readonly string[] = defaultOrder;
  try {
    const raw = localStorage.getItem(NAV_ORDER_STORAGE_KEY);
    const saved: unknown = raw ? JSON.parse(raw) : null;
    if (!Array.isArray(saved)) {
      localStorage.setItem(NAV_ORDER_VERSION_KEY, String(NAV_ORDER_VERSION));
      return [...defaultOrder];
    }
    let known: Destination[] = saved.filter((id): id is Destination => ids.includes(id));
    const savedVersion = Number(localStorage.getItem(NAV_ORDER_VERSION_KEY) ?? "1");
    const migrate = !Number.isFinite(savedVersion) || savedVersion < NAV_ORDER_VERSION;
    const additions: Destination[] = migrate
      ? [...NAV_ORDER_ADDED_IN_V2]
      : defaultOrder.filter((id) => !known.includes(id));
    if (migrate) {
      known = known.filter((id) => !additions.includes(id));
    }
    for (const id of additions) {
      const following = defaultOrder
        .slice(defaultOrder.indexOf(id) + 1)
        .find((item) => known.includes(item));
      const insertAt = following ? known.indexOf(following) : known.length;
      known.splice(insertAt, 0, id);
    }
    if (migrate) {
      localStorage.setItem(NAV_ORDER_STORAGE_KEY, JSON.stringify(known));
      localStorage.setItem(NAV_ORDER_VERSION_KEY, String(NAV_ORDER_VERSION));
    }
    return known;
  } catch {
    return [...defaultOrder];
  }
}

export interface SystemApi {
  pickLocalFolder(): Promise<string | null>;
  /** 打开独立应用窗口（同托盘/宠物入口，浏览器 app 模式）。 */
  openAppWindow?(view: string): Promise<void>;
}

/** 划词搜索轮询：3s 一次，兼作"窗口还开着"的心跳（服务端 >10s 无心跳视为未开窗）。 */
export interface SelectionApi {
  pollSelectionSearch?(): Promise<SelectionSearchPoll>;
}

/** 导航信号轮询：宠物/托盘点击 → 已开的主窗口切到对应页（seq_id 去重）。 */
export interface NavigationApi {
  pollWindowNavigation?(): Promise<{
    seq_id: number;
    view: string | null;
    at: number | null;
  }>;
}

/** 右键搜索深链（功能 2）：?shell=<id> 读动作 + consume 防重复。 */
export interface ShellActionsApi {
  getShellAction?(actionId: string): Promise<ShellAction>;
  consumeShellAction?(actionId: string): Promise<ShellAction>;
}

/** 设置页右键集成面板需要的安装/卸载方法（MkbClient 直接满足）。 */
export interface ShellIntegrationApi {
  getShellIntegration?(): Promise<ShellIntegrationStatus>;
  installShellIntegration?(): Promise<ShellIntegrationStatus>;
  uninstallShellIntegration?(): Promise<ShellIntegrationStatus>;
}

export interface TaskNotificationApi {
  getTaskNotifications(limit?: number): Promise<NotificationFeed>;
}

interface AppProps {
  api: LibraryApi & TaskApi & SearchApi & AskApi & ModelApi & CloudModelApi & MailApi & LanApi & SystemApi & StorageApi & FavoritesApi & WebClipsApi & VaultApi & WorklogApi & CompareApi & ExcelApi & DuplicateApi & SelectionApi & HotkeyApi & PetApi & ReminderApi & ShellActionsApi & ShellIntegrationApi & BriefingApi & TextExtractApi & TodayApi & MeetingsApi & FileToolsApi & TaskNotificationApi & LicenseApi & NavigationApi;
  onPickFiles?: () => Promise<string[]>;
  onPickDirectory?: () => Promise<string | null>;
  startService?: () => Promise<void>;
}

/** 深链：?view= 决定自动开窗落在哪个页面（划词 search / 快速搜索 quick / 托盘设置 settings）。 */
export function initialDestination(): Destination | "quick" | "chat" {
  const view = new URLSearchParams(window.location.search).get("view");
  if (view === "quick") return "quick";
  if (view === "chat") return "chat";
  if (view === "search") return "search";
  if (view === "mail") return "mail";
  if (view === "lan") return "lan";
  if (view === "settings") return "settings";
  if (view === "worklog") return "worklog";
  return "home";
}

/** 侧边栏品牌标：跟随当前桌面宠物换图标（/v1/pet/icon，2026-11-10 用户定规）。

 加载失败回退内置 brand-icon.png；PetPanel 换宠物后派发
 `mkb:pet-changed`，这里监听到重新拉取。
 */
function BrandMark({ api }: { api: AppProps["api"] }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let revoked: string | null = null;
    let alive = true;
    async function load() {
      const url = (await api.petIconUrl?.()) ?? null;
      if (!alive) {
        if (url) URL.revokeObjectURL(url);
        return;
      }
      if (revoked) URL.revokeObjectURL(revoked);
      revoked = url;
      setSrc(url);
      // 浏览器标签页 favicon 同步换（原生壳的窗口/任务栏图标由 PetIcons 换）
      if (url) {
        for (const link of document.querySelectorAll<HTMLLinkElement>(
          'link[rel="icon"], link[rel="apple-touch-icon"]',
        )) {
          link.href = url;
        }
      }
    }
    void load();
    // 另一扇窗换宠物时本窗不会收到广播事件，回到前台再拉一次
    const onFocus = () => void load();
    window.addEventListener("mkb:pet-changed", load);
    window.addEventListener("focus", onFocus);
    return () => {
      alive = false;
      window.removeEventListener("mkb:pet-changed", load);
      window.removeEventListener("focus", onFocus);
      if (revoked) URL.revokeObjectURL(revoked);
    };
  }, []);
  return (
    <img
      className="brand-mark"
      src={src ?? "/brand-icon.png"}
      alt=""
      aria-hidden="true"
      width={34}
      height={34}
    />
  );
}

export function App({ api, onPickFiles, onPickDirectory, startService }: AppProps) {
  const [onboardingComplete, setOnboardingComplete] = useState(
    () => localStorage.getItem("mkb.onboarding.complete") === "true",
  );
  const [active, setActive] = useState<Destination | "quick" | "help" | "chat">(initialDestination);
  // 帮助中心深链主题：由问号提示「查看帮助」写入，切页时随 HelpCenterPage 消费。
  const [helpTopic, setHelpTopic] = useState<string | undefined>(undefined);
  const [requestedConversationId, setRequestedConversationId] = useState<string | undefined>();
  const [serviceState, setServiceState] = useState(startService ? "本机服务准备中" : "本机服务已就绪");
  // 左侧「邮件」入口的角标：需要我处理的待办数（逾期 + 今天 + 待确认）。
  const [mailBadge, setMailBadge] = useState(0);
  // 左侧「局域网」入口的角标：未读消息 + 等待确认的高风险文件。
  const [lanBadge, setLanBadge] = useState(0);
  // 左侧「工作日志」入口的角标：今天的待办任务（计划中/进行中）+ 未过点的
  // 定时提醒，口径与工作日志页「任务」「定时提醒」两个板块一致。
  const [worklogBadge, setWorklogBadge] = useState(0);
  // 深链 ?view=lan&message=<id>：宠物/托盘点消息时定位到该条。
  const [lanMessageId] = useState(
    () => new URLSearchParams(window.location.search).get("message") ?? undefined,
  );
  // 划词搜索：新 seq_id 恰好触发一次搜索页跳转；同 seq_id 不重复。
  const lastSelectionSeqRef = useRef<number>(0);
  const [selectionQuery, setSelectionQuery] = useState<string | undefined>();
  const [selectionNotice, setSelectionNotice] = useState("");
  const [hotkeyNotice, setHotkeyNotice] = useState("");
  // 左侧导航拖拽排序：顺序持久化在 localStorage。
  // 拖拽中的源索引放在 ref 里：dragover 里要靠它判断「该不该 preventDefault」，
  // 只用 state 会因为在 dragstart→dragover 之间还没重渲染，导致 drop 不触发。
  const [navOrder, setNavOrder] = useState<Destination[]>(loadNavOrder);
  const [navDragIndex, setNavDragIndex] = useState<number | null>(null);
  const [navDropIndex, setNavDropIndex] = useState<number | null>(null);
  const navDragIndexRef = useRef<number | null>(null);
  const navItemRefs = useRef<Map<string, HTMLButtonElement>>(new Map());
  const navPointerDragRef = useRef<{ id: string; startY: number; active: boolean } | null>(null);
  const suppressNavClickRef = useRef(false);
  const navRef = useRef<HTMLElement | null>(null);
  const workspaceRef = useRef<HTMLElement | null>(null);
  // 后台任务通知：导入 / 扫描 / 模型安装统一走一条时间线，右下角最多同时显示 3 条。
  const [taskToasts, setTaskToasts] = useState<TaskNotification[]>([]);
  const [scanOpenSignal, setScanOpenSignal] = useState(0);
  // 授权状态：只用于界面门禁，服务端仍会独立校验，改前端绕不过去。
  const [license, setLicense] = useState<LicenseStatus | null>(null);

  const loadLicense = useCallback(async () => {
    if (!api.getLicense) return;
    try {
      setLicense(await api.getLicense());
    } catch {
      // 读不到授权状态时按「全部可用」处理，避免老服务或临时故障把功能锁死。
    }
  }, [api]);

  const hasFeature = useCallback(
    (feature: string) => license === null || license.features.includes(feature),
    [license],
  );

  /** 打开独立应用窗口：优先走后端同一套开窗脚本，失败/超时后退化为当前窗口。 */
  const openAppWindow = useCallback(
    (view: string) => {
      const params = new URLSearchParams(window.location.search);
      params.set("view", view);
      params.delete("message");
      const url = `${window.location.pathname}?${params.toString()}`;
      // 后端开窗失败、或 6 秒还没返回（脚本卡住/被杀软拦截）时，直接在
      // 当前窗口打开聊天，保证「点了有反应」，而不是静默失败。
      const fallback = () => window.location.assign(url);
      if (!api.openAppWindow) {
        fallback();
        return;
      }
      let settled = false;
      const timer = window.setTimeout(() => {
        if (settled) return;
        settled = true;
        fallback();
      }, 6000);
      api
        .openAppWindow(view)
        .then(() => {
          settled = true;
          window.clearTimeout(timer);
        })
        .catch(() => {
          if (settled) return;
          settled = true;
          window.clearTimeout(timer);
          fallback();
        });
    },
    [api],
  );

  useEffect(() => {
    void loadLicense();
  }, [loadLicense]);

  // 切页时：把当前导航项滚进可视区（菜单可滚动后仍能看见选中项），并把主内容滚回顶部。
  useEffect(() => {
    const current = navRef.current?.querySelector<HTMLElement>('[data-active="true"]');
    if (current && typeof current.scrollIntoView === "function") {
      current.scrollIntoView({ block: "nearest" });
    }
    const workspace = workspaceRef.current;
    if (workspace && typeof workspace.scrollTo === "function") {
      workspace.scrollTo({ top: 0 });
    }
  }, [active]);

  const dismissTaskToast = useCallback((id: string) => {
    setTaskToasts((current) => current.filter((item) => item.id !== id));
  }, []);

  const openTaskToast = useCallback((notification: TaskNotification) => {
    setTaskToasts((current) => current.filter((item) => item.id !== notification.id));
    if (notification.kind === "document_scan") {
      setActive("libraries");
      setScanOpenSignal((value) => value + 1);
      return;
    }
    if (notification.target === "duplicates") setActive("duplicates");
    else if (notification.target === "settings") setActive("settings");
    else setActive("tasks");
  }, []);

  const orderedDestinations = useMemo(
    () =>
      navOrder
        .map((id) => destinations.find((item) => item.id === id))
        .filter((item): item is (typeof destinations)[number] => Boolean(item)),
    [navOrder],
  );

  function commitNavOrder(next: Destination[]) {
    setNavOrder(next);
    try {
      localStorage.setItem(NAV_ORDER_STORAGE_KEY, JSON.stringify(next));
    } catch {
      // 存储不可用时顺序仅本次会话生效
    }
  }

  function reorderNav(from: number, to: number) {
    if (from === to || from < 0 || to < 0 || from >= navOrder.length || to >= navOrder.length) {
      return;
    }
    const next = [...navOrder];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    commitNavOrder(next);
  }

  // ---- 左侧导航拖拽排序（指针事件）----
  // 不用 HTML5 draggable：WebView2 里 drop 常常不派发（实测 dragstart/dragover
  // 有、drop 没有），而且按钮还要兼顾点击。指针拖动自己算落点，顺带支持
  // 「拖动中实时换位 + 边缘自动滚动」，点击和拖动靠 5px 位移区分。
  function onNavPointerDown(event: React.PointerEvent<HTMLButtonElement>, id: string) {
    if (event.button !== 0) return;
    navPointerDragRef.current = { id, startY: event.clientY, active: false };
    // jsdom 没有 pointer capture 实现，可选调用保证单测不炸
    event.currentTarget.setPointerCapture?.(event.pointerId);
  }

  function onNavPointerMove(event: React.PointerEvent<HTMLButtonElement>) {
    const drag = navPointerDragRef.current;
    if (!drag) return;
    if (!drag.active) {
      if (Math.abs(event.clientY - drag.startY) < 5) return;
      drag.active = true;
      const index = orderedDestinations.findIndex((item) => item.id === drag.id);
      navDragIndexRef.current = index;
      setNavDragIndex(index);
    }
    event.preventDefault();

    // 拖到列表上下边缘时自动滚动（导航比视口长才用得上）
    const nav = navRef.current;
    if (nav) {
      const rect = nav.getBoundingClientRect();
      const edge = 36;
      if (event.clientY < rect.top + edge) nav.scrollTop -= 14;
      else if (event.clientY > rect.bottom - edge) nav.scrollTop += 14;
    }

    const ids = orderedDestinations.map<string>((item) => item.id);
    const from = ids.indexOf(drag.id);
    if (from < 0) return;
    let to = ids.length - 1;
    for (let i = 0; i < ids.length; i += 1) {
      const element = navItemRefs.current.get(ids[i]);
      if (!element) continue;
      const box = element.getBoundingClientRect();
      if (event.clientY < box.top + box.height / 2) {
        to = i;
        break;
      }
    }
    if (to !== from) {
      reorderNav(from, to);
      navDragIndexRef.current = to;
      setNavDragIndex(to);
    }
  }

  function endNavPointerDrag(event: React.PointerEvent<HTMLButtonElement>) {
    const drag = navPointerDragRef.current;
    navPointerDragRef.current = null;
    navDragIndexRef.current = null;
    if (drag?.active) {
      // 拖动结束后的那次 click 不要再切页面
      suppressNavClickRef.current = true;
      setNavDragIndex(null);
      setNavDropIndex(null);
      try {
        event.currentTarget.releasePointerCapture?.(event.pointerId);
      } catch {
        // capture 已释放
      }
    }
  }

  // 打开帮助中心（F1 / 侧栏按钮 / 各页问号提示共用）。
  const openHelp = useCallback((topicId?: string) => {
    setActive("help");
    setHelpTopic(topicId);
  }, []);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "F1") {
        event.preventDefault();
        openHelp();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [openHelp]);

  // 右键搜索深链：?shell=<id> 启动时一次性捕获（replaceState 已清地址栏）。
  const shellActionIdRef = useRef<string | null | undefined>(undefined);

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const buckets = await api.getMailTodoBuckets();
        if (!active) return;
        setMailBadge(
          buckets.overdue.length + buckets.today.length + buckets.needs_review.length,
        );
      } catch {
        // 邮件服务不可用时不显示角标，不打扰其他页面。
        if (active) setMailBadge(0);
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 60_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [api]);

  // 局域网角标：20s 轮询一次，和邮件角标一样不打扰其他页面。
  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const status = await api.getLanStatus();
        if (active) setLanBadge(status.unread + status.waiting_confirm);
      } catch {
        if (active) setLanBadge(0);
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 20_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [api]);

  // 工作日志角标：今天的任务（非 done/cancelled，服务端 pending_worklogs）
  // + 今天未过点的定时提醒。必须用 api.getReminders?.() 的方法调用形式：
  // MkbClient.getReminders 依赖 this，摘出来调用会 TypeError，被 catch
  // 吞成角标 0（实测踩坑：测试 stub 是箭头函数不依赖 this，抓不到）。
  useEffect(() => {
    if (!api.getReminders) return;
    let active = true;
    const load = async () => {
      try {
        const list = await api.getReminders?.();
        if (!active || !list) return;
        const customReminders = list.items.filter(
          (item) => item.kind === "custom",
        ).length;
        setWorklogBadge((list.pending_worklogs ?? 0) + customReminders);
      } catch {
        // 聚合接口不可用时不显示角标，不打扰其他页面。
        if (active) setWorklogBadge(0);
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 60_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [api]);

  useEffect(() => {
    if (!api.pollSelectionSearch) return;
    let cancelled = false;
    const poll = async () => {
      try {
        const snapshot = await api.pollSelectionSearch!();
        if (cancelled) return;
        if (snapshot.seq_id !== lastSelectionSeqRef.current) {
          lastSelectionSeqRef.current = snapshot.seq_id;
          if (snapshot.seq_id > 0) {
            if (snapshot.status === "captured") {
              setSelectionNotice("");
              setSelectionQuery(snapshot.text || undefined);
              setActive("search");
            } else if (snapshot.status === "error") {
              setSelectionNotice(snapshot.message ?? "没有取到选中的文字，请重试。");
            }
          }
        }
        // 快捷键未生效（如被其他程序占用）：在不覆盖取词提示的前提下常驻提醒。
        setHotkeyNotice(
          snapshot.hotkey_registered || !snapshot.hotkey_error ? "" : snapshot.hotkey_error,
        );
      } catch {
        // 服务暂时不可用：静默，下个周期重试（心跳由服务端超时判定兜底）。
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 3_000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [api]);

  // 导航信号：宠物/托盘点击（/v1/window/open）时后端记下目标页；主窗口已
  // 开着时 mkb-open-window.ps1 只会聚焦旧窗口、丢弃 view，已开的窗口靠
  // 这里切页。chat/quick 是独立窗口专用视图，后端不会为它们发信号。
  // 独立窗口本身也不消费信号：聊天窗启动时 lastNavigationSeqRef=0，会把
  // 后端残留的旧信号（如上次点待办留下的 mail）当成新指令，setActive 把
  // chat 覆盖成主窗口壳——「点消息弹出的是主窗口」（2026-11-18 用户实测）。
  const initialViewRef = useRef<Destination | "quick" | "chat">(initialDestination());
  const lastNavigationSeqRef = useRef(
    initialViewRef.current === "chat" || initialViewRef.current === "quick" ? -1 : 0,
  );
  useEffect(() => {
    if (!api.pollWindowNavigation) return;
    if (lastNavigationSeqRef.current < 0) return; // 独立窗口（chat/quick）不消费
    let cancelled = false;
    const poll = async () => {
      try {
        const signal = await api.pollWindowNavigation!();
        if (cancelled) return;
        if (signal.seq_id > 0 && signal.seq_id !== lastNavigationSeqRef.current) {
          lastNavigationSeqRef.current = signal.seq_id;
          const view = signal.view;
          if (
            view === "home" ||
            view === "search" ||
            view === "mail" ||
            view === "lan" ||
            view === "settings" ||
            view === "worklog"
          ) {
            setActive(view);
          }
        }
      } catch {
        // 服务暂时不可用：静默，下个周期重试。
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), 3_000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [api]);

  // 右键搜索（功能 2）：?shell=<id> → 读动作 → pending 的 search 动作带出
  // 文件名查询词跳搜索页 → consume 防重复；已消费/失败静默（一次深链只跑一次）。
  useEffect(() => {
    if (!api.getShellAction) return;
    if (shellActionIdRef.current === undefined) {
      shellActionIdRef.current = captureShellActionId();
    }
    const actionId = shellActionIdRef.current;
    if (!actionId) return;
    let cancelled = false;
    const consume = async () => {
      try {
        const action = await api.getShellAction!(actionId);
        if (cancelled) return;
        if (action.status === "pending" && action.kind === "search" && action.query) {
          setSelectionNotice("");
          setSelectionQuery(action.query);
          setActive("search");
        }
        if (action.status === "pending") await api.consumeShellAction?.(actionId);
        shellActionIdRef.current = null;
      } catch {
        // 动作不存在（如重复消费、重装后库已清理）：静默，不打扰窗口打开。
        shellActionIdRef.current = null;
      }
    };
    void consume();
    return () => {
      cancelled = true;
    };
  }, [api]);

  const pickFiles =
    onPickFiles ??
    (isTauriEnvironment()
      ? async () => {
          const result = await open({ directory: false, multiple: true });
          return Array.isArray(result) ? result : result ? [result] : [];
        }
      : () => pickFilesInBrowser());
  const pickDirectory =
    onPickDirectory ??
    (isTauriEnvironment()
      ? async () => {
          const result = await open({ directory: true, multiple: false });
          return typeof result === "string" ? result : null;
        }
      : () => api.pickLocalFolder());
  // 拖拽上传仅在浏览器模式可用（Tauri 窗口内拿不到拖入文件的原始路径）。
  const uploadFiles = isTauriEnvironment()
    ? undefined
    : (files: File[]) => uploadFilesForImport(files, storedToken() ?? "");

  useEffect(() => {
    if (!startService) return;
    startService().then(() => setServiceState("本机服务已就绪")).catch(() => setServiceState("本机服务需要重试"));
  }, [startService]);

  async function prepareOnboardingImport(paths: string[], recursive: boolean): Promise<boolean> {
    if (paths.length === 0) return false;
    const existing = await api.listKnowledgeBases();
    const knowledgeBase = existing[0] ?? await api.createKnowledgeBase("我的资料", "spruce");
    await api.enqueueImport(knowledgeBase.id, paths, recursive);
    return true;
  }

  // 全局兜底：拖入文件时阻止浏览器默认的“打开文件”导航行为。
  // 上传导入由文件库页自行处理，这里只负责不让页面跳走。
  useEffect(() => {
    const hasFiles = (event: DragEvent) =>
      Array.from(event.dataTransfer?.types ?? []).includes("Files");
    const prevent = (event: DragEvent) => {
      if (hasFiles(event)) event.preventDefault();
    };
    document.addEventListener("dragover", prevent);
    document.addEventListener("drop", prevent);
    return () => {
      document.removeEventListener("dragover", prevent);
      document.removeEventListener("drop", prevent);
    };
  }, []);

  // 后台任务通知：每 5 秒拉一次时间线，把新出现的终态事件变成系统通知 + 应用内提示。
  // 已提醒的 id 存在 localStorage，关窗/重启后只补真正没看过的；首次运行只建基线。
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let seenIds = loadSeenNotifications();
    const tick = async () => {
      let feed: NotificationFeed | null = null;
      try {
        feed = await api.getTaskNotifications(20);
      } catch {
        // 服务暂时不可用：下一轮再试，不打扰用户。
      }
      if (!active) return;
      if (feed) {
        if (seenIds === null) {
          seenIds = new Set(feed.items.map((item) => item.id));
          saveSeenNotifications(seenIds);
        } else {
          const fresh = feed.items.filter((item) => !seenIds!.has(item.id));
          if (fresh.length > 0) {
            for (const item of fresh) seenIds!.add(item.id);
            saveSeenNotifications(seenIds);
            setTaskToasts((current) => [...fresh, ...current].slice(0, 3));
            for (const item of fresh.slice(0, 3)) {
              void notifyUser(item.title, item.message);
            }
          }
        }
      }
      if (active) timer = setTimeout(() => void tick(), 5_000);
    };
    void tick();
    return () => {
      active = false;
      if (timer) clearTimeout(timer);
    };
  }, [api]);

  // 快速搜索小窗（Alt+Q / 托盘唤起）：独立无边框视图，不渲染应用壳。
  // 独立聊天窗口同理：新机引导未完成时也要能直接打开（数据目录全新、
  // localStorage 为空，聊天窗不该被引导页挡住）。
  if (!onboardingComplete && active !== "quick" && active !== "chat") {
    return (
      <HelpProvider value={{ openHelp }}>
        <OnboardingPage
          getModelCatalog={() => api.getModelCatalog()}
          onComplete={async (mode) => {
            const installation = await api.getModelInstallation();
            if (installation.status === "NOT_INSTALLED") {
              await api.startModelInstallation(mode.toUpperCase() as "FAST" | "BALANCED" | "QUALITY");
            }
            setOnboardingComplete(true);
          }}
          onPickDirectory={async () => {
            const path = await pickDirectory();
            return path ? prepareOnboardingImport([path], true) : false;
          }}
          onPickFiles={async () => prepareOnboardingImport(await pickFiles(), false)}
        />
      </HelpProvider>
    );
  }

  // 快速搜索小窗（Alt+Q / 托盘唤起）：独立无边框视图，不渲染应用壳
  if (active === "quick") {
    return <QuickSearchPage api={api} />;
  }

  // 独立聊天窗口：不渲染侧栏与应用壳，整个视口就是聊天界面。
  if (active === "chat") {
    return (
      <LanChatWindow
        api={api}
        onOpenWindow={openAppWindow}
        onPickFiles={pickFiles}
        onReveal={(path) => void api.revealInExplorer(path)}
      />
    );
  }

  return (
    <HelpProvider value={{ openHelp }}>
      <div className="app-shell">
        <aside className="sidebar">
          <div className="brand" aria-label="MKB 本地AI文件助手">
            <BrandMark api={api} />
            <span className="brand-text">
              <span className="brand-name">MKB</span>
              <span className="brand-subtitle">本地AI文件助手</span>
            </span>
          </div>
          <nav aria-label="主导航" className="primary-navigation" ref={navRef}>
            {orderedDestinations.map(({ id, label, icon: Icon, tile }, index) => (
              <button
                className={`navigation-item${
                  navDragIndex === index ? " nav-dragging" : ""
                }`}
                data-active={id === active}
                key={id}
                ref={(element) => {
                  if (element) navItemRefs.current.set(id, element);
                  else navItemRefs.current.delete(id);
                }}
                onPointerCancel={endNavPointerDrag}
                onPointerDown={(event) => onNavPointerDown(event, id)}
                onPointerMove={onNavPointerMove}
                onPointerUp={endNavPointerDrag}
                onClick={() => {
                  if (suppressNavClickRef.current) {
                    suppressNavClickRef.current = false;
                    return;
                  }
                  if (id === "ask") setRequestedConversationId(undefined);
                  setActive(id);
                }}
                type="button"
              >
                <span aria-hidden="true" className="nav-tile" style={{ background: tile }}>
                  <Icon size={16} strokeWidth={2.1} />
                </span>
                <span>{label}</span>
                {id === "mail" && mailBadge > 0 && (
                  <span aria-label={`${mailBadge} 项待办`} className="nav-badge">
                    {mailBadge > 99 ? "99+" : mailBadge}
                  </span>
                )}
                {id === "lan" && lanBadge > 0 && (
                  <span aria-label={`${lanBadge} 条局域网消息`} className="nav-badge">
                    {lanBadge > 99 ? "99+" : lanBadge}
                  </span>
                )}
                {id === "worklog" && worklogBadge > 0 && (
                  <span aria-label={`${worklogBadge} 项工作待办与提醒`} className="nav-badge">
                    {worklogBadge > 99 ? "99+" : worklogBadge}
                  </span>
                )}
              </button>
            ))}
          </nav>
          {/* 试用/升级提示固定在导航滚动区外面：导航滚到底也一直能看到。 */}
          {license && !license.paid && (
            <button
              className="license-chip"
              data-edition={license.edition}
              onClick={() => setActive("settings")}
              type="button"
            >
              <KeyRound aria-hidden="true" size={14} />
              <span>
                {license.edition === "trial"
                  ? `试用还剩 ${license.trial_days_left ?? 0} 天`
                  : "免费版 · 升级专业版"}
              </span>
            </button>
          )}
          {/* 帮助与设置固定沉底、同一行（帮助在左、设置在右）：不参与拖拽排序，也不写入导航顺序。 */}
          <div className="sidebar-footer">
            <button
              className="navigation-item"
              data-active={active === "help"}
              onClick={() => openHelp()}
              type="button"
            >
              <span aria-hidden="true" className="nav-tile nav-tile-muted">
                <CircleHelp size={16} strokeWidth={2.1} />
              </span>
              <span>帮助</span>
            </button>
            <button
              className="navigation-item"
              data-active={active === "settings"}
              onClick={() => setActive("settings")}
              type="button"
            >
              <span aria-hidden="true" className="nav-tile nav-tile-muted">
                <Settings size={16} strokeWidth={2.1} />
              </span>
              <span>设置</span>
            </button>
          </div>
        </aside>
        <main className="workspace" ref={workspaceRef}>
          {active === "home" ? <TodayPage api={api} onNavigate={(destination) => setActive(destination)} /> : active === "meetings" ? (hasFeature("meetings") ? <MeetingsPage api={api} /> : <LicenseGate feature="meetings" onOpenSettings={() => setActive("settings")} />) : active === "tools" ? <FileToolsPage api={api} onPickFiles={pickFiles} /> : active === "search" ? <SearchPage api={api} initialQuery={selectionQuery} notice={selectionNotice || hotkeyNotice} onInitialQueryConsumed={() => setSelectionQuery(undefined)} /> : active === "briefing" ? (hasFeature("briefing") ? <BriefingPage api={api} /> : <LicenseGate feature="briefing" onOpenSettings={() => setActive("settings")} />) : active === "extract" ? <TextExtractPage api={api} onPickFiles={pickFiles} /> : active === "ask" ? <AskPage api={api} openConversationId={requestedConversationId} /> : active === "libraries" ? <LibraryPage api={api} onOpenTasks={() => setActive("tasks")} onPickDirectory={pickDirectory} onPickFiles={pickFiles} onUploadFiles={uploadFiles} openScanSignal={scanOpenSignal} /> : active === "compare" ? <ComparePage api={api} /> : active === "excel" ? <ExcelQueryPage api={api} /> : active === "duplicates" ? <DuplicatesPage api={api} /> : active === "mail" ? (hasFeature("mail") ? <MailPage api={api} onPickDirectory={pickDirectory} /> : <LicenseGate feature="mail" onOpenSettings={() => setActive("settings")} />) : active === "lan" ? (hasFeature("lan") ? <LanPage api={api} initialMessageId={lanMessageId} onOpenChat={() => openAppWindow("chat")} onPickFiles={pickFiles} onPickFolder={pickDirectory} onReveal={(path) => void api.revealInExplorer(path)} /> : <LicenseGate feature="lan" onOpenSettings={() => setActive("settings")} />) : active === "favorites" ? <FavoritesPage api={api} onOpenAnswer={(id) => { setRequestedConversationId(id); setActive("ask"); }} /> : active === "vault" ? <VaultPage api={api} /> : active === "tasks" ? <TaskCenterPage api={api} /> : active === "worklog" ? <WorkLogPage api={api} reminderApi={api} /> : active === "settings" ? <SettingsPage api={api} cloudApi={api} storageApi={api} hotkeyApi={api} petApi={api} shellApi={api} licenseApi={api} onLicenseChange={setLicense} onPickFolder={pickDirectory} serviceState={serviceState} /> : active === "help" ? <HelpCenterPage initialTopic={helpTopic} /> : <>
            <header className="workspace-header">
              <div><p className="eyebrow">本地AI文件助手</p><h1>{destinations.find((item) => item.id === active)?.label}</h1></div>
              <span className="status-pill">{serviceState}</span>
            </header>
            <section className="empty-card" aria-labelledby="welcome-title"><Search aria-hidden="true" size={24} /><h2 id="welcome-title">功能正在接入本机服务</h2><p>已保留清晰入口，将在后续开发批次完成。</p></section>
          </>}
        </main>
        {taskToasts.length > 0 && <div aria-label="后台任务通知" className="task-toast-stack">
          {taskToasts.map((toast) => (
            <TaskToast
              key={toast.id}
              notification={toast}
              onDismiss={() => dismissTaskToast(toast.id)}
              onOpen={openTaskToast}
            />
          ))}
        </div>}
      </div>
    </HelpProvider>
  );
}
