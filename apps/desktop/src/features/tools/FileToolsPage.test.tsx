import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type {
  RenameApplyResult,
  RenameOperationSummary,
  RenamePreview,
  RenameRule,
  RenameUndoResult,
  ScanCorrectionResult,
  ToolResult,
} from "../../api/types";
import type { FileToolsApi } from "./FileToolsPage";
import { FileToolsPage } from "./FileToolsPage";

const result: ToolResult = {
  id: "tool-1",
  tool: "merge_pdf",
  output_path: "C:\\MKB\\toolbox\\汇总.pdf",
  output_name: "汇总.pdf",
  size_bytes: 2048,
  message: "已合并 2 个 PDF。原文件未改动。",
  created_at: "2026-10-22T02:00:00Z",
};

const scanResult: ScanCorrectionResult = {
  job: {
    ...result,
    id: "tool-scan",
    tool: "scan_correct",
    output_path: "C:\\MKB\\toolbox\\扫描件-纠错.txt",
    output_name: "扫描件-纠错.txt",
    message: "已识别 20 字，修正 1 行；原文件未改动。",
  },
  source_kind: "image",
  page_count: 1,
  processed_pages: 1,
  correction: {
    original_text: "这 是 己经 测试",
    corrected_text: "这是已经测试",
    changes: [
      {
        line: 1,
        before: "这 是 己经 测试",
        after: "这是已经测试",
        kinds: ["whitespace", "common_error"],
      },
    ],
    stats: {
      lines: 1,
      changed_lines: 1,
      characters_before: 20,
      characters_after: 18,
      kinds: { whitespace: 1, common_error: 1 },
    },
  },
};

const renamePreview: RenamePreview = {
  items: [
    {
      source_path: "C:\\资料\\a.txt",
      original_name: "a.txt",
      new_name: "归档_a_01.txt",
      status: "ready",
      reason: "",
    },
    {
      source_path: "C:\\资料\\b.txt",
      original_name: "b.txt",
      new_name: "归档_b_02.txt",
      status: "ready",
      reason: "",
    },
  ],
  ready_count: 2,
  unchanged_count: 0,
  conflict_count: 0,
  invalid_count: 0,
  can_apply: true,
};

const renameApplied: RenameApplyResult = {
  rename_id: "rename-1",
  renamed_count: 2,
  skipped_count: 0,
  failed_count: 0,
  items: [],
  message: "已重命名 2 个文件，可在下方撤销本次重命名。",
};

const renameUndo: RenameUndoResult = {
  rename_id: "rename-1",
  restored_count: 2,
  skipped_count: 0,
  items: [],
  message: "已恢复 2 个文件名。",
};

const renameHistory: RenameOperationSummary[] = [
  {
    id: "rename-2",
    created_at: "2026-10-27T11:47:10+08:00",
    undone: false,
    file_count: 3,
    folder: "C:\\资料",
    names: ["归档_a_01.txt", "归档_b_02.txt", "归档_c_03.txt"],
  },
  {
    id: "rename-1",
    created_at: "2026-10-26T18:00:00+08:00",
    undone: true,
    file_count: 2,
    folder: "C:\\资料",
    names: ["旧_a.txt", "旧_b.txt"],
  },
];

