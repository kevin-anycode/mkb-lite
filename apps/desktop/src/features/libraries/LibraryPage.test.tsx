import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import type { DocumentPage, DocumentScanStatus, Job, KnowledgeBase, ScanResult } from "../../api/types";
import { LibraryPage, type LibraryApi } from "./LibraryPage";

// docx 渲染库在 jsdom 里无法真实解析，只验证组件接到了渲染调用。
vi.mock("docx-preview", () => ({ renderAsync: vi.fn().mockResolvedValue(undefined) }));

const library: KnowledgeBase = {
  id: "kb-1",
  name: "工作资料",
  color: "spruce",
  created_at: "2026-09-23T00:00:00Z",
  document_count: 2,
};

const emptyDocuments: DocumentPage = { items: [], total: 0, page: 1, page_size: 20 };
const pendingJob: Job = {
  id: "job-1",
  knowledge_base_id: "kb-1",
  status: "PENDING",
  total_items: 2,
  succeeded_items: 0,
  failed_items: 0,
};

function documentRow(id: string, filename: string, mediaType = "application/pdf") {
  return {
    id,
    knowledge_base_id: "kb-1",
    filename,
    path: `C:\\资料\\${filename}`,
    media_type: mediaType,
    size_bytes: 2048,
    modified_ns: 0,
    updated_at: "2026-09-24T00:00:00Z",
    status: "READY",
  };
}

function fakeApi(documents: DocumentPage[] = [emptyDocuments]): LibraryApi & { calls: string[]; deleted: string[] } {
  const calls: string[] = [];
  const deleted: string[] = [];
  const scanResult: ScanResult = {
    roots: ["C:\\Users\\demo\\Documents"],
    items: [
      { path: "C:\\Users\\demo\\Documents\\合同.pdf", size_bytes: 2048, modified_ns: 1_700_000_000_000_000_000, already_imported: false },
      { path: "C:\\Users\\demo\\Documents\\笔记.txt", size_bytes: 128, modified_ns: 1_700_000_000_000_000_000, already_imported: false },
      { path: "C:\\Users\\demo\\Documents\\旧资料.docx", size_bytes: 512, modified_ns: 1_700_000_000_000_000_000, already_imported: true },
    ],
    skipped_files: 12,
    skipped_folders: 3,
    skipped_reasons: { temporary_file: 8, log_content: 4 },
  };
  let scanState: DocumentScanStatus["state"] = "IDLE";
  const scanStatus = (overrides: Partial<DocumentScanStatus> = {}): DocumentScanStatus => ({
    run_id: scanState === "IDLE" ? null : "run-1",
    state: scanState,
    roots: [],
    scanned_files: 0,
    kept_files: 0,
    started_at: null,
    finished_at: null,
    error: null,
    result: null,
    ...overrides,
  });
  return {
    calls,
    deleted,
    listKnowledgeBases: async () => [library],
    listDocuments: async (_id, page = 1) => {
      const hit = documents.find((item) => item.page === page);
      if (!hit) throw new Error(`unexpected page ${page}`);
      return hit;
    },
    createKnowledgeBase: async (name) => ({ ...library, id: "kb-2", name }),
    renameKnowledgeBase: async (_id, name) => ({ ...library, name }),
    deleteKnowledgeBase: async () => undefined,
    enqueueImport: async (_id, paths) => {
      calls.push(...paths);
      return pendingJob;
    },
    listJobs: async () => ({ items: [{ ...pendingJob, status: "COMPLETED" as const }], total: 1, page: 1, page_size: 20 }),
    getDocumentContent: async (documentId) => ({
      document_id: documentId,
      filename: "合同.pdf", path: "C:\\资料\\合同.pdf",
      media_type: "application/pdf",
      size_bytes: 2048,
      chunks: [{ ordinal: 0, text: "合同编号 HT-2026-099，交付日期 2026-11-15。", locators: [] }],
    }),
    deleteDocument: async (documentId) => {
      deleted.push(documentId);
    },
    getSourcePath: async () => "C:\\资料\\合同.pdf",
    revealInExplorer: async () => undefined,
    openSourceFile: async () => undefined,
    listScanRoots: async () => ({
      items: [{ label: "文档", path: "C:\\Users\\demo\\Documents" }],
      drives: [{ path: "D:\\", total_bytes: 500_000_000_000, free_bytes: 120_000_000_000 }],
    }),
    scanDocuments: async () => scanResult,
    startDocumentScan: async () => {
      scanState = "COMPLETED";
      return scanStatus({ state: "SCANNING", scanned_files: 128 });
    },
    getDocumentScan: async () => scanState === "COMPLETED"
      ? scanStatus({
        state: "COMPLETED",
        kept_files: scanResult.items.length,
        finished_at: "2026-10-23T10:00:00Z",
        result: scanResult,
      })
      : scanStatus({ state: "IDLE" }),
    cancelDocumentScan: async () => scanStatus({ state: "CANCELLED", finished_at: "2026-10-23T10:00:00Z" }),
    listImportRoots: async () => [],
    removeImportRoot: async () => undefined,
  };
}

