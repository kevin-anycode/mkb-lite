import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { MailTodoBuckets, MailTodoItem } from "../../api/types";
import type { TodayApi } from "./TodayPage";
import { TodayPage } from "./TodayPage";

function todo(id: string, title: string, dueAt: string | null): MailTodoItem {
  return {
    id,
    account_id: "acc-1",
    thread_key: `thread-${id}`,
    message_id: `msg-${id}`,
    title,
    owner: "me",
    due_at: dueAt,
    priority: "high",
    confidence: 0.9,
    evidence_ids: [],
    status: "CONFIRMED",
    created_at: "2026-10-20T02:00:00Z",
    updated_at: "2026-10-20T02:00:00Z",
    completed_at: null,
    reminder_at: null,
  };
}

const buckets: MailTodoBuckets = {
  overdue: [todo("todo-1", "确认供应商报价", "2026-10-21T10:00:00Z")],
  today: [todo("todo-2", "回复客户邮件", "2026-10-22T10:00:00Z")],
  next7: [],
  waiting: [todo("todo-3", "等法务确认合同", null)],
  needs_review: [],
  done: [],
};

function makeApi(overrides: Partial<TodayApi> = {}): TodayApi {
  return {
    getMailOverview: async () => ({
      accounts: 1,
      messages: 4,
      pending_analysis: 2,
      needs_review: 0,
      overdue: 1,
      today: 1,
      next7: 0,
      waiting: 1,
    }),
    getMailTodoBuckets: async () => buckets,
    getBriefingToday: async () => ({
      items: [
        {
          report_id: "report-1",
          topic_id: "topic-1",
          question: "AI 行业",
          title: "今日 AI 简报",
          headline: "新模型发布",
          headline_url: "https://example.com",
          item_count: 3,
          overview: "摘要",
        },
      ],
    }),
    getWorklogWeeklyReport: async () => ({
      week_start: "2026-10-19",
      week_end: "2026-10-25",
      total_hours: 12.5,
      done_count: 5,
      planned_count: 2,
      days: [],
      status_counts: {},
      avg_hours: 2.5,
      overview: "本周完成支付模块评审。",
      highlights: ["支付模块已评审"],
      suggestions: [],
      model_available: true,
    }),
    listFavorites: async () => ({ items: [], total: 0 }),
    listRecentLocalFiles: async () => [
      {
        path: "C:\\资料\\季度报告.pdf",
        name: "季度报告.pdf",
        parent_path: "C:\\资料",
        extension: ".pdf",
        size_bytes: 2048,
        modified_ns: 1,
        importable: true,
        already_imported: false,
        match_kind: "name",
      },
    ],
    openLocalFile: vi.fn().mockResolvedValue(undefined),
    listMeetingActions: async () => [
      {
        id: "action-1",
        meeting_id: "meeting-1",
        title: "提交测试报告",
        owner: "李四",
        due_text: "明天",
        done: false,
        created_at: "2026-10-22T02:00:00Z",
      },
    ],
    toggleMeetingAction: vi.fn().mockResolvedValue({
      id: "action-1",
      meeting_id: "meeting-1",
      title: "提交测试报告",
      owner: "李四",
      due_text: "明天",
      done: true,
      created_at: "2026-10-22T02:00:00Z",
    }),
    actMailTodo: vi.fn().mockResolvedValue(todo("todo-1", "确认供应商报价", null)),
    ...overrides,
  };
}

describe("TodayPage", () => {
  it("summarizes today's mail and meeting actions", async () => {
    render(<TodayPage api={makeApi()} onNavigate={() => undefined} />);

    expect(await screen.findByText(/今天还有 3 件事/)).toBeInTheDocument();
    expect(screen.getByText("确认供应商报价")).toBeInTheDocument();
    expect(screen.getByText("提交测试报告")).toBeInTheDocument();
    expect(screen.getByText("季度报告.pdf")).toBeInTheDocument();
    expect(screen.getByText("支付模块已评审")).toBeInTheDocument();
  });

  it("navigates from the hero and completes a meeting action", async () => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();
    const toggleMeetingAction = vi.fn().mockResolvedValue({
      id: "action-1",
      meeting_id: "meeting-1",
      title: "提交测试报告",
      owner: "李四",
      due_text: "明天",
      done: true,
      created_at: "2026-10-22T02:00:00Z",
    });
    render(
      <TodayPage
        api={makeApi({ toggleMeetingAction })}
        onNavigate={onNavigate}
      />,
    );

    await user.click(await screen.findByRole("button", { name: "看待办" }));
    expect(onNavigate).toHaveBeenCalledWith("mail");

    await user.click(screen.getByRole("button", { name: "完成 提交测试报告" }));
    await waitFor(() => expect(toggleMeetingAction).toHaveBeenCalledWith("action-1", true));
  });
});