function makeApi(overrides: Partial<FileToolsApi> = {}): FileToolsApi {
  return {
    mergePdfs: vi.fn().mockResolvedValue(result),
    listToolResults: async () => [result],
    openLocalFile: vi.fn().mockResolvedValue(undefined),
    revealInExplorer: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
}

beforeEach(() => {
  localStorage.clear();
});

describe("FileToolsPage", () => {
  it("merges selected PDFs and shows the output", async () => {
    const user = userEvent.setup();
    const mergePdfs = vi.fn().mockResolvedValue(result);
    render(
      <FileToolsPage
        api={makeApi({ mergePdfs })}
        onPickFiles={async () => ["C:\\资料\\a.pdf", "C:\\资料\\b.pdf"]}
      />,
    );

    await user.click(screen.getByRole("button", { name: "选择文件" }));
    expect(await screen.findByText("a.pdf 等 2 个文件")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "开始处理" }));
    await waitFor(() =>
      expect(mergePdfs).toHaveBeenCalledWith(
        ["C:\\资料\\a.pdf", "C:\\资料\\b.pdf"],
        "",
      ),
    );

    expect((await screen.findAllByText("汇总.pdf")).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/原文件未改动/).length).toBeGreaterThan(0);
  });

  it("corrects a scanned image and shows the changes", async () => {
    const user = userEvent.setup();
    const correctScan = vi.fn().mockResolvedValue(scanResult);
    render(
      <FileToolsPage
        api={makeApi({ correctScan })}
        onPickFiles={async () => ["C:\\资料\\扫描.png"]}
      />,
    );

    await user.click(screen.getByRole("button", { name: /扫描件纠错/ }));
    await user.click(screen.getByRole("button", { name: "选择文件" }));
    await user.click(screen.getByRole("button", { name: "识别并纠错" }));

    await waitFor(() =>
      expect(correctScan).toHaveBeenCalledWith("C:\\资料\\扫描.png", "", []),
    );
    expect(await screen.findByLabelText("纠错后的文字")).toHaveValue(
      "这是已经测试",
    );
    expect(screen.getByText(/修正 1 行/)).toBeInTheDocument();
    expect(screen.getByText("查看 1 处修正")).toBeInTheDocument();
  });

  it("passes the custom word list to the scan correction", async () => {
    const user = userEvent.setup();
    const correctScan = vi.fn().mockResolvedValue(scanResult);
    render(
      <FileToolsPage
        api={makeApi({ correctScan })}
        onPickFiles={async () => ["C:\\资料\\扫描.png"]}
      />,
    );

    await user.click(screen.getByRole("button", { name: /扫描件纠错/ }));
    await user.click(screen.getByRole("button", { name: "选择文件" }));
    await user.type(
      screen.getByPlaceholderText(/每行一条/),
      "己经=已经{enter}某公司={enter}# 注释行不生效",
    );
    expect(screen.getByText(/已启用 2 条自定义规则/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "识别并纠错" }));

    await waitFor(() =>
      expect(correctScan).toHaveBeenCalledWith("C:\\资料\\扫描.png", "", [
        { wrong: "己经", right: "已经" },
        { wrong: "某公司", right: "" },
      ]),
    );
    await waitFor(() =>
      expect(localStorage.getItem("mkb.tools.scan-rules")).toContain("己经=已经"),
    );
  });

  it("previews, applies and undoes batch rename", async () => {
    const user = userEvent.setup();
    const previewBatchRename = vi.fn().mockResolvedValue(renamePreview);
    const applyBatchRename = vi.fn().mockResolvedValue(renameApplied);
    const undoBatchRename = vi.fn().mockResolvedValue(renameUndo);
    render(
      <FileToolsPage
        api={makeApi({
          previewBatchRename,
          applyBatchRename,
          undoBatchRename,
        })}
        onPickFiles={async () => ["C:\\资料\\a.txt", "C:\\资料\\b.txt"]}
      />,
    );

    await user.click(screen.getByRole("button", { name: /批量重命名/ }));
    await user.click(screen.getByRole("button", { name: "选择文件" }));
    await user.type(screen.getByPlaceholderText("例如：2026_"), "归档_");
    await user.click(screen.getByRole("button", { name: "预览新名称" }));

    await waitFor(() =>
      expect(previewBatchRename).toHaveBeenCalledWith(
        ["C:\\资料\\a.txt", "C:\\资料\\b.txt"],
        expect.objectContaining({ prefix: "归档_" }) as RenameRule,
      ),
    );
    expect(await screen.findByText("归档_a_01.txt")).toBeInTheDocument();
    expect(screen.getByText("可重命名 2")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "确认重命名" }));
    const dialog = screen.getByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "确认重命名" }));

    await waitFor(() => expect(applyBatchRename).toHaveBeenCalled());
    expect(
      await screen.findByText(/已重命名 2 个文件/),
    ).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: "撤销本次重命名" }),
    );
    await waitFor(() =>
      expect(undoBatchRename).toHaveBeenCalledWith("rename-1"),
    );
    expect(await screen.findByText("已恢复 2 个文件名。")).toBeInTheDocument();
  });

  it("shows recent outputs", async () => {
    render(<FileToolsPage api={makeApi()} />);
    expect(await screen.findByText("最近处理")).toBeInTheDocument();
    expect(screen.getAllByText("汇总.pdf").length).toBeGreaterThan(0);
  });

  it("lists recent renames and undoes one from history", async () => {
    const user = userEvent.setup();
    const undoBatchRename = vi.fn().mockResolvedValue(renameUndo);
    const listBatchRenameOperations = vi.fn().mockResolvedValue(renameHistory);
    render(
      <FileToolsPage
        api={makeApi({ undoBatchRename, listBatchRenameOperations })}
      />,
    );

    await user.click(screen.getByRole("button", { name: /批量重命名/ }));

    const history = await screen.findByLabelText("最近重命名");
    expect(within(history).getByText("3 个文件", { exact: false })).toBeInTheDocument();
    expect(within(history).getByText("已撤销")).toBeInTheDocument();
    expect(within(history).getAllByText("归档_a_01.txt、归档_b_02.txt、归档_c_03.txt", { exact: false }).length)
      .toBeGreaterThan(0);

    const undoButton = within(history).getByRole("button", { name: /撤销/ });
    await user.click(undoButton);

    await waitFor(() =>
      expect(undoBatchRename).toHaveBeenCalledWith("rename-2"),
    );
    await waitFor(() =>
      expect(listBatchRenameOperations.mock.calls.length).toBeGreaterThan(1),
    );
  });
});
