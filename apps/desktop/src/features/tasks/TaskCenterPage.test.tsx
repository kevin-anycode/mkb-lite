import { render, screen } from "@testing-library/react";
import { act } from "react";
import userEvent from "@testing-library/user-event";

import type { JobPage } from "../../api/types";
import { TaskCenterPage, type TaskApi } from "./TaskCenterPage";

describe("TaskCenterPage", () => {
  afterEach(() => vi.useRealTimers());

  it("shows partial failures and cancels a pending job", async () => {
    const user = userEvent.setup();
    const cancelled: string[] = [];
    const page: JobPage = {
      items: [
        {
          id: "job-pending",
          knowledge_base_id: "kb-1",
          status: "PENDING",
          total_items: 8,
          succeeded_items: 0,
          failed_items: 0,
        },
        {
          id: "job-errors",
          knowledge_base_id: "kb-1",
          status: "COMPLETED_WITH_ERRORS",
          total_items: 10,
          succeeded_items: 8,
          failed_items: 2,
        },
      ],
      total: 2,
      page: 1,
      page_size: 20,
    };
    const api: TaskApi = {
      listJobs: async () => page,
      cancelJob: async (id) => {
        cancelled.push(id);
        return { ...page.items[0], status: "CANCELLED" };
      },
    };

    render(<TaskCenterPage api={api} />);

    expect(await screen.findByText("8 成功，2 失败")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "取消等待中的导入" }));
    expect(cancelled).toEqual(["job-pending"]);
    expect(await screen.findByText("已取消")).toBeInTheDocument();
  });

  it("refreshes a running job until progress changes", async () => {
    vi.useFakeTimers();
    let calls = 0;
    const api: TaskApi = {
      listJobs: async () => {
        calls += 1;
        return {
          items: [{
            id: "job-running",
            knowledge_base_id: "kb-1",
            status: "RUNNING",
            total_items: 27,
            succeeded_items: calls === 1 ? 0 : 3,
            failed_items: 0,
          }],
          total: 1,
          page: 1,
          page_size: 20,
        };
      },
      cancelJob: async () => { throw new Error("not used"); },
    };

    render(<TaskCenterPage api={api} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByText("0 / 27 个文件")).toBeInTheDocument();

    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(screen.getByText("3 / 27 个文件")).toBeInTheDocument();
    expect(calls).toBe(2);
  });

  it("recovers polling after a temporary task-list failure", async () => {
    vi.useFakeTimers();
    let calls = 0;
    const api: TaskApi = {
      listJobs: async () => {
        calls += 1;
        if (calls === 1) throw new Error("temporary service restart");
        return {
          items: [{
            id: "job-completed",
            knowledge_base_id: "kb-1",
            status: "COMPLETED",
            total_items: 1,
            succeeded_items: 1,
            failed_items: 0,
          }],
          total: 1,
          page: 1,
          page_size: 20,
        };
      },
      cancelJob: async () => { throw new Error("not used"); },
    };

    render(<TaskCenterPage api={api} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    expect(screen.getByRole("alert")).toHaveTextContent("任务列表暂时无法读取。");

    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(screen.getByText("1 / 1 个文件")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
