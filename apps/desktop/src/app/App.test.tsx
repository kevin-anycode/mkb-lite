import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { act } from "react";
import { vi } from "vitest";

import type { SelectionSearchPoll } from "../api/types";
import { App, initialDestination } from "./App";

const lanStatus = {
  licensed: true, edition: "pro", enabled: true, running: true,
  device_id: "d".repeat(32), display_name: "测试机 (192.168.1.10)", ip: "192.168.1.10",
  port: 7491, group_id: "lan:192.168.1.0/24", group_label: "192.168.1.0/24 办公群",
  online: 0, unread: 0, waiting_confirm: 0, firewall: "unknown" as const,
  muted_until: null, visible: true, last_error: null,
};
const lanSettings = {
  enabled: true, display_name: "", visible: true, muted_until: null,
  auto_accept_high_risk: false, receive_dir: "", listen_port: 7491,
  danmaku_enabled: true,
  danmaku_font_scale: 1,
  danmaku_theme: "dark" as const,
  avatar: "",
  avatar_version: 0,
};
const lanMessage = {
  id: "m1", conversation_id: "lan", group_id: "lan:192.168.1.0/24",
  sender_id: "d".repeat(32), sender_name: "我", direction: "out" as const, seq: 1,
  kind: "text" as const, body: "hi", attachment_id: null, status: "sent" as const,
  created_at: "2026-11-04T10:00:00Z", read_at: null,
};
const lanTransfer = {
  id: "tr", peer_id: "p".repeat(32), peer_name: "对方", direction: "out" as const,
  status: "transferring" as const, items: [{ kind: "file" as const, name: "a.txt", size: 10, sha256: null, rel_path: null }],
  total_bytes: 10, done_bytes: 5, save_dir: null, error_code: null,
  created_at: "2026-11-04T10:00:00Z", updated_at: "2026-11-04T10:00:00Z",
};

