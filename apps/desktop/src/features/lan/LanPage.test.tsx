import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type {
  LanDiagnostics,
  LanMessage,
  LanPeer,
  LanSettings,
  LanSettingsUpdate,
  LanStatus,
  LanTransfer,
} from "../../api/types";
import { LanPage, type LanApi } from "./LanPage";

const status: LanStatus = {
  licensed: true,
  edition: "pro",
  enabled: true,
  running: true,
  device_id: "a".repeat(32),
  display_name: "本机 (192.168.1.10)",
  ip: "192.168.1.10",
  port: 7491,
  group_id: "lan:192.168.1.0/24",
  group_label: "192.168.1.0/24 办公群",
  online: 1,
  unread: 1,
  waiting_confirm: 0,
  firewall: "unknown",
  muted_until: null,
  visible: true,
  last_error: null,
};

const settings: LanSettings = {
  enabled: true,
  display_name: "",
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
  display_name: "设计-02 (192.168.1.31)",
  hostname: "设计-02",
  ip: "192.168.1.31",
  port: 7491,
  online: true,
  blocked: false,
  visible: true,
  last_seen_at: "2026-11-04T10:00:00Z",
};

const incoming: LanMessage = {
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

const waitingTransfer: LanTransfer = {
  id: "tr-1",
  peer_id: "b".repeat(32),
  peer_name: "设计-02",
  direction: "in",
  status: "waiting_confirm",
  items: [{ kind: "file", name: "setup.exe", size: 1024, sha256: null, rel_path: null }],
  total_bytes: 1024,
  done_bytes: 0,
  save_dir: null,
  error_code: null,
  created_at: "2026-11-04T10:05:00Z",
  updated_at: "2026-11-04T10:05:00Z",
};

const doneTransfer: LanTransfer = {
  ...waitingTransfer,
  id: "tr-2",
  peer_name: "财务-01",
  direction: "out",
  status: "done",
  items: [{ kind: "file", name: "报价单.xlsx", size: 4096, sha256: null, rel_path: null }],
  total_bytes: 4096,
  done_bytes: 4096,
  save_dir: "C:\\Users\\me\\Downloads\\MKB 接收\\财务-01\\20261104",
};

const diagnostics: LanDiagnostics = {
  local_ip: "192.168.1.10",
  group_id: "lan:192.168.1.0/24",
  group_label: "192.168.1.0/24 办公群",
  port: 7491,
  fingerprint: "f".repeat(64),
  device_id: "a".repeat(32),
  interfaces: [
    { name: "以太网", address: "192.168.1.10", is_up: true, is_virtual: false, participates: true },
  ],
  discovery: {
    sent: 3,
    received: 5,
    invalid: 0,
    peers_seen: 1,
    last_packet_at: null,
    last_error: null,
  },
  server_error: null,
  firewall: "unknown",
};

function makeApi(overrides: Partial<LanApi> = {}): LanApi {
  return {
    getLanStatus: async () => status,
    getLanSettings: async () => ({ settings, status }),
    updateLanSettings: async () => ({ settings, status }),
    listLanPeers: async () => [peer],
    blockLanPeer: async () => undefined,
    listLanConversations: async () => [
      {
        conversation_id: "lan:192.168.1.0/24",
        kind: "group",
        peer_id: null,
        title: "局域网群聊",
        preview: "评审改到 4 点",
        last_at: "2026-11-04T10:02:00Z",
        unread: 1,
      },
    ],
    listLanMessages: async () => ({ items: [incoming], total: 1, unread: 1 }),
    sendLanMessage: async (body) => ({
      ...incoming,
      id: "m-out",
      direction: "out",
      sender_name: "我",
      body,
      status: "sent",
    }),
    markLanRead: async () => 1,
    listLanTransfers: async () => [],
    confirmLanTransfer: async () => ({}),
    declineLanTransfer: async () => ({}),
    cancelLanTransfer: async () => ({}),
    sendLanPaths: async () => waitingTransfer,
    sendLanPathsToConversation: async () => ({
      mode: "conversation" as const,
      results: {},
      record: {
        id: "local-file",
        conversation_id: "lan:local",
        group_id: "lan:local",
        sender_id: "me",
        sender_name: "我",
        direction: "out" as const,
        seq: null,
        kind: "file" as const,
        body: "a.txt",
        attachment_id: null,
        status: "sent" as const,
        created_at: new Date().toISOString(),
        read_at: null,
      },
    }),
    getLanDiagnostics: async () => diagnostics,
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

describe("LanPage", () => {
  it("lists peers, blocks one and sends files to another", async () => {
    const user = userEvent.setup();
    const blocks: Array<[string, boolean]> = [];
    const sends: Array<[string, string[]]> = [];
    const api = makeApi({
      blockLanPeer: async (deviceId, blocked) => {
        blocks.push([deviceId, blocked]);
      },
      sendLanPaths: async (deviceId, paths) => {
        sends.push([deviceId, paths]);
        return waitingTransfer;
      },
    });

    render(<LanPage api={api} onPickFiles={async () => ["C:\\资料\\报价单.xlsx"]} />);

    await user.click(await screen.findByRole("tab", { name: /设备/ }));
    expect(await screen.findByText("设计-02 (192.168.1.31)")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "屏蔽" }));
    await waitFor(() => expect(blocks).toEqual([[peer.device_id, true]]));
    // 已屏蔽的设备不能发文件；先解封。
    await user.click(screen.getByRole("button", { name: "解除屏蔽" }));
    await waitFor(() => expect(blocks).toEqual([[peer.device_id, true], [peer.device_id, false]]));

    // 发文件后页面会切到传输页，所以屏蔽操作放在前面。
    await user.click(screen.getByRole("button", { name: "发文件" }));
    await waitFor(() => expect(sends).toEqual([[peer.device_id, ["C:\\资料\\报价单.xlsx"]]]));
  });

  it("asks before receiving a high-risk file and opens a finished folder", async () => {
    const user = userEvent.setup();
    const confirmed: Array<[string, boolean]> = [];
    const revealed: string[] = [];
    const api = makeApi({
      listLanTransfers: async () => [waitingTransfer, doneTransfer],
      confirmLanTransfer: async (id, accept) => {
        confirmed.push([id, accept]);
        return { transfer_id: id };
      },
    });

    render(<LanPage api={api} onReveal={(path) => revealed.push(path)} />);

    await user.click(await screen.findByRole("tab", { name: /传输/ }));
    expect(await screen.findByText(/setup\.exe/)).toBeInTheDocument();
    expect(screen.getByText(/可执行文件或超大文件/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "接收" }));
    await waitFor(() => expect(confirmed).toEqual([["tr-1", true]]));

    await user.click(screen.getByRole("button", { name: /打开/ }));
    expect(revealed).toEqual([doneTransfer.save_dir]);
  });

  it("enables do-not-disturb and stealth from the device tab", async () => {
    const user = userEvent.setup();
    const patches: LanSettingsUpdate[] = [];
    const api = makeApi({
      updateLanSettings: async (patch) => {
        patches.push(patch);
        return { settings: { ...settings, ...patch }, status };
      },
    });

    render(<LanPage api={api} />);
    await user.click(await screen.findByRole("tab", { name: /设备/ }));

    await user.click(await screen.findByRole("button", { name: "30 分钟" }));
    await waitFor(() => expect(patches.at(-1)).toHaveProperty("muted_until"));

    await user.click(screen.getByRole("checkbox", { name: /隐身/ }));
    await waitFor(() => expect(patches.at(-1)).toEqual({ visible: false }));
  });

  it("shows a friendly empty state without firewall jargon", async () => {
    const user = userEvent.setup();
    const api = makeApi({
      getLanStatus: async () => ({ ...status, firewall: "missing" }),
      listLanPeers: async () => [],
    });

    render(<LanPage api={api} />);
    await user.click(await screen.findByRole("tab", { name: /设备/ }));

    expect(await screen.findByText("还没有发现同事的电脑")).toBeInTheDocument();
    expect(screen.queryByText(/防火墙/)).toBeNull();
    expect(screen.getByRole("button", { name: /允许访问/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /帮我看看/ })).toBeInTheDocument();
  });

  it("shows a plain-language diagnosis with details folded away", async () => {
    const user = userEvent.setup();
    render(<LanPage api={makeApi()} />);

    await user.click(await screen.findByRole("tab", { name: /设备/ }));
    await user.click(await screen.findByRole("button", { name: /还是看不到/ }));

    expect(await screen.findByRole("region", { name: "网络排查结果" })).toBeInTheDocument();
    expect(screen.getByText("本机已经连上网络")).toBeInTheDocument();
    expect(screen.getByText("已经收到 1 台同事的回应")).toBeInTheDocument();

    const details = screen.getByText("高级信息（IT 管理员）").closest("details");
    expect(details).not.toHaveAttribute("open");
    expect(screen.getByText("参与发现")).toBeInTheDocument();
  });

  it("offers a one-click network allow when the rule is missing", async () => {
    const user = userEvent.setup();
    let repairs = 0;
    const api = makeApi({
      getLanDiagnostics: async () => ({
        ...diagnostics,
        firewall: "missing",
        firewall_commands: [
          'netsh advfirewall firewall add rule name="MKB LAN" dir=in action=allow protocol=TCP localport=7491-7500 profile=private,domain',
        ],
      }),
      repairLanFirewall: async () => {
        repairs += 1;
        return { state: "rule_present", needs_admin: false, commands: [], error: null };
      },
    });

    render(<LanPage api={api} />);
    await user.click(await screen.findByRole("tab", { name: /设备/ }));
    await user.click(screen.getByRole("button", { name: /还是看不到/ }));

    expect(await screen.findByText("未放行")).toBeInTheDocument();
    expect(screen.getByText(/netsh advfirewall/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /允许访问/ }));
    await waitFor(() => expect(repairs).toBe(1));
    expect(await screen.findByText("已经允许 MKB 使用网络，同事很快就能看到你了。")).toBeInTheDocument();
  });
});

