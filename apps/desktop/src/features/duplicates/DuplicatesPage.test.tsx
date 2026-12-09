import { render, screen, waitFor, within } from "@testing-library/react";
import { act } from "react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import type {
  DuplicateGroup,
  DuplicateScanGroupsPage,
  DuplicateScanStatus,
} from "../../api/types";
import { DuplicatesPage, type DuplicateApi } from "./DuplicatesPage";

function status(overrides: Partial<DuplicateScanStatus> = {}): DuplicateScanStatus {
  return {
    run_id: "run-1",
    state: "IDLE",
    phase: "done",
    roots: [],
    total_files: 0,
    processed_files: 0,
    skipped_files: 0,
    group_count: 0,
    started_at: null,
    finished_at: null,
    error: null,
    ...overrides,
  };
}

function member(path: string, name: string, modifiedNs = 1_760_000_000_000_000_000) {
  return {
    path,
    name,
    parent_path: path.slice(0, path.length - name.length - 1),
    extension: ".docx",
    size_bytes: 36_864,
    modified_ns: modifiedNs,
  };
}

function group(overrides: Partial<DuplicateGroup> = {}): DuplicateGroup {
  return {
    id: "g-1",
    kind: "SIMILAR",
    member_count: 2,
    total_bytes: 73_728,
    similarity: 0.92,
    members: [
      member("C:/资料/合同_v2.docx", "合同_v2.docx"),
      member("C:/资料/旧版/合同_v1.docx", "合同_v1.docx"),
    ],
    ...overrides,
  };
}

function groupsPage(overrides: Partial<DuplicateScanGroupsPage> = {}): DuplicateScanGroupsPage {
  return {
    run_id: "run-1",
    run_state: "COMPLETED",
    items: [group()],
    total: 1,
    page: 1,
    page_size: 20,
    ...overrides,
  };
}

function buildApi(overrides: Partial<DuplicateApi> = {}): DuplicateApi {
  return {
    startDuplicateScan: async () => status({ state: "SCANNING", run_id: "run-2" }),
    getDuplicateScan: async () => status(),
    pauseDuplicateScan: async () => status({ state: "PAUSED" }),
    resumeDuplicateScan: async () => status({ state: "SCANNING" }),
    cancelDuplicateScan: async () => status({ state: "CANCELLED", finished_at: "2026-10-09T00:00:00Z" }),
    listDuplicateGroups: async () => groupsPage(),
    openLocalFile: async () => undefined,
    revealInExplorer: async () => undefined,
    ...overrides,
  };
}

