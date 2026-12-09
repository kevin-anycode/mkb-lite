import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { TodayApi } from "./TodayPage";
import { TodayPage } from "./TodayPage";

function makeApi(overrides: Partial<TodayApi> = {}): TodayApi {
  return {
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
    listFavorites: async () => ({
      items: [
        {
          id: "fav-1",
          kind: "answer",
          target_id: "msg-1",
          title: "合同违约金比例",
          content: "5%",
          snapshot: {},
          created_at: "2026-10-22T02:00:00Z",
        },
      ],
      total: 1,
    }),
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
    revealInExplorer: vi.fn().mockResolvedValue(undefined),
    getReminders: async () => ({
      count: 2,
      pending_worklogs: 1,
      items: [
        {
          id: "w1",
          kind: "worklog",
          kind_label: "工作日志",
          title: "完成客户导入联调",
          detail: "进行中",
          time: "09:30",
          view: "worklog",
        },
        {
          id: "c1",
          kind: "custom",
          kind_label: "自定义",
          title: "下午开会",
          detail: "定时提醒",
          time: "15:00",
          view: "settings",
        },
      ],
    }),
    ...overrides,
  };
}

describe("TodayPage", () => {
  it("summarizes reminders, recent files and favorites", async () => {
    render(<TodayPage api={makeApi()} onNavigate={() => undefined} />);

    expect(await screen.findByText(/今天还有 2 条提醒/)).toBeInTheDocument();
    expect(screen.getByText("完成客户导入联调")).toBeInTheDocument();
    expect(screen.getByText("下午开会")).toBeInTheDocument();
    expect(screen.getByText("季度报告.pdf")).toBeInTheDocument();
    expect(screen.getByText("合同违约金比例")).toBeInTheDocument();
    expect(screen.getByText("5 项完成 · 12.5 小时")).toBeInTheDocument();
  });

  it("navigates from the hero actions and reminder list", async () => {
    const user = userEvent.setup();
    const onNavigate = vi.fn();
    render(<TodayPage api={makeApi()} onNavigate={onNavigate} />);

    await user.click(await screen.findByRole("button", { name: "搜本机文件" }));
    expect(onNavigate).toHaveBeenCalledWith("search");

    await user.click(screen.getByRole("button", { name: "问资料" }));
    expect(onNavigate).toHaveBeenCalledWith("ask");

    await user.click(screen.getByRole("button", { name: /下午开会/ }));
    expect(onNavigate).toHaveBeenCalledWith("settings");
  });

  it("opens a recent file", async () => {
    const user = userEvent.setup();
    const openLocalFile = vi.fn().mockResolvedValue(undefined);
    render(<TodayPage api={makeApi({ openLocalFile })} onNavigate={() => undefined} />);

    const label = await screen.findByText("季度报告.pdf");
    await user.click(label.closest("button") as HTMLElement);
    expect(openLocalFile).toHaveBeenCalledWith("C:\\资料\\季度报告.pdf");
  });
});
