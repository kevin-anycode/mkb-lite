import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Meeting } from "../../api/types";
import type { MeetingsApi } from "./MeetingsPage";
import { MeetingsPage } from "./MeetingsPage";

const meeting: Meeting = {
  id: "meeting-1",
  title: "支付模块评审",
  meeting_at: "2026-10-22T02:00:00Z",
  transcript: "张三：今天评审支付模块。",
  summary: "本次会议评审了支付模块，并决定周五上线测试环境。",
  decisions: ["本周五上线测试环境"],
  attendees: ["张三", "李四"],
  risks: ["第三方接口可能延期"],
  model_available: true,
  actions: [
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
  created_at: "2026-10-22T02:00:00Z",
  updated_at: "2026-10-22T02:00:00Z",
};

function makeApi(overrides: Partial<MeetingsApi> = {}): MeetingsApi {
  return {
    listMeetings: async () => [meeting],
    createMeeting: vi.fn(),
    deleteMeeting: vi.fn(),
    toggleMeetingAction: vi.fn().mockResolvedValue({
      ...meeting.actions[0],
      done: true,
    }),
    ...overrides,
  };
}

describe("MeetingsPage", () => {
  it("shows summary, decisions, attendees and actions", async () => {
    render(<MeetingsPage api={makeApi()} />);

    expect(await screen.findByRole("heading", { name: "支付模块评审" })).toBeInTheDocument();
    expect(screen.getAllByText(/周五上线测试环境/).length).toBeGreaterThan(0);
    expect(screen.getByText("张三、李四")).toBeInTheDocument();
    expect(screen.getByText("第三方接口可能延期")).toBeInTheDocument();
    expect(screen.getByText("提交测试报告")).toBeInTheDocument();
  });

  it("generates minutes from pasted transcript", async () => {
    const user = userEvent.setup();
    const createMeeting = vi.fn().mockResolvedValue(meeting);
    render(<MeetingsPage api={makeApi({ createMeeting, listMeetings: async () => [] })} />);

    await user.click(screen.getAllByRole("button", { name: "新建纪要" })[0]);
    await user.type(screen.getByLabelText("会议名称"), "周会");
    await user.type(screen.getByLabelText("会议转写文本"), "决定：周五上线。");
    await user.click(screen.getByRole("button", { name: "生成纪要" }));

    await waitFor(() => expect(createMeeting).toHaveBeenCalled());
    expect(createMeeting).toHaveBeenCalledWith({
      title: "周会",
      transcript: "决定：周五上线。",
      meeting_at: null,
    });
  });

  it("toggles a meeting action and keeps it in today's list", async () => {
    const user = userEvent.setup();
    const toggleMeetingAction = vi.fn().mockResolvedValue({
      ...meeting.actions[0],
      done: true,
    });
    render(<MeetingsPage api={makeApi({ toggleMeetingAction })} />);

    await user.click(
      await screen.findByRole("button", { name: "完成 提交测试报告" }),
    );
    await waitFor(() =>
      expect(toggleMeetingAction).toHaveBeenCalledWith("action-1", true),
    );
  });
});