describe("LibraryPage", () => {
  it("shows a monitored folder and lets the user stop watching it", async () => {
    const user = userEvent.setup();
    const api = fakeApi();
    api.listImportRoots = async () => [{ id: "root-1", knowledge_base_id: library.id, path: "C:\\资料", recursive: true, watch_mode: "events_with_scan", last_error: null }];
    const remove = vi.fn().mockResolvedValue(undefined);
    api.removeImportRoot = remove;
    render(<LibraryPage api={api} onOpenTasks={() => undefined} onPickDirectory={async () => null} onPickFiles={async () => []} />);
    expect(await screen.findByText("C:\\资料")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "停止监测 C:\\资料" }));
    expect(remove).toHaveBeenCalledWith("root-1");
  });
  it("shows knowledge bases and imports several selected files", async () => {
    const user = userEvent.setup();
    const api = fakeApi();
    render(
      <LibraryPage
        api={api}
        onOpenTasks={() => undefined}
        onPickDirectory={async () => null}
        onPickFiles={async () => ["C:\\资料\\合同.pdf", "C:\\资料\\报价.docx"]}
      />,
    );

    const list = await screen.findByRole("complementary", { name: "文件库列表" });
    expect(await within(list).findByText("工作资料")).toBeInTheDocument();
    expect(screen.getByText("2 个文档")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "导入文件" }));

    await waitFor(() => expect(api.calls).toEqual(["C:\\资料\\合同.pdf", "C:\\资料\\报价.docx"]));
    expect(screen.getByRole("status")).toHaveTextContent("已加入导入队列");
  });

  it("creates and renames a knowledge base with labeled forms", async () => {
    const user = userEvent.setup();
    const api = fakeApi();
    render(
      <LibraryPage
        api={api}
        onOpenTasks={() => undefined}
        onPickDirectory={async () => null}
        onPickFiles={async () => []}
      />,
    );

    const list = await screen.findByRole("complementary", { name: "文件库列表" });
    await within(list).findByText("工作资料");
    await user.click(screen.getByRole("button", { name: "新建文件库" }));
    await user.type(screen.getByRole("textbox", { name: "文件库名称" }), "家庭档案");
    await user.click(screen.getByRole("button", { name: "创建" }));
    expect(await within(list).findByText("家庭档案")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "重命名家庭档案" }));
    const renameInput = screen.getByRole("textbox", { name: "新名称" });
    await user.clear(renameInput);
    await user.type(renameInput, "家庭资料");
    await user.click(screen.getByRole("button", { name: "保存名称" }));
    expect(await within(list).findByText("家庭资料")).toBeInTheDocument();
  });
});

