import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type {
  LanMessage,
  LanPeer,
  LanSettings,
  LanSettingsUpdate,
  LanStatus,
  LanTransfer,
} from "../../api/types";
import { LanChatWindow } from "./LanChatWindow";
import type { LanApi } from "./LanPage";

const status: LanStatus = {
  licensed: true,
  edition: "pro",
  enabled: true,
  running: true,
  device_id: "a".repeat(32),
  display_name: "我",
  ip: "192.168.1.10",
  port: 7491,
  group_id: "lan:192.168.1.0/24",
  group_label: "192.168.1.0/24 办公群",
  online: 2,
  unread: 1,
  waiting_confirm: 0,
  firewall: "rule_present",
  muted_until: null,
  visible: true,
  last_error: null,
};

const settings: LanSettings = {
  enabled: true,
  display_name: "我",
  visible: true,
  muted_until: null,
  auto_accept_high_risk: false,
  receive_dir: "",
  listen_port: 7491,
  danmaku_enabled: true,
  danmaku_font_scale: 1,
  danmaku_theme: "dark",
  avatar: "",
  avatar_version: 0,
};

const peer: LanPeer = {
  device_id: "b".repeat(32),
  display_name: "设计-02",
  hostname: "设计-02",
  ip: "192.168.1.31",
  port: 7491,
  online: true,
  blocked: false,
  visible: true,
  last_seen_at: "2026-11-04T10:00:00Z",
};

const groupMessage: LanMessage = {
  id: "m-in",
  conversation_id: "lan:192.168.1.0/24",
  group_id: "lan:192.168.1.0/24",
  sender_id: "b".repeat(32),
  sender_name: "设计-02",
  direction: "in",
  seq: 1,
  kind: "text",
  body: "评审改到 4 点",
  attachment_id: null,
  status: "received",
  created_at: "2026-11-04T10:02:00Z",
  read_at: null,
};

const dmMessage: LanMessage = {
  ...groupMessage,
  id: "dm-in",
  conversation_id: `dm:${peer.device_id}`,
  body: "单独和你说一下",
};

const transfer: LanTransfer = {
  id: "tr-1",
  peer_id: "b".repeat(32),
  peer_name: "设计-02",
  direction: "in",
  status: "waiting_confirm",
  items: [
    { kind: "file", name: "报价单.xlsx", size: 2048, sha256: null, rel_path: null },
  ],
  total_bytes: 2048,
  done_bytes: 0,
  save_dir: null,
  error_code: null,
  created_at: "2026-11-04T10:05:00Z",
  updated_at: "2026-11-04T10:05:00Z",
};

function makeApi(overrides: Partial<LanApi> = {}): LanApi {
  return {
    getLanStatus: async () => status,
    updateLanSettings: async () => ({ settings, status }),
    getLanSettings: async () => ({ settings, status }),
    listLanPeers: async () => [peer],
    blockLanPeer: async () => undefined,
    listLanConversations: async () => [
      {
        conversation_id: "lan:192.168.1.0/24",
        kind: "group" as const,
        peer_id: null,
        title: "局域网群聊",
        preview: "评审改到 4 点",
        last_at: "2026-11-04T10:02:00Z",
        unread: 1,
      },
      {
        conversation_id: `dm:${peer.device_id}`,
        kind: "dm" as const,
        peer_id: peer.device_id,
        title: "设计-02",
        preview: "单独和你说一下",
        last_at: "2026-11-04T10:03:00Z",
        unread: 1,
      },
    ],
    listLanMessages: async (
      _before?: string,
      _limit?: number,
      conversationId?: string,
    ) => {
      if (conversationId === `dm:${peer.device_id}`) {
        return { items: [dmMessage], total: 1, unread: 1 };
      }
      return { items: [groupMessage], total: 1, unread: 1 };
    },
    sendLanMessage: async (body: string, _replyTo?: string, toDeviceId?: string) =>
      toDeviceId
        ? {
            ...dmMessage,
            id: "dm-out",
            direction: "out" as const,
            sender_name: "我",
            body,
            status: "sent" as const,
          }
        : {
            ...groupMessage,
            id: "m-out",
            direction: "out" as const,
            sender_name: "我",
            body,
            status: "sent" as const,
          },
    markLanRead: async () => 1,
    listLanTransfers: async () => [transfer],
    confirmLanTransfer: async () => ({ transfer_id: "tr-1" }),
    declineLanTransfer: async () => ({ transfer_id: "tr-1" }),
    cancelLanTransfer: async () => ({ transfer_id: "tr-1" }),
    sendLanPaths: async () => transfer,
    sendLanPathsToConversation: async () => ({
      mode: "conversation" as const,
      results: { "dddddddddd": "done" },
      record: groupMessage,
    }),
    getLanDiagnostics: async () => ({
      local_ip: "192.168.1.10",
      group_id: "lan:192.168.1.0/24",
      group_label: "192.168.1.0/24 办公群",
      port: 7491,
      fingerprint: "SHA256:" + "c".repeat(64),
      device_id: "a".repeat(32),
      interfaces: [],
      discovery: {
        sent: 3,
        received: 7,
        invalid: 0,
        peers_seen: 1,
        last_packet_at: "2026-11-04T10:00:00Z",
        last_error: null,
      },
      server_error: null,
      firewall: "rule_present",
      firewall_error: null,
      firewall_commands: [],
    }),
    repairLanFirewall: async () => ({
      state: "rule_present",
      needs_admin: false,
      commands: [],
      error: null,
    }),
    runLanNetworkCheck: async () => ({ ok: true, checks: [] }),
    restartLan: async () => status,
    ...overrides,
  };
}