const api = {
  listKnowledgeBases: async () => [],
  listDocuments: async () => ({ items: [], total: 0, page: 1, page_size: 20 }),
  createKnowledgeBase: async (name: string, color: string) => ({ id: "kb", name, color, created_at: "now", document_count: 0 }),
  renameKnowledgeBase: async (id: string, name: string) => ({ id, name, color: "spruce", created_at: "now", document_count: 0 }),
  deleteKnowledgeBase: async () => undefined,
  enqueueImport: async () => ({ id: "job", knowledge_base_id: "kb", status: "PENDING" as const, total_items: 0, succeeded_items: 0, failed_items: 0 }),
  getDocumentContent: async () => ({ document_id: "d", filename: "x", media_type: "text/plain", size_bytes: 0, chunks: [] }),
  deleteDocument: async () => undefined,
  revealInExplorer: async () => undefined,
  openSourceFile: async () => undefined,
  listScanRoots: async () => ({ items: [], drives: [] }),
  getCloudModelPresets: async () => [],
  getCloudModel: async () => ({ configured: false, provider: 'deepseek', base_url: '', model: '', enabled: false, has_key: false, key_preview: '' }),
  updateCloudModel: async () => ({ configured: false, provider: 'deepseek', base_url: '', model: '', enabled: false, has_key: false, key_preview: '' }),
  clearCloudModel: async () => undefined,
  testCloudModel: async () => ({ ok: true, latency_ms: 100, sample: 'ok' }),
  getStorage: async () => ({ uploads_root: 'C:/mock/uploads', default_root: 'C:/mock/uploads', is_default: true, file_count: 0, total_bytes: 0 }),
  changeStorage: async (path: string) => ({ uploads_root: path, default_root: 'C:/mock/uploads', is_default: false, file_count: 0, total_bytes: 0, moved: 0, skipped_missing: 0 }),
  listCloudModels: async () => [],
  scanDocuments: async () => ({ roots: [], items: [] }),
  listJobs: async () => ({ items: [], total: 0, page: 1, page_size: 20 }),
  cancelJob: async () => ({ id: "job", knowledge_base_id: "kb", status: "CANCELLED" as const, total_items: 0, succeeded_items: 0, failed_items: 0 }),
  search: async () => ({ items: [], total: 0, page: 1, page_size: 20, semantic_available: false }),
  ask: async () => ({ conversation_id: "c", answer: "", status: "REFUSED" as const, citations: [] }),
  listConversations: async () => ({ items: [], total: 0 }),
  getConversation: async () => [],
  deleteConversation: async () => undefined,
  listFavorites: async () => ({ items: [], total: 0, page: 1, page_size: 20 }),
  removeFavorite: async () => undefined,
  listImportRoots: async () => [],
  removeImportRoot: async () => undefined,
  getSource: async () => ({ document_id: "d", chunk_id: "c", filename: "x", media_type: "text/plain", text: "", locators: [] }),
  getSourcePath: async () => "C:\\x.txt",
  getModelCatalog: async () => ({ profiles: [], recommendation_reason: "", install_allowed: false, free_disk_bytes: 0 }),
  getModelInstallation: async () => ({ status: "NOT_INSTALLED" as const, profile: null, bytes_downloaded: 0, bytes_total: 0, component_label: null, error_code: null, error_message: null, ai_available: false, models: [] }),
  startModelInstallation: async () => api.getModelInstallation(),
  pauseModelInstallation: async () => api.getModelInstallation(),
  resumeModelInstallation: async () => api.getModelInstallation(),
  retryModelInstallation: async () => api.getModelInstallation(),
  listMailAccounts: async () => [],
  connectMailDirectory: async () => ({ id: "acc", kind: "eml" as const, display_name: "本地邮件", address: null, server_host: null, server_port: null, created_at: "now", last_sync_at: null, last_sync_error: null }),
  connectMailImap: async () => ({ id: "acc", kind: "imap" as const, display_name: "邮箱", address: "a@b.c", server_host: "imap.b.c", server_port: 993, created_at: "now", last_sync_at: null, last_sync_error: null }),
  removeMailAccount: async () => undefined,
  syncMailAccount: async () => ({ account_id: "acc", created: 0, updated: 0, unchanged: 0, failed: 0 }),
  listMailMessages: async () => ({ items: [], total: 0, page: 1, page_size: 30 }),
  getMailMessage: async () => ({ message: { id: "m", account_id: "acc", thread_key: "t", subject: "", sender_address: "", sender_display: "", sent_at: null, paragraphs: [], analysis_status: "ANALYZED" as const }, analysis: null }),
  getMailTodoBuckets: async () => ({ overdue: [], today: [], next7: [], waiting: [], needs_review: [], done: [] }),
  getReminders: async () => ({ items: [], count: 0 }),
  actMailTodo: async () => ({ id: "todo", account_id: "acc", thread_key: "t", message_id: "m", title: "x", owner: "me" as const, due_at: null, priority: "normal" as const, confidence: 0.9, evidence_ids: [], status: "CONFIRMED" as const, created_at: "now", updated_at: "now", completed_at: null, reminder_at: null }),
  getMailOverview: async () => ({ accounts: 0, messages: 0, pending_analysis: 0, needs_review: 0, overdue: 0, today: 0, next7: 0, waiting: 0 }),
  getLatestMailDigest: async () => null,
  getLanStatus: async () => lanStatus,
  getLanSettings: async () => ({ settings: lanSettings, status: lanStatus }),
  updateLanSettings: async () => ({ settings: lanSettings, status: lanStatus }),
  listLanPeers: async () => [],
  blockLanPeer: async () => undefined,
  listLanConversations: async () => [],
  listLanMessages: async () => ({ items: [], total: 0, unread: 0 }),
  sendLanMessage: async () => lanMessage,
  markLanRead: async () => 0,
  listLanTransfers: async () => [],
  confirmLanTransfer: async () => ({ transfer_id: "tr" }),
  declineLanTransfer: async () => ({ transfer_id: "tr" }),
  cancelLanTransfer: async () => ({ transfer_id: "tr" }),
  sendLanPaths: async () => lanTransfer,
  getLanDiagnostics: async () => ({
    local_ip: "192.168.1.10", group_id: "lan:192.168.1.0/24", group_label: "192.168.1.0/24 办公群",
    port: 7491, fingerprint: "f".repeat(64), device_id: "d".repeat(32), interfaces: [],
    discovery: null, server_error: null, firewall: "unknown" as const,
  }),
  repairLanFirewall: async () => ({
    state: "rule_present" as const, needs_admin: false, commands: [], error: null,
  }),
  runLanNetworkCheck: async () => ({ ok: true, checks: [] }),
  restartLan: async () => lanStatus,
  pickLocalFolder: async () => null,
  generateMailDigest: async () => ({ week_start: "2026-09-14", week_end: "2026-09-20", stats: { total: 0, action_required: 0, completed: 0, overdue: 0, waiting: 0 }, total_delta: 0, threads: [], model_available: false, action_todo_ids: [], action_message_ids: [] }),
  listWorklogs: async () => ({ date: "2026-10-08", items: [] }),
  createWorklog: async () => ({ id: "wl-1", entry_date: "2026-10-08", title: "x", hours: 0, start_time: null, end_time: null, status: "done" as const, attachments: [], created_at: "2026-10-08T10:00:00Z", updated_at: "2026-10-08T10:00:00Z" }),
  updateWorklog: async () => ({ id: "wl-1", entry_date: "2026-10-08", title: "x", hours: 0, start_time: null, end_time: null, status: "done" as const, attachments: [], created_at: "2026-10-08T10:00:00Z", updated_at: "2026-10-08T10:00:00Z" }),
  deleteWorklog: async () => undefined,
  uploadWorklogAttachments: async () => ({ attachments: [] }),
  openWorklogAttachment: async () => undefined,
  getWorklogWeeklyReport: async () => ({ week_start: "2026-10-05", week_end: "2026-10-08", total_hours: 0, done_count: 0, planned_count: 0, days: [], status_counts: {}, avg_hours: 0, overview: "", highlights: [], suggestions: [], model_available: false }),
  listWorklogsMonth: async () => ({ month: "2026-10", items: [] }),
  createBriefingTopic: async (question: string) => ({
    id: "t1", question, keywords: [question], feed_urls: [], enabled: true,
    last_run_at: null, last_status: "idle", phase: "idle", phase_error: "", created_at: "",
  }),
  listBriefingTopics: async () => ({ items: [] }),
  updateBriefingTopic: async () => {
    throw new Error("not implemented");
  },
  deleteBriefingTopic: async () => undefined,
  runBriefingTopic: async () => ({ phase: "idle" }),
  getBriefingTopicStatus: async () => ({ phase: "idle", error: "" }),
  listBriefingReports: async () => ({ items: [], total: 0, page: 1, page_size: 20 }),
  getBriefingToday: async () => ({ items: [] }),
  submitTextExtract: async () => ({ items: [] }),
  listTextExtracts: async () => ({ items: [] }),
  cancelTextExtract: async () => {
    throw new Error("not implemented");
  },
  deleteTextExtract: async () => undefined,
  textExtractExportUrl: () => "http://127.0.0.1:7490/v1/extract/export",
  exportWorklogReport: async () => undefined,
  compareByPaths: async () => {
    throw new Error("not used");
  },
  compareByFiles: async () => {
    throw new Error("not used");
  },
  listCompareHistory: async () => ({ items: [], total: 0, page: 1, page_size: 20 }),
  getCompareResult: async () => {
    throw new Error("not used");
  },
  excelQuery: async () => {
    throw new Error("not used");
  },
  listExcelQueryHistory: async () => ({ items: [], total: 0, page: 1, page_size: 20 }),
  startDuplicateScan: async () => {
    throw new Error("not used");
  },
  getDuplicateScan: async () => ({
    run_id: null,
    state: "IDLE" as const,
    phase: "done" as const,
    roots: [],
    total_files: 0,
    processed_files: 0,
    skipped_files: 0,
    group_count: 0,
    started_at: null,
    finished_at: null,
    error: null,
  }),
  startDocumentScan: async () => {
    throw new Error("not used");
  },
  getDocumentScan: async () => ({
    run_id: null,
    state: "IDLE" as const,
    roots: [],
    scanned_files: 0,
    kept_files: 0,
    started_at: null,
    finished_at: null,
    error: null,
    result: null,
  }),
  cancelDocumentScan: async () => {
    throw new Error("not used");
  },
  getTaskNotifications: async () => ({
    items: [],
    generated_at: "2026-10-23T00:00:00Z",
  }),
  pauseDuplicateScan: async () => {
    throw new Error("not used");
  },
  resumeDuplicateScan: async () => {
    throw new Error("not used");
  },
  cancelDuplicateScan: async () => {
    throw new Error("not used");
  },
  listDuplicateGroups: async () => ({
    run_id: null,
    run_state: "IDLE" as const,
    items: [],
    total: 0,
    page: 1,
    page_size: 20,
  }),
  openLocalFile: async () => undefined,
};

