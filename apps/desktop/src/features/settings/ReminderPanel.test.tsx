import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import type { ReminderApi } from "./ReminderPanel";
import { ReminderPanel } from "./ReminderPanel";

const custom = {
  id: "r1",
  kind: "custom" as const,
  kind_label: "自定义",
  title: "下午开会",
  detail: "定时提醒",
  time: "15:00",
  view: "settings" as const,
};

function makeApi() {
  const addReminder = vi.fn(async () => custom);
  const deleteReminder = vi.fn(async () => undefined);
  const api: ReminderApi = {
    getReminders: async () => ({
      items: [
        {
          id: "w1",
          kind: "worklog",
          kind_label: "工作日志",
          title: "联调客户导入",
          detail: "进行中",
          time: "09:30",
          view: "worklog",
        },
        custom,
      ],
      count: 2,
    }),
    addReminder,
    deleteReminder,
  };
  return { api, addReminder, deleteReminder };
}

describe("ReminderPanel", () => {
  it("summarizes reminders and adds a scheduled one", async () => {
    const user = userEvent.setup();
    const { api, addReminder } = makeApi();
    render(<ReminderPanel api={api} />);

    expect(await screen.findByText("工作日志 1 · 邮件 0 · 定时 1")).toBeInTheDocument();
    expect(screen.getByText("下午开会")).toBeInTheDocument();

    await user.clear(screen.getByLabelText("提醒内容"));
    await user.type(screen.getByLabelText("提醒内容"), "交周报");
    await user.click(screen.getByRole("button", { name: /添加提醒/ }));

    expect(addReminder).toHaveBeenCalledWith({ time: expect.stringMatching(/^\d{2}:\d{2}$/), text: "交周报" });
    expect(await screen.findByText(/已添加/)).toBeInTheDocument();
  });

  it("deletes a scheduled reminder", async () => {
    const user = userEvent.setup();
    const { api, deleteReminder } = makeApi();
    render(<ReminderPanel api={api} />);

    await user.click(await screen.findByRole("button", { name: "删除 15:00 的提醒 下午开会" }));
    expect(deleteReminder).toHaveBeenCalledWith("r1");
    expect(await screen.findByText(/已删除/)).toBeInTheDocument();
  });
});