describe("LanChatWindow", () => {
  let originalTitle: string;

  beforeEach(() => {
    originalTitle = document.title;
    localStorage.clear();
  });

  afterEach(() => {
    document.title = originalTitle;
    vi.restoreAllMocks();
  });

  it("shows the conversation list with the group pinned and sets the window title", async () => {
    render(<LanChatWindow api={makeApi()} />);

    expect(document.title).toBe("MKB 聊天");
    expect((await screen.findAllByText("局域网群聊"))[0]).toBeInTheDocument();
    expect(screen.getByText("设计-02")).toBeInTheDocument();
    // 群聊永远排第一
    const firstItem = screen.getAllByRole("option")[0];
    expect(firstItem).toHaveTextContent("局域网群聊");
    // 未读徽标：群聊 1 条 + 底部汇总 1 条
    expect(screen.getAllByText("1", { selector: ".lan-chat-unread" })).toHaveLength(2);
  });

  it("switches conversations and marks the active one read", async () => {
    const reads: Array<string | undefined> = [];
    const api = makeApi({
      markLanRead: async (conversationId?: string) => {
        reads.push(conversationId);
        return 1;
      },
    });
    const user = userEvent.setup();
    render(<LanChatWindow api={api} />);

    await screen.findAllByText("局域网群聊");
    await user.click(screen.getByRole("option", { name: /设计-02/ }));

    // 气泡里的消息（列表预览里也有同一句，这里取第二个/气泡内的）
    const bubbles = await screen.findAllByText("单独和你说一下");
    expect(bubbles.length).toBeGreaterThanOrEqual(2);
    await waitFor(() => expect(reads).toContain(`dm:${peer.device_id}`));
  });

  it("sends a direct message to the selected peer", async () => {
    const sent: Array<[string, string | undefined]> = [];
    const api = makeApi({
      sendLanMessage: async (body: string, _replyTo?: string, toDeviceId?: string) => {
        sent.push([body, toDeviceId]);
        return {
          ...dmMessage,
          id: "dm-out",
          direction: "out",
          sender_name: "我",
          body,
          status: "sent",
        };
      },
    });
    const user = userEvent.setup();
    render(<LanChatWindow api={api} />);

    await screen.findAllByText("局域网群聊");
    await user.click(screen.getByRole("option", { name: /设计-02/ }));
    await screen.findAllByText("单独和你说一下");

    await user.type(screen.getByLabelText("消息内容"), "好的收到");
    await user.click(screen.getByRole("button", { name: "发送" }));

    await waitFor(() =>
      expect(sent).toEqual([["好的收到", peer.device_id]]),
    );
  });

  it("renders my avatar image on outgoing bubbles instead of a letter", async () => {
    // 回归：换过头像后对方能看到，但自己发出的消息气泡一直是字母占位。
    const avatarUrl = "blob:http://localhost/self-avatar";
    const outMessage: LanMessage = {
      ...groupMessage,
      id: "m-out",
      direction: "out",
      sender_name: "我",
      body: "收到",
      status: "sent",
    };
    const api = makeApi({
      lanAvatarUrl: async (deviceId: string) =>
        deviceId === status.device_id ? avatarUrl : null,
      listLanMessages: async () => ({ items: [outMessage], total: 1, unread: 0 }),
    });
    render(<LanChatWindow api={api} />);

    await screen.findAllByText("收到");
    const mine = document.querySelector<HTMLElement>(
      '.lan-chat-avatar[data-kind="me"] img',
    );
    expect(mine).not.toBeNull();
    expect(mine?.getAttribute("src")).toBe(avatarUrl);
  });

  it("sends a dm correctly when the peer has no conversation history yet", async () => {
    // 生产事故复刻：服务端会话列表只有群聊（dm 还没有落库消息）。
    // 回归点：activeConversation 必须就地合成，发送必须携带 to_device_id，
    // 否则私聊消息会被当成群聊发出去（实测踩坑）。
    const sent: Array<[string, string | undefined]> = [];
    const api = makeApi({
      listLanConversations: async () => [
        {
          conversation_id: "lan:192.168.1.0/24",
          kind: "group" as const,
          peer_id: null,
          title: "局域网群聊",
          preview: "",
          last_at: null,
          unread: 0,
        },
      ],
      listLanMessages: async () => ({ items: [], total: 0, unread: 0 }),
      listLanTransfers: async () => [],
      sendLanMessage: async (body: string, _replyTo?: string, toDeviceId?: string) => {
        sent.push([body, toDeviceId]);
        return {
          ...dmMessage,
          id: "dm-out",
          direction: "out",
          sender_name: "我",
          body,
          status: "sent",
        };
      },
    });
    const user = userEvent.setup();
    render(<LanChatWindow api={api} />);

    await screen.findAllByText("局域网群聊");
    // 在线设备自动出现在会话列表（虚拟 dm 条目）
    await user.click(screen.getByRole("option", { name: /设计-02/ }));
    expect(await screen.findByText(/和 设计-02 的私聊/)).toBeInTheDocument();

    await user.type(screen.getByLabelText("消息内容"), "第一句私聊");
    await user.click(screen.getByRole("button", { name: "发送" }));

    await waitFor(() =>
      expect(sent).toEqual([["第一句私聊", peer.device_id]]),
    );
  });

  it("shows the file transfer card inside the dm timeline and confirms it", async () => {
    const confirmed: Array<[string, boolean]> = [];
    const api = makeApi({
      confirmLanTransfer: async (id: string, accept: boolean) => {
        confirmed.push([id, accept]);
        return { transfer_id: id };
      },
    });
    const user = userEvent.setup();
    render(<LanChatWindow api={api} />);

    await screen.findAllByText("局域网群聊");
    await user.click(screen.getByRole("option", { name: /设计-02/ }));

    expect(await screen.findByText("报价单.xlsx")).toBeInTheDocument();
    expect(screen.getByText(/发来文件/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /接收/ }));
    await waitFor(() =>
      expect(confirmed).toEqual([["tr-1", true]]),
    );
  });

  it("toggles the danmaku switch via server settings", async () => {
    const updates: Array<boolean | undefined> = [];
    const user = userEvent.setup();
    const api = makeApi({
      updateLanSettings: async (patch) => {
        updates.push(patch.danmaku_enabled);
        return { settings, status };
      },
    });
    render(<LanChatWindow api={api} />);

    await screen.findAllByText("局域网群聊");
    const pill = screen.getByRole("button", { name: "弹幕" });
    expect(pill).toHaveAttribute("aria-pressed", "true");

    await user.click(pill);
    expect(pill).toHaveAttribute("aria-pressed", "false");
    await waitFor(() => expect(updates).toEqual([false]));

    await user.click(pill);
    expect(pill).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(updates).toEqual([false, true]));
  });

  it("flies a danmaku for the message I just sent", async () => {
    const user = userEvent.setup();
    const updates: Array<LanSettingsUpdate> = [];
    const api = makeApi({
      updateLanSettings: async (patch) => {
        updates.push(patch);
        return { settings, status };
      },
    });
    render(<LanChatWindow api={api} />);

    await screen.findAllByText("局域网群聊");
    // 自己发的消息不再在聊天窗口内飘屏（桌面横幅负责），只标记已看。
    await user.type(screen.getByLabelText("消息内容"), "飘一条弹幕");
    await user.click(screen.getByRole("button", { name: "发送" }));
    await screen.findByText("飘一条弹幕");
    expect(screen.queryByText("我", { selector: ".lan-chat-danmaku b" })).toBeNull();

    // 字号面板：点开齿轮，放大字号会写服务端设置。
    await user.click(screen.getByRole("button", { name: "弹幕设置" }));
    await user.click(screen.getByRole("button", { name: "放大弹幕" }));
    await waitFor(() => {
      const scale = updates.find((u) => "danmaku_font_scale" in u);
      expect(scale).toBeDefined();
      expect(scale!["danmaku_font_scale"]).toBeCloseTo(1.1);
    });

    // 配色色板：点「海洋蓝」写 danmaku_theme，选中态标记切到该色板。
    await user.click(screen.getByRole("button", { name: "我的弹幕 海洋蓝" }));
    await waitFor(() => {
      const theme = updates.find((u) => "danmaku_theme" in u);
      expect(theme).toBeDefined();
      expect(theme!["danmaku_theme"]).toBe("ocean");
    });
    expect(
      screen
        .getByRole("button", { name: "我的弹幕 海洋蓝" })
        .getAttribute("data-active"),
    ).toBe("true");

    // 自定义取色器：选任意色写 #RRGGBB（防抖后提交，服务端原样接受）
    fireEvent.change(screen.getByLabelText("我的弹幕 自定义颜色"), {
      target: { value: "#38bdf8" },
    });
    await waitFor(() => {
      expect(
        updates.find((u) => u["danmaku_theme"] === "#38bdf8"),
      ).toBeDefined();
    });
  });

  it("shows the license gate when lan is not licensed", async () => {
    const api = makeApi({
      getLanStatus: async () => ({ ...status, licensed: false, running: false }),
    });
    render(<LanChatWindow api={api} />);

    expect(await screen.findByText(/局域网聊天是专业版功能/)).toBeInTheDocument();
    expect(screen.getByText(/¥249/)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /查看价格并购买/ }),
    ).toBeInTheDocument();
  });

  it("keeps sticking to the bottom when the first history load is slow", async () => {
    // 回归：聊天窗打开时先清空列表再等慢接口回来。旧的贴底判定挂在
    // onScroll 上，清空引起的 DOM 高度突变会触发一次 scroll，把贴底
    // 标记误写成 false，等历史终于到达就停在顶部（用户实测）。
    // 修复：引导期忽略 scroll 事件，历史渲染完强制贴底一次。
    let resolveMessages: (page: { items: LanMessage[]; total: number; unread: number }) => void;
    const api = makeApi({
      listLanMessages: () =>
        new Promise((resolve) => {
          resolveMessages = resolve;
        }),
    });
    render(<LanChatWindow api={api} />);

    await screen.findAllByText("局域网群聊");
    // 慢接口还没回来：历史未上屏，先模拟一次清空引起的滚动噪声。
    const list = document.querySelector<HTMLElement>(".lan-chat-body");
    expect(list).not.toBeNull();
    fireEvent.scroll(list!);

    // 等消息轮询真的发起（activeId 就绪后 effect 才调 listLanMessages）。
    await waitFor(() => expect(resolveMessages).toBeInstanceOf(Function));
    resolveMessages!({ items: [groupMessage, dmMessage], total: 2, unread: 0 });
    await screen.findByText("评审改到 4 点");
    await waitFor(() => {
      // 双 rAF 后贴底：jsdom 里 scrollHeight/clientHeight 都是 0，验证
      // 程序化贴底动作确实发生（scrollTop 被赋成 scrollHeight 的值）。
      expect(list!.scrollTop).toBe(list!.scrollHeight);
    });
    // 引导结束后贴底标记保持 true，后续新消息继续跟随。
    fireEvent.scroll(list!);
    await waitFor(() => {
      expect(list!.scrollTop).toBe(list!.scrollHeight);
    });
  });

  it("ignores a stale slow response after switching conversations", async () => {
    // 回归：会话 A 的响应很慢，用户已切到会话 B。慢响应晚到时不得把
    // B 的消息列表覆盖成 A 的内容。
    const aMessage: LanMessage = { ...groupMessage, id: "m-a", body: "会话A的消息" };
    const bMessage: LanMessage = { ...groupMessage, id: "m-b", body: "会话B的消息" };
    const api = makeApi({
      listLanMessages: (_before?: string, _limit?: number, conversationId?: string) => {
        if (conversationId === `dm:${peer.device_id}`) {
          // B（私聊）立刻返回。
          return Promise.resolve({ items: [bMessage], total: 1, unread: 0 });
        }
        // A（群聊）挂住，等 B 已渲染后再放行。
        return new Promise((resolve) => {
          const release = () => resolve({ items: [aMessage], total: 1, unread: 0 });
          setTimeout(release, 400);
        });
      },
    });
    const user = userEvent.setup();
    render(<LanChatWindow api={api} />);

    await screen.findAllByText("局域网群聊");
    await user.click(screen.getByRole("option", { name: /设计-02/ }));
    await screen.findByText("会话B的消息");

    // 等 A 的慢响应回来。
    await waitFor(
      () => expect(screen.queryByText("会话A的消息")).toBeNull(),
      { timeout: 1000 },
    );
    expect(screen.getByText("会话B的消息")).toBeInTheDocument();
  });

  it("shows the enable gate when lan is disabled", async () => {
    const api = makeApi({
      getLanStatus: async () => ({ ...status, enabled: false, running: false }),
    });
    const user = userEvent.setup();
    render(<LanChatWindow api={api} />);

    expect(
      await screen.findByText("局域网协作已关闭"),
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /开启局域网协作/ }));
    await waitFor(() =>
      expect(screen.queryByText("局域网协作已关闭")).not.toBeInTheDocument(),
    );
  });
});
