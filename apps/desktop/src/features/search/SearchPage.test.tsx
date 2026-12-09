import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import { SearchPage, type SearchApi } from "./SearchPage";

const api: SearchApi = {
  listKnowledgeBases: async () => [{ id: "kb-1", name: "工作", color: "blue", created_at: "now", document_count: 1 }],
  search: async () => ({
    items: [{ chunk_id: "chunk-1", document_id: "document-1", knowledge_base_id: "kb-1", filename: "合同.html", highlighted_snippet: '<img src=x onerror="alert(1)">付款期限三十天', locators: [{ kind: "paragraph", value: "12" }], score: 0.9, match_kind: "exact" }],
    total: 1,
    page: 1,
    page_size: 20,
    semantic_available: false,
  }),
  getSource: async () => ({ document_id: "document-1", chunk_id: "chunk-1", filename: "合同.html", media_type: "text/html", text: "付款期限三十天", locators: [] }),
  getSourcePath: async () => "C:\\资料\\合同.html",
  revealInExplorer: async () => undefined,
  openSourceFile: async () => undefined,
};

describe("SearchPage", () => {
  it("renders snippets as text and explains semantic fallback", async () => {
    const user = userEvent.setup();
    const { container } = render(<SearchPage api={api} />);
    await screen.findByText("工作");
    await user.type(screen.getByRole("searchbox", { name: "搜索文档" }), "付款期限");
    await user.click(screen.getByRole("button", { name: "搜索" }));

    expect(await screen.findByText("当前使用关键词搜索，本地 AI 不可用。" )).toBeInTheDocument();
    expect(screen.getByText(/<img src=x/)).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    await user.click(screen.getByRole("button", { name: "查看合同.html的原文" }));
    expect(await screen.findByRole("complementary", { name: "原文查看器" })).toHaveTextContent("付款期限三十天");
  });
});

describe("SearchPage local files", () => {
  it("shows local file matches and opens them on click", async () => {
    const user = userEvent.setup();
    const openLocalFile = vi.fn().mockResolvedValue(undefined);
    const localApi: SearchApi = {
      ...api,
      searchLocalFiles: async () => ({
        query: "合同",
        items: [
          {
            path: "C:/资料/合同2024.txt",
            name: "合同2024.txt",
            parent_path: "C:/资料",
            extension: ".txt",
            size_bytes: 12,
            modified_ns: 0,
            importable: false,
            already_imported: false,
            match_kind: "name" as const,
          },
        ],
      }),
      openLocalFile,
    };
    render(<SearchPage api={localApi} />);

    const input = screen.getByLabelText("搜索文档");
    await user.type(input, "合同");
    await user.click(screen.getByRole("button", { name: "搜索" }));

    const openButton = await screen.findByRole("button", { name: /合同2024\.txt/ });
    await user.click(openButton);
    expect(openLocalFile).toHaveBeenCalledWith("C:/资料/合同2024.txt");
  });
});

describe("SearchPage selection hand-off", () => {
  it("runs initialQuery automatically once libraries are ready and consumes it", async () => {
    const search = vi.fn(api.search);
    const onInitialQueryConsumed = vi.fn();
    const selectionApi: SearchApi = { ...api, search };
    render(
      <SearchPage
        api={selectionApi}
        initialQuery="付款期限"
        onInitialQueryConsumed={onInitialQueryConsumed}
      />,
    );

    await waitFor(() => expect(search).toHaveBeenCalledTimes(1));
    expect(search).toHaveBeenCalledWith(
      expect.objectContaining({ query: "付款期限" }),
    );
    expect(onInitialQueryConsumed).toHaveBeenCalledTimes(1);
    await screen.findByText("当前使用关键词搜索，本地 AI 不可用。");
  });

  it("shows the capture-failure notice as an inline message", () => {
    render(<SearchPage api={api} notice="没有取到选中的文字：请先选中文字再按快捷键。" />);
    expect(
      screen.getByText("没有取到选中的文字：请先选中文字再按快捷键。"),
    ).toBeInTheDocument();
  });
});
