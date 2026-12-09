import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../../api/client";
import type { MailApi } from "./MailPage";
import { MailPage } from "./MailPage";
import type {
  MailAccount,
  MailMessageDetail,
  MailOverview,
  MailTodoBuckets,
  MailWeeklyDigest,
} from "../../api/types";

const account: MailAccount = {
  id: "acc-1",
  kind: "imap",
  display_name: "工作邮箱",
  address: "likai@example.com",
  server_host: "imap.example.com",
  server_port: 993,
  created_at: "2026-09-24T01:00:00Z",
  last_sync_at: null,
  last_sync_error: null,
};

const overview: MailOverview = {
  accounts: 1,
  messages: 2,
  pending_analysis: 0,
  needs_review: 1,
  overdue: 1,
  today: 0,
  next7: 0,
  waiting: 0,
};

const buckets: MailTodoBuckets = {
  overdue: [
    {
      id: "todo-1",
      account_id: "acc-1",
      thread_key: "t1",
      message_id: "msg-1",
      title: "确认供应商报价",
      owner: "me",
      due_at: "2026-09-23T10:00:00Z",
      priority: "high",
      confidence: 0.91,
      evidence_ids: ["msg-1:paragraph-0"],
      status: "CONFIRMED",
      created_at: "2026-09-22T02:00:00Z",
      updated_at: "2026-09-22T02:00:00Z",
      completed_at: null,
      reminder_at: null,
    },
  ],
  today: [],
  next7: [],
  waiting: [],
  needs_review: [
    {
      id: "todo-2",
      account_id: "acc-1",
      thread_key: "t2",
      message_id: "msg-2",
      title: "回复会议时间",
      owner: "me",
      due_at: null,
      priority: "normal",
      confidence: 0.8,
      evidence_ids: ["msg-2:paragraph-1"],
      status: "SUGGESTED",
      created_at: "2026-09-23T02:00:00Z",
      updated_at: "2026-09-23T02:00:00Z",
      completed_at: null,
      reminder_at: null,
    },
  ],
  done: [],
};

const messageDetail: MailMessageDetail = {
  message: {
    id: "msg-2",
    account_id: "acc-1",
    thread_key: "t2",
    subject: "会议时间确认",
    sender_address: "boss@example.com",
    sender_display: "老板",
    sent_at: "2026-09-23T08:00:00Z",
    paragraphs: ["你好，", "请回复本周四的会议时间是否可行。"],
    analysis_status: "ANALYZED",
  },
  analysis: {
    message_id: "msg-2",
    category: "action_required",
    summary: "需要回复会议时间是否可行。",
    action_required: true,
    action_title: "回复会议时间",
    action_owner: "me",
    due_at: null,
    due_text: "本周四",
    priority: "normal",
    confidence: 0.8,
    evidence_ids: ["msg-2:paragraph-1"],
    risks: [],
    waiting_for: [],
  },
};

const digest: MailWeeklyDigest = {
  week_start: "2026-09-14",
  week_end: "2026-09-20",
  stats: { total: 8, action_required: 2, completed: 1, overdue: 0, waiting: 1 },
  total_delta: 3,
  threads: [
    {
      thread_key: "t1",
      subject: "报价确认",
      participants: ["supplier@example.com"],
      message_count: 3,
      latest_at: "2026-09-18T08:00:00Z",
      summary: "围绕报价确认的往来，等待我方回复。",
      evidence_ids: ["msg-1"],
    },
  ],
  model_available: true,
  action_todo_ids: [],
  action_message_ids: [],
};

function buildApi(overrides: Partial<MailApi> = {}): MailApi {
  return {
    listMailAccounts: vi.fn().mockResolvedValue([account]),
    connectMailDirectory: vi.fn().mockResolvedValue(account),
    connectMailImap: vi.fn().mockResolvedValue(account),
    removeMailAccount: vi.fn().mockResolvedValue(undefined),
    syncMailAccount: vi.fn().mockResolvedValue({ created: 1 }),
    listMailMessages: vi
      .fn()
      .mockResolvedValue({ items: [messageDetail.message], total: 1, page: 1, page_size: 30 }),
    getMailMessage: vi.fn().mockResolvedValue(messageDetail),
    getMailTodoBuckets: vi.fn().mockResolvedValue(buckets),
    actMailTodo: vi.fn().mockResolvedValue(buckets.needs_review[0]),
    getMailOverview: vi.fn().mockResolvedValue(overview),
    getLatestMailDigest: vi.fn().mockResolvedValue(digest),
    getMailSyncSettings: vi.fn().mockResolvedValue({ auto_sync_enabled: true, interval_minutes: 5 }),
    updateMailSyncSettings: vi.fn().mockResolvedValue({ auto_sync_enabled: true, interval_minutes: 5 }),
    generateMailDigest: vi.fn().mockResolvedValue(digest),
    ...overrides,
  };
}