describe("LibraryPage document actions", () => {
  const singleDocument: DocumentPage = {
    items: [documentRow("doc-1", "合同.pdf")],
    total: 1,
    page: 1,
    page_size: 20,
  };

  it("previews document content in a dialog", async () => {
    const user = userEvent.setup();
    const api = fakeApi([singleDocument]);
    render(
      <LibraryPage
        api={api}
        onOpenTasks={() => undefined}
        onPickDirectory={async () => null}
        onPickFiles={async () => []}
      />,
    );

    await screen.findByText("合同.pdf");
    await user.click(screen.getByRole("button", { name: "预览合同.pdf" }));

    const preview = await screen.findByRole("dialog", { name: "文档预览" });
    expect(within(preview).getByText("合同.pdf")).toBeInTheDocument();
    // PDF 走原格式内嵌预览：iframe 指向带鉴权的文件流接口。
    const frame = within(preview).getByTitle("PDF 原格式预览");
    expect(frame.getAttribute("src")).toContain("/v1/sources/doc-1/file");
    expect(within(preview).getByRole("button", { name: /用系统程序打开/ })).toBeInTheDocument();
  });

  it("previews docx with the original-format renderer", async () => {
    const user = userEvent.setup();
    const documents: DocumentPage = {
      items: [documentRow("doc-2", "员工手册.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")],
      total: 1,
      page: 1,
      page_size: 20,
    };
    const base = fakeApi([documents]);
    const api: LibraryApi & { calls: string[]; deleted: string[] } = {
      ...base,
      getDocumentContent: async (documentId) => ({
        document_id: documentId,
        filename: "员工手册.docx",
        media_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        size_bytes: 8,
        chunks: [],
      }),
    };
    render(<LibraryPage api={api} onOpenTasks={() => undefined} onPickDirectory={async () => null} onPickFiles={async () => []} />);

    await screen.findByText("员工手册.docx");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: true, arrayBuffer: async () => new ArrayBuffer(8) }),
    );
    await user.click(screen.getByRole("button", { name: "预览员工手册.docx" }));

    const preview = await screen.findByRole("dialog", { name: "文档预览" });
    await waitFor(() =>
      expect(preview.querySelector(".preview-original [data-format='docx']")).not.toBeNull(),
    );
    vi.unstubAllGlobals();
  });

  it("removes a document from the library but keeps the original file", async () => {
    const user = userEvent.setup();
    const api = fakeApi([singleDocument, emptyDocuments]);
    render(
      <LibraryPage
        api={api}
        onOpenTasks={() => undefined}
        onPickDirectory={async () => null}
        onPickFiles={async () => []}
      />,
    );

    await screen.findByText("合同.pdf");
    await user.click(screen.getByRole("button", { name: "从文件库移除合同.pdf" }));
    await user.click(screen.getByRole("button", { name: "确认移除" }));

    expect(await screen.findByRole("status")).toHaveTextContent("原始文件不受影响");
    expect(api.deleted).toEqual(["doc-1"]);
  });

  it("scans the computer, shows paths with imported markers, and imports only selected files", async () => {
    const user = userEvent.setup();
    const api = fakeApi([singleDocument]);
    const reveal = vi.fn(async () => undefined);
    api.revealInExplorer = reveal;
    render(
      <LibraryPage
        api={api}
        onOpenTasks={() => undefined}
        onPickDirectory={async () => null}
        onPickFiles={async () => []}
      />,
    );

    await screen.findByText("合同.pdf");
    await user.click(screen.getByRole("button", { name: "扫描本机文档" }));
    const dialog = await screen.findByRole("dialog", { name: "扫描本机文档" });
    expect(within(dialog).getByText("文档")).toBeInTheDocument();
    expect(within(dialog).getByText(/D:（剩余/)).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: "开始扫描" }));
    expect(await within(dialog).findByText("正在后台扫描…")).toBeInTheDocument();
    // 扫描中工具栏按钮的放大镜进入转动状态，关掉弹窗也能看出还在扫。
    await waitFor(() => expect(screen.getByRole("button", { name: "扫描本机文档" }).querySelector(".scan-launch-icon")).toHaveClass("is-scanning"));
    expect(await within(dialog).findByText("合同.pdf", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(within(dialog).getByText("旧资料.docx")).toBeInTheDocument();
    expect(within(dialog).getAllByText("C:\\Users\\demo\\Documents\\").length).toBeGreaterThan(0);
    expect(within(dialog).getByText("已导入")).toBeInTheDocument();
    expect(within(dialog).getByText(/2 个新文档、1 个已导入/)).toBeInTheDocument();
    expect(within(dialog).getByText(/已自动跳过 12 个临时、日志或隐藏文件、3 个缓存或系统文件夹/)).toBeInTheDocument();

    // 点扫描结果里的文件名：在资源管理器里定位原文件，方便先看看内容再决定是否导入。
    await user.click(within(dialog).getByRole("button", { name: "在文件夹中显示 合同.pdf" }));
    expect(reveal).toHaveBeenCalledWith("C:\\Users\\demo\\Documents\\合同.pdf");

    // 已导入的默认不勾选：导入按钮只提交选中的两个新文档。
    await user.click(within(dialog).getByRole("button", { name: /导入选中的 2 个文档/ }));
    await waitFor(() =>
      expect(api.calls).toEqual([
        "C:\\Users\\demo\\Documents\\合同.pdf",
        "C:\\Users\\demo\\Documents\\笔记.txt",
      ]),
    );
  });

  it("shows the scanning animation when a background scan is already running", async () => {
    const api = fakeApi([singleDocument]);
    api.getDocumentScan = async () => ({
      run_id: "run-9",
      state: "SCANNING",
      roots: [],
      scanned_files: 12,
      kept_files: 3,
      started_at: null,
      finished_at: null,
      error: null,
      result: null,
    });
    render(
      <LibraryPage
        api={api}
        onOpenTasks={() => undefined}
        onPickDirectory={async () => null}
        onPickFiles={async () => []}
      />,
    );

    await screen.findByText("合同.pdf");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "扫描本机文档" }).querySelector(".scan-launch-icon")).toHaveClass("is-scanning"),
    );
    expect(screen.getByRole("button", { name: "扫描本机文档" })).toHaveAttribute("title", "正在后台扫描，点此查看进度");
  });

  it("uploads dropped files from anywhere in the window", async () => {
    const api = fakeApi([singleDocument]);
    render(
      <LibraryPage
        api={api}
        onOpenTasks={() => undefined}
        onPickDirectory={async () => null}
        onPickFiles={async () => []}
        onUploadFiles={async () => ["C:\\managed\\拖入的资料.docx"]}
      />,
    );

    await screen.findByText("合同.pdf");
    // 用户把文件拖到窗口任意位置松手：drop 事件落在 document 上。
    const file = new File(["dropped"], "拖入的资料.docx");
    const dataTransfer = { files: [file] };
    fireEvent.dragEnter(document, { dataTransfer });
    fireEvent.drop(document, { dataTransfer });

    await waitFor(() => expect(api.calls).toEqual(["C:\\managed\\拖入的资料.docx"]));
    expect(await screen.findByRole("status")).toHaveTextContent("已上传 1 个文件");
  });
});