describe("DuplicatesPage", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("shows the safety promise and starts a scan from idle", async () => {
    const user = userEvent.setup();
    const startDuplicateScan = vi.fn(async () => status({ state: "SCANNING", run_id: "run-2" }));
    render(<DuplicatesPage api={buildApi({ startDuplicateScan })} />);

    // 固定安全文案（硬约束）：仅发现与展示。
    expect(
      await screen.findByText("仅发现与展示，不会自动删除或移动任何文件"),
    ).toBeInTheDocument();
    expect(screen.getByText("未扫描")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /开始扫描/ }));
    expect(startDuplicateScan).toHaveBeenCalledWith();
    expect(await screen.findByText("扫描中")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /暂停/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /取消/ })).toBeInTheDocument();
  });

  it("polls scanning progress every second and renders phase text", async () => {
    vi.useFakeTimers();
    let calls = 0;
    const api = buildApi({
      getDuplicateScan: async () => {
        calls += 1;
        return status({
          state: "SCANNING",
          phase: "exact",
          total_files: 20,
          processed_files: calls === 1 ? 5 : 12,
          skipped_files: 1,
        });
      },
    });

    render(<DuplicatesPage api={api} />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(screen.getByText("字节比对 · 5/20 个文件 · 跳过 1")).toBeInTheDocument();
    expect(screen.getByRole("progressbar", { name: "扫描进度" })).toHaveAttribute(
      "aria-valuenow",
      "25",
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(screen.getByText("字节比对 · 12/20 个文件 · 跳过 1")).toBeInTheDocument();
    expect(calls).toBe(2);
  });

  it("pauses, resumes and cancels a running scan", async () => {
    const user = userEvent.setup();
    const pauseDuplicateScan = vi.fn(async () => status({ state: "PAUSED", total_files: 20, processed_files: 7 }));
    const resumeDuplicateScan = vi.fn(async () => status({ state: "SCANNING", total_files: 20, processed_files: 7 }));
    const cancelDuplicateScan = vi.fn(
      async () => status({ state: "CANCELLED", total_files: 20, processed_files: 7, finished_at: "x" }),
    );
    render(
      <DuplicatesPage
        api={buildApi({
          getDuplicateScan: async () =>
            status({ state: "SCANNING", total_files: 20, processed_files: 7 }),
          pauseDuplicateScan,
          resumeDuplicateScan,
          cancelDuplicateScan,
        })}
      />,
    );

    await user.click(await screen.findByRole("button", { name: /暂停/ }));
    expect(pauseDuplicateScan).toHaveBeenCalledTimes(1);
    expect(await screen.findByRole("button", { name: /继续/ })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /继续/ }));
    expect(resumeDuplicateScan).toHaveBeenCalledTimes(1);

    await user.click(await screen.findByRole("button", { name: /取消/ }));
    expect(cancelDuplicateScan).toHaveBeenCalledTimes(1);
  });

  it("renders duplicate groups with similarity, members and no destructive buttons", async () => {
    const user = userEvent.setup();
    const openLocalFile = vi.fn(async () => undefined);
    const revealInExplorer = vi.fn(async () => undefined);
    render(
      <DuplicatesPage
        api={buildApi({
          openLocalFile,
          revealInExplorer,
          listDuplicateGroups: async () =>
            groupsPage({
              items: [
                group(),
                group({
                  id: "g-2",
                  kind: "EXACT",
                  similarity: null,
                  total_bytes: 2048,
                  members: [
                    member("C:/资料/副本.txt", "副本.txt"),
                    member("C:/资料/备份/副本.txt", "副本.txt"),
                  ],
                }),
              ],
              total: 2,
            }),
        })}
      />,
    );

    const section = await screen.findByRole("region", { name: "重复分组" });
    expect(within(section).getByText("发现的重复组（2 组）")).toBeInTheDocument();

    const articles = await within(section).findAllByRole("article");
    const similar = articles[0];
    expect(within(similar).getByText("高相似")).toBeInTheDocument();
    expect(within(similar).getByText("2 个文件 · 72.0 KB · 相似度 92%")).toBeInTheDocument();
    expect(within(similar).getByText("合同_v2.docx")).toBeInTheDocument();
    expect(within(similar).getAllByRole("button", { name: /打开/ })).toHaveLength(2);
    expect(
      within(similar).getAllByRole("button", { name: /在资源管理器中显示/ }),
    ).toHaveLength(2);

    // 硬约束：页面上不存在任何删除/清理/移动类按钮。
    expect(screen.queryByRole("button", { name: /删除|清理|移动/ })).toBeNull();

    await user.click(within(similar).getAllByRole("button", { name: /打开/ })[0]);
    await waitFor(() =>
      expect(openLocalFile).toHaveBeenCalledWith("C:/资料/合同_v2.docx"),
    );
    await user.click(
      within(similar).getAllByRole("button", { name: /在资源管理器中显示/ })[1],
    );
    await waitFor(() =>
      expect(revealInExplorer).toHaveBeenCalledWith("C:/资料/旧版/合同_v1.docx"),
    );
  });

  it("filters groups by kind chip", async () => {
    const user = userEvent.setup();
    const listDuplicateGroups = vi.fn(async () => groupsPage());
    render(<DuplicatesPage api={buildApi({ listDuplicateGroups })} />);
    await screen.findByRole("region", { name: "重复分组" });

    await user.click(screen.getByRole("button", { name: "文本相同" }));
    await waitFor(() =>
      expect(listDuplicateGroups).toHaveBeenCalledWith("TEXT_SAME", 1, 20),
    );
    await user.click(screen.getByRole("button", { name: "全部" }));
    await waitFor(() => expect(listDuplicateGroups).toHaveBeenCalledWith(undefined, 1, 20));
  });

  it("pages through groups", async () => {
    const user = userEvent.setup();
    const listDuplicateGroups = vi.fn(async () =>
      groupsPage({ total: 27 }),
    );
    render(<DuplicatesPage api={buildApi({ listDuplicateGroups })} />);
    await screen.findByRole("region", { name: "重复分组" });
    // 第 1 页（20 条/页）装不下 27 组 → 下一页可用，上一页禁用。
    expect(screen.getByRole("button", { name: /上一页/ })).toBeDisabled();

    await user.click(screen.getByRole("button", { name: /下一页/ }));
    await waitFor(() => expect(listDuplicateGroups).toHaveBeenCalledWith(undefined, 2, 20));
    expect(screen.getByRole("button", { name: /上一页/ })).toBeEnabled();
  });

  it("marks partial results when the run was cancelled", async () => {
    render(
      <DuplicatesPage
        api={buildApi({
          getDuplicateScan: async () => status({ state: "CANCELLED", finished_at: "x", group_count: 1 }),
          listDuplicateGroups: async () => groupsPage({ run_state: "CANCELLED" }),
        })}
      />,
    );
    expect(await screen.findByText("已停止·部分结果")).toBeInTheDocument();
    expect(screen.getByText("已取消")).toBeInTheDocument();
  });

  it("shows the clean result card when no duplicates were found", async () => {
    render(
      <DuplicatesPage
        api={buildApi({
          getDuplicateScan: async () =>
            status({ state: "COMPLETED", total_files: 120, processed_files: 120, group_count: 0 }),
          listDuplicateGroups: async () =>
            groupsPage({ items: [], total: 0, run_state: "COMPLETED" }),
        })}
      />,
    );
    expect(await screen.findByText("没有发现重复文档")).toBeInTheDocument();
    expect(screen.queryByRole("article")).toBeNull();
  });

  it("surfaces scan failure as an alert", async () => {
    render(
      <DuplicatesPage
        api={buildApi({
          getDuplicateScan: async () =>
            status({ state: "FAILED", error: "扫描线程异常终止。" }),
        })}
      />,
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("扫描线程异常终止。");
  });
});