describe("App", () => {
  beforeEach(() => {
    localStorage.setItem("mkb.onboarding.complete", "true");
    // 通知去重状态按用例隔离：默认没有基线，首个时间线只记录不弹。
    localStorage.removeItem("mkb.notifications.seen.v1");
  });

  it("submits selected onboarding files to a real knowledge base", async () => {
    localStorage.removeItem("mkb.onboarding.complete");
    const user = userEvent.setup();
    const createKnowledgeBase = vi.fn(api.createKnowledgeBase);
    const enqueueImport = vi.fn(api.enqueueImport);
    render(<App api={{ ...api, createKnowledgeBase, enqueueImport }} onPickFiles={async () => ["C:/docs/contract.txt"]} onPickDirectory={async () => null} />);
    await user.click(screen.getByRole("button", { name: "继续" }));
    await user.click(screen.getByRole("button", { name: /^选择文件支持/ }));
    await waitFor(() => expect(enqueueImport).toHaveBeenCalledWith("kb", ["C:/docs/contract.txt"], false));
    expect(createKnowledgeBase).toHaveBeenCalledWith("我的资料", "spruce");
    expect(screen.getByRole("heading", { name: "资料已准备好" })).toBeInTheDocument();
  });

  it("starts the chosen available local model when onboarding finishes", async () => {
    localStorage.removeItem("mkb.onboarding.complete");
    const user = userEvent.setup();
    const startModelInstallation = vi.fn(api.startModelInstallation);
    render(<App api={{ ...api, startModelInstallation }} onPickFiles={async () => []} onPickDirectory={async () => null} />);
    await user.click(screen.getByRole("button", { name: "继续" }));
    await user.click(screen.getByRole("button", { name: "稍后再导入" }));
    await user.click(screen.getByRole("button", { name: "开始使用" }));
    await waitFor(() => expect(startModelInstallation).toHaveBeenCalledWith("BALANCED"));
    expect(localStorage.getItem("mkb.onboarding.complete")).toBe("true");
  });

  it("exposes the primary destinations as navigation", () => {
    render(<App api={api} onPickDirectory={async () => null} onPickFiles={async () => []} />);

    const navigation = screen.getByRole("navigation", { name: "主导航" });
    for (const label of [
      "今日总览",
      "搜索",
      "AI 问答",
      "文件库",
      "邮件",
      "会议纪要",
      "文件工具箱",
      "收藏",
      "任务",
    ]) {
      expect(navigation).toHaveTextContent(label);
    }
    // 设置不在可拖拽的主导航里：与帮助一起沉底
    expect(navigation).not.toHaveTextContent("设置");
  });

  it("inserts destinations added by an upgrade beside their default neighbors", () => {
    // v1 曾把今日总览/会议纪要/文件工具箱追加到底部；升级后要挪回可见位置。
    localStorage.removeItem("mkb.nav.order");
    localStorage.removeItem("mkb.nav.order.version");
    localStorage.setItem(
      "mkb.nav.order",
      JSON.stringify([
        "search", "ask", "worklog", "libraries", "compare", "excel",
        "duplicates", "mail", "favorites", "tasks", "briefing", "vault", "extract",
        "home", "meetings", "tools",
      ]),
    );
    render(<App api={api} onPickDirectory={async () => null} onPickFiles={async () => []} />);

    const labels = within(screen.getByRole("navigation", { name: "主导航" }))
      .getAllByRole("button")
      .map((button) => button.textContent ?? "");
    expect(labels.indexOf("今日总览")).toBe(0);
    expect(labels.indexOf("会议纪要")).toBeGreaterThan(labels.indexOf("邮件"));
    expect(labels.indexOf("文件工具箱")).toBeGreaterThan(labels.indexOf("会议纪要"));
    expect(labels.indexOf("文件工具箱")).toBeLessThan(labels.indexOf("收藏"));
    expect(localStorage.getItem("mkb.nav.order.version")).toBe("2");
  });

  it("pins help and settings to the sidebar bottom with settings after help", () => {
    render(<App api={api} onPickDirectory={async () => null} onPickFiles={async () => []} />);

    const helpButton = screen.getByRole("button", { name: "帮助" });
    const settingsButton = screen.getByRole("button", { name: "设置" });
    expect(helpButton).toHaveClass("navigation-item");
    expect(settingsButton).toBeInTheDocument();
    // 设置排在帮助后面：同一个沉底容器里的相邻兄弟
    expect(helpButton.nextElementSibling).toBe(settingsButton);
    expect(helpButton.closest(".sidebar-footer")).toContainElement(settingsButton);
  });

  it("opens the library and task workspaces from navigation", async () => {
    const user = userEvent.setup();
    render(<App api={api} onPickDirectory={async () => null} onPickFiles={async () => []} />);

    await user.click(screen.getByRole("button", { name: "文件库" }));
    expect(screen.getByRole("heading", { name: "文件库", level: 1 })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "任务" }));
    expect(screen.getByRole("heading", { name: "任务中心", level: 1 })).toBeInTheDocument();
  });

  it("shows today's pending worklogs and custom reminders as the worklog nav badge", async () => {
    // 回归：工作日志角标口径是「今天」+「除了完成和取消的都算」——
    // 服务端 pending_worklogs 是今天非 done/cancelled 的任务数（历史
    // 日期的遗留未完成不算，实测全量口径把预期 2 显示成了 7），加上
    // 今天未过点的定时提醒。邮件待办不计入：它有自己的入口角标。
    const apiWithReminders = {
      ...api,
      getReminders: async () => ({
        items: [
          { id: "c1", kind: "custom" as const, kind_label: "自定义", title: "15:00 开会", detail: "定时提醒", time: "15:00", view: "settings" as const },
          { id: "m1", kind: "mail" as const, kind_label: "邮件待办", title: "回复报价", detail: "待处理", time: "11:00", view: "mail" as const },
        ],
        count: 2,
        // 服务端今天口径：1 条进行中的任务。
        pending_worklogs: 1,
      }),
    };
    render(<App api={apiWithReminders} onPickDirectory={async () => null} onPickFiles={async () => []} />);

    const badge = await screen.findByRole("button", { name: /工作日志/ });
    await waitFor(() =>
      expect(badge).toHaveTextContent("2"),
    );
    expect(badge.querySelector(".nav-badge")).not.toBeNull();
  });

  it("opens Today, Search and Ask as peer workspaces", async () => {
    const user = userEvent.setup();
    render(<App api={api} onPickDirectory={async () => null} onPickFiles={async () => []} />);
    expect(screen.getByRole("heading", { name: "今日总览", level: 1 })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "搜索" }));
    expect(screen.getByRole("heading", { name: "搜索", level: 1 })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "AI 问答" }));
    expect(screen.getByRole("heading", { name: "AI 问答", level: 1 })).toBeInTheDocument();
  });

  it("opens the appearance and privacy settings workspace", async () => {
    const user = userEvent.setup();
    render(<App api={api} onPickDirectory={async () => null} onPickFiles={async () => []} />);
    await user.click(screen.getByRole("button", { name: "设置" }));
    expect(screen.getByRole("heading", { name: "设置", level: 1 })).toBeInTheDocument();
    expect(screen.getByText("本地隐私")).toBeInTheDocument();
  });

  it("notifies when a background document scan finishes and opens results", async () => {
    const user = userEvent.setup();
    // 假设备案里已经有过基线，这样时间线里的新事件才会提醒。
    localStorage.setItem("mkb.notifications.seen.v1", "[]");
    const notification = {
      id: "document_scan:run-1",
      kind: "document_scan" as const,
      level: "success" as const,
      title: "本机文档扫描完成",
      message: "找到 3 个可导入的文档，可以挑选后导入文件库。",
      created_at: "2026-10-23T10:00:00Z",
      target: "libraries" as const,
      ref_id: "run-1",
    };
    const getTaskNotifications = vi.fn(async () => ({
      items: [notification],
      generated_at: "2026-10-23T10:00:01Z",
    }));
    const library = {
      id: "kb",
      name: "我的资料",
      color: "spruce",
      created_at: "now",
      document_count: 0,
    };
    render(
      <App
        api={{
          ...api,
          getTaskNotifications,
          listKnowledgeBases: async () => [library],
        }}
        onPickDirectory={async () => null}
        onPickFiles={async () => []}
      />,
    );

    expect(
      await screen.findByText("本机文档扫描完成", {}, { timeout: 5_000 }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "查看" }));

    // 「查看」直接切到文件库并打开扫描弹窗，展示后台扫描的结果。
    expect(
      await screen.findByRole("dialog", { name: "扫描本机文档" }),
    ).toBeInTheDocument();
  });

  it("shows an import notification and opens the task center", async () => {
    const user = userEvent.setup();
    localStorage.setItem("mkb.notifications.seen.v1", "[]");
    const notification = {
      id: "import:job-1",
      kind: "import" as const,
      level: "warning" as const,
      title: "文件导入完成，部分失败",
      message: "「工作资料」成功 3 个，失败 1 个。",
      created_at: "2026-10-23T10:00:00Z",
      target: "tasks" as const,
      ref_id: "job-1",
    };
    render(
      <App
        api={{
          ...api,
          getTaskNotifications: async () => ({
            items: [notification],
            generated_at: "2026-10-23T10:00:01Z",
          }),
        }}
        onPickDirectory={async () => null}
        onPickFiles={async () => []}
      />,
    );

    expect(
      await screen.findByText("文件导入完成，部分失败", {}, { timeout: 5_000 }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "查看" }));
    expect(
      screen.getByRole("heading", { name: "任务中心", level: 1 }),
    ).toBeInTheDocument();
  });

  it("jumps to search exactly once for each new selection-search seq_id", async () => {
    vi.useFakeTimers();
    try {
      let snapshot: SelectionSearchPoll = {
        seq_id: 0,
        status: "none",
        text: "",
        error_code: null,
        message: null,
        captured_at: null,
        hotkey_registered: true,
        hotkey_conflict: false,
        hotkey_error: null,
      };
      const pollSelectionSearch = vi.fn(async () => snapshot);
      const search = vi.fn(api.search);
      render(
        <App
          api={{
            ...api,
            // 至少一个文件库：划词结果要有可搜范围才会真正执行查询
            listKnowledgeBases: async () => [
              { id: "kb-1", name: "工作", color: "blue", created_at: "now", document_count: 1 },
            ],
            pollSelectionSearch,
            search,
          }}
          onPickDirectory={async () => null}
          onPickFiles={async () => []}
        />,
      );
      await act(async () => {
        await vi.advanceTimersByTimeAsync(0);
      });
      expect(search).not.toHaveBeenCalled();

      // 划词取词成功：新 seq_id 恰触发一次搜索
      snapshot = { ...snapshot, seq_id: 7, status: "captured", text: "付款期限三十天" };
      await act(async () => {
        await vi.advanceTimersByTimeAsync(3_000);
      });
      expect(search).toHaveBeenCalledTimes(1);
      expect(search).toHaveBeenCalledWith(
        expect.objectContaining({ query: "付款期限三十天" }),
      );

      // 同 seq_id 不重复触发
      await act(async () => {
        await vi.advanceTimersByTimeAsync(3_000);
      });
      expect(search).toHaveBeenCalledTimes(1);

      // 取词失败：不再触发搜索，但降级提示必须可见（不允许无反应）
      snapshot = {
        ...snapshot,
        seq_id: 8,
        status: "error",
        text: "",
        message: "没有取到选中的文字：当前应用没有响应复制操作。",
      };
      await act(async () => {
        await vi.advanceTimersByTimeAsync(3_000);
      });
      expect(search).toHaveBeenCalledTimes(1);
      // findByText 内部的 waitFor 轮询依赖真实定时器，先恢复再断言 UI
      vi.useRealTimers();
      expect(
        await screen.findByText("没有取到选中的文字：当前应用没有响应复制操作。"),
      ).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });

  it("consumes a pending shell deep-link action and auto-searches the file name once", async () => {
    window.history.replaceState({}, "", "/?token=secret&shell=act-1");
    const pendingAction = {
      id: "act-1",
      kind: "search" as const,
      status: "pending" as const,
      job_id: null,
      query: "季度报告",
      paths: ["C:/docs/季度报告.pdf"],
    };
    const getShellAction = vi.fn(async () => pendingAction);
    const consumeShellAction = vi.fn(async () => ({ ...pendingAction, status: "consumed" as const }));
    const search = vi.fn(api.search);
    render(
      <App
        api={{
          ...api,
          listKnowledgeBases: async () => [
            { id: "kb-1", name: "工作", color: "blue", created_at: "now", document_count: 1 },
          ],
          getShellAction,
          consumeShellAction,
          search,
        }}
        onPickDirectory={async () => null}
        onPickFiles={async () => []}
      />,
    );

    await waitFor(() => expect(getShellAction).toHaveBeenCalledWith("act-1"));
    await waitFor(() => expect(consumeShellAction).toHaveBeenCalledWith("act-1"));
    await waitFor(() =>
      expect(search).toHaveBeenCalledWith(expect.objectContaining({ query: "季度报告" })),
    );
    // 深链参数已从地址栏清除（refresh 不会重复触发），token 参数保留。
    expect(window.location.search).toBe("?token=secret");
  });

  it("ignores an already consumed shell action without touching search", async () => {
    window.history.replaceState({}, "", "/?shell=act-2");
    const search = vi.fn(api.search);
    render(
      <App
        api={{
          ...api,
          listKnowledgeBases: async () => [
            { id: "kb-1", name: "工作", color: "blue", created_at: "now", document_count: 1 },
          ],
          getShellAction: async () => ({
            id: "act-2",
            kind: "search",
            status: "consumed",
            job_id: null,
            query: "季度报告",
            paths: ["C:/docs/季度报告.pdf"],
          }),
          consumeShellAction: async () => {
            throw new Error("should not consume twice");
          },
          search,
        }}
        onPickDirectory={async () => null}
        onPickFiles={async () => []}
      />,
    );

    await waitFor(() => expect(window.location.search).toBe(""));
    expect(search).not.toHaveBeenCalled();
  });
});

describe("initialDestination", () => {
  afterEach(() => window.history.replaceState({}, "", "/"));

  it("maps tray deep links onto their workspaces", () => {
    // 托盘「设置」「快速搜索」等菜单靠 ?view= 直接落到对应页面。
    const cases: Array<[string | null, string]> = [
      ["quick", "quick"],
      ["search", "search"],
      ["mail", "mail"],
      ["settings", "settings"],
      [null, "home"],
    ];
    for (const [view, expected] of cases) {
      window.history.replaceState({}, "", view ? `/?view=${view}` : "/");
      expect(initialDestination()).toBe(expected);
    }
  });
});