describe("MailPage", () => {
  it("shows accounts, overview metrics and overdue warning", async () => {
    render(<MailPage api={buildApi()} />);

    expect(await screen.findByText("工作邮箱")).toBeInTheDocument();
    expect(await screen.findByText(/likai@example\.com · imap\.example\.com/)).toBeInTheDocument();
    expect(await screen.findByText("有 1 项已逾期，建议优先处理。")).toBeInTheDocument();
    expect(screen.getByLabelText("需要处理 1")).toBeInTheDocument();
    expect(screen.getByLabelText("待确认建议 1")).toBeInTheDocument();
  });

  it("switches to todos and confirms a suggestion", async () => {
    const api = buildApi();
    render(<MailPage api={api} />);
    await userEvent.click(await screen.findByRole("tab", { name: "待办" }));

    expect(await screen.findByText("确认供应商报价")).toBeInTheDocument();
    expect(screen.getByText("回复会议时间")).toBeInTheDocument();

    await userEvent.click(screen.getAllByRole("button", { name: "确认" })[0]);
    await waitFor(() =>
      expect(api.actMailTodo).toHaveBeenCalledWith(
        buckets.needs_review[0].id,
        "confirm",
      ),
    );
  });

  it("opens a message and highlights cited evidence paragraphs", async () => {
    render(<MailPage api={buildApi()} />);
    await userEvent.click(await screen.findByRole("tab", { name: "邮件" }));

    await userEvent.click(await screen.findByRole("button", { name: /会议时间确认/ }));

    expect(await screen.findByText("助手分析")).toBeInTheDocument();
    const cited = screen.getByText("请回复本周四的会议时间是否可行。");
    expect(cited.closest("p")?.dataset.evidence).toBe("true");
    const uncited = screen.getByText("你好，");
    expect(uncited.closest("p")?.dataset.evidence).toBe("false");
  });

  it("generates the weekly digest with stats and thread summary", async () => {
    const api = buildApi({ getLatestMailDigest: vi.fn().mockResolvedValue(null) });
    render(<MailPage api={api} />);
    await userEvent.click(await screen.findByRole("tab", { name: "周报" }));

    await userEvent.click(await screen.findByRole("button", { name: "生成本周周报" }));
    expect(await screen.findByText("围绕报价确认的往来，等待我方回复。")).toBeInTheDocument();
    expect(api.generateMailDigest).toHaveBeenCalled();
    expect(screen.getByLabelText(/本周邮件 8/)).toBeInTheDocument();
  });

  it("shows badge counts on tabs for items needing attention", async () => {
    render(<MailPage api={buildApi()} />);

    // overdue 1 + needs_review 1 = 2；pending_analysis 0 不显示角标。
    expect(await screen.findByLabelText("2 项待处理")).toBeInTheDocument();
    expect(screen.queryByLabelText("0 项待处理")).not.toBeInTheDocument();
  });

  it("opens the message when clicking a todo title", async () => {
    const api = buildApi();
    render(<MailPage api={api} />);
    await userEvent.click(await screen.findByRole("tab", { name: "待办" }));

    await userEvent.click(await screen.findByRole("button", { name: /确认供应商报价/ }));

    expect(await screen.findByText("助手分析")).toBeInTheDocument();
    expect(api.getMailMessage).toHaveBeenCalled();
  });

  it("explains auth rejection when sync fails and refreshes the account row", async () => {
    const failedAccount = { ...account, last_sync_error: "MAIL_AUTH_FAILED" };
    const api = buildApi({
      syncMailAccount: vi
        .fn()
        .mockRejectedValue(
          new ApiError("MAIL_AUTH_FAILED", "邮箱登录失败，请检查账号与应用密码。", false),
        ),
      listMailAccounts: vi.fn().mockResolvedValue([failedAccount]),
    });
    render(<MailPage api={api} />);
    await userEvent.click(await screen.findByRole("button", { name: "同步" }));

    const reasons = await screen.findAllByText(/邮箱服务器拒绝了登录/);
    expect(reasons.length).toBeGreaterThanOrEqual(1);
    await waitFor(() => expect(api.listMailAccounts).toHaveBeenCalledTimes(2));
  });
});

// 引用历史切分：真实引用链格式（长破折号 + 发件人元信息）不得碎成单个"-"。
describe("splitQuoteHistory", () => {
  it("splits quote blocks without fragmenting dash separators", async () => {
    const { splitQuoteHistory } = await import("./MailPage");
    const chain =
      "已修改，工作量暂定2人/一个月时间。----------发件人：宋少博 发送时间：2026年8月31日----------发件人：王振宇 发送时间：2026年8月28日";
    const { main, history } = splitQuoteHistory([chain]);

    expect(main).toHaveLength(1);
    expect(main[0].text).toContain("已修改");
    expect(history).toHaveLength(2);
    for (const block of history) {
      expect(block.text.startsWith("----------")).toBe(true);
      expect(block.text).not.toBe("-");
    }
  });

  it("keeps normal paragraphs in the main body", async () => {
    const { splitQuoteHistory } = await import("./MailPage");
    const { main, history } = splitQuoteHistory(["第一段正文。", "第二段正文。"]);
    expect(main).toHaveLength(2);
    expect(history).toHaveLength(0);
  });
});
