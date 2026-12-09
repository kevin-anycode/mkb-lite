import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import { QuickSearchPage, type QuickSearchApi } from "./QuickSearchPage";

function makeApi() {
  const openLocalFile = vi.fn(async () => undefined);
  const revealInExplorer = vi.fn(async () => undefined);
  const getSourcePath = vi.fn(async () => "C:\\资料\\b.pdf");
  const searchLocalFiles = vi.fn(async () => ({
    query: "ruanz",
    items: [
      {
        path: "D:\\资料\\a.docx",
        name: "a.docx",
        parent_path: "D:\\资料",
        extension: "docx",
        size_bytes: 1,
        modified_ns: 1,
        importable: true,
        already_imported: false,
        match_kind: "name" as const,
      },
    ],
  }));
  const search = vi.fn(async () => ({
    items: [
      {
        chunk_id: "chunk-1",
        document_id: "doc-1",
        knowledge_base_id: "kb-1",
        filename: "b.pdf",
        highlighted_snippet: "<em>ruanz</em> 命中内容",
        locators: [],
        score: 1,
        match_kind: "exact" as const,
      },
    ],
    total: 1,
    page: 1,
    page_size: 20,
    semantic_available: false,
  }));
  const api = {
    listKnowledgeBaseIds: async () => ["kb-1"],
    listKnowledgeBases: async () => [],
    searchLocalFiles,
    search,
    getSource: async () => ({
      document_id: "doc-1",
      chunk_id: "chunk-1",
      filename: "b.pdf",
      media_type: "application/pdf",
      text: "原文",
      locators: [],
    }),
    getSourcePath,
    revealInExplorer,
    openSourceFile: async () => undefined,
    openLocalFile,
  };
  return {
    api: api as unknown as QuickSearchApi,
    getSourcePath,
    revealInExplorer,
    openLocalFile,
    searchLocalFiles,
    search,
  };
}

describe("QuickSearchPage", () => {
  it("labels both result groups and reveals each file location", async () => {
    const user = userEvent.setup();
    const { api, getSourcePath, revealInExplorer, openLocalFile, searchLocalFiles, search } =
      makeApi();
    render(<QuickSearchPage api={api} />);

    await user.type(screen.getByRole("textbox", { name: "快速搜索" }), "ruanz");

    expect(await screen.findByText("本地文件")).toBeInTheDocument();
    expect(screen.getByText("本机文件")).toBeInTheDocument();
    expect(screen.getByText("文件内容")).toBeInTheDocument();
    expect(screen.getByText("文件库内容")).toBeInTheDocument();
    // 两组结果各请求 20 条（后端上限内），超出窗口高度靠结果区滚动
    await waitFor(() =>
      expect(searchLocalFiles).toHaveBeenCalledWith("ruanz", 20),
    );
    expect(search).toHaveBeenCalledWith({
      query: "ruanz",
      knowledge_base_ids: ["kb-1"],
      page_size: 20,
    });

    await user.click(screen.getByRole("button", { name: "打开 a.docx 所在文件夹" }));
    expect(revealInExplorer).toHaveBeenCalledWith("D:\\资料\\a.docx");

    await user.click(screen.getByRole("button", { name: "打开 b.pdf 的文件位置" }));
    await waitFor(() => expect(getSourcePath).toHaveBeenCalledWith("doc-1"));
    expect(revealInExplorer).toHaveBeenCalledWith("C:\\资料\\b.pdf");

    await user.click(screen.getByRole("button", { name: "打开a.docx" }));
    expect(openLocalFile).toHaveBeenCalledWith("D:\\资料\\a.docx");
  });

  it("shows a clear error when the source location cannot be resolved", async () => {
    const user = userEvent.setup();
    const { api } = makeApi();
    api.getSourcePath = async () => {
      throw new Error("gone");
    };
    render(<QuickSearchPage api={api} />);
    await user.type(screen.getByRole("textbox", { name: "快速搜索" }), "ruanz");
    const reveal = await screen.findByRole("button", { name: "打开 b.pdf 的文件位置" });
    await user.click(reveal);
    expect(await screen.findByText("无法打开文件位置，源文件可能已被移动或删除。")).toBeInTheDocument();
  });
});