describe("LibraryPage pagination", () => {
  const pageOne: DocumentPage = {
    items: Array.from({ length: 20 }, (_, index) => ({
      id: `doc-${index}`,
      knowledge_base_id: "kb-1",
      filename: `文档-${String(index + 1).padStart(2, "0")}.pdf`,
      path: "C:\\资料\\合同.pdf",
      media_type: "application/pdf",
      size_bytes: 1024,
      modified_ns: 0,
      updated_at: "2026-09-24T00:00:00Z",
      status: "READY",
    })),
    total: 27,
    page: 1,
    page_size: 20,
  };
  const pageTwo: DocumentPage = {
    items: Array.from({ length: 7 }, (_, index) => ({
      id: `doc-${index + 20}`,
      knowledge_base_id: "kb-1",
      filename: `文档-${String(index + 21).padStart(2, "0")}.pdf`,
      path: "C:\\资料\\合同.pdf",
      media_type: "application/pdf",
      size_bytes: 1024,
      modified_ns: 0,
      updated_at: "2026-09-24T00:00:00Z",
      status: "READY",
    })),
    total: 27,
    page: 2,
    page_size: 20,
  };

  it("pages the document list and loads the second page on demand", async () => {
    const user = userEvent.setup();
    const api = fakeApi([pageOne, pageTwo]);
    render(
      <LibraryPage
        api={api}
        onOpenTasks={() => undefined}
        onPickDirectory={async () => null}
        onPickFiles={async () => []}
      />,
    );

    expect(await screen.findByText("文档-01.pdf")).toBeInTheDocument();
    expect(screen.queryByText("文档-21.pdf")).not.toBeInTheDocument();
    expect(screen.getByText("第 1–20 个文档，共 27 个文档 · 第 1 / 2 页")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "下一页" }));
    expect(await screen.findByText("文档-21.pdf")).toBeInTheDocument();
    expect(screen.queryByText("文档-01.pdf")).not.toBeInTheDocument();
    expect(screen.getByText("第 21–27 个文档，共 27 个文档 · 第 2 / 2 页")).toBeInTheDocument();

    expect(screen.getByRole("button", { name: "下一页" })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "上一页" }));
    expect(await screen.findByText("文档-01.pdf")).toBeInTheDocument();
  });
});
