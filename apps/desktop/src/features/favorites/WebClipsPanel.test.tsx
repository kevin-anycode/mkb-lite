import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import { WebClipsPanel } from "./WebClipsPanel";
import { buildBookmarklet } from "./bookmarklet";

const clip = {
  id: "clip-1",
  url: "https://example.com/post/1",
  url_key: "https://example.com/post/1",
  title: "本地知识库选型指南",
  knowledge_base_id: "kb-1",
  file_name: "本地知识库选型指南-abc12345.md",
  file_path: "C:/data/uploads/web-clips/本地知识库选型指南-abc12345.md",
  created_at: "2026-10-09T08:00:00Z",
};

function makeApi(overrides: Partial<Record<string, unknown>> = {}) {
  return {
    listWebClips: vi.fn().mockResolvedValue({
      items: [clip],
      total: 1,
      page: 1,
      page_size: 20,
    }),
    createWebClip: vi.fn().mockResolvedValue({ clip, duplicate: false }),
    removeWebClip: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
}

describe("WebClipsPanel", () => {
  it("lists saved clips with source links", async () => {
    render(<WebClipsPanel api={makeApi()} origin="http://127.0.0.1:7490" token="tok" />);
    expect(await screen.findByText("本地知识库选型指南")).toBeInTheDocument();
    const sourceLink = screen.getByRole("link", { name: "打开原网页 本地知识库选型指南" });
    expect(sourceLink).toHaveAttribute("href", "https://example.com/post/1");
  });

  it("clips a pasted URL and surfaces the duplicate notice", async () => {
    const user = userEvent.setup();
    const api = makeApi({
      createWebClip: vi.fn().mockResolvedValue({ clip, duplicate: true }),
    });
    render(<WebClipsPanel api={api} origin="http://127.0.0.1:7490" token="tok" />);
    await screen.findByText("本地知识库选型指南");
    await user.type(screen.getByLabelText("粘贴网页地址"), "https://example.com/post/1");
    await user.click(screen.getByRole("button", { name: "收藏网页" }));
    await waitFor(() =>
      expect(api.createWebClip).toHaveBeenCalledWith({ url: "https://example.com/post/1" }),
    );
    expect(await screen.findByText("这个网页已经收藏过了，正文没有重复导入。")).toBeInTheDocument();
  });

  it("rejects non-http input before calling the api", async () => {
    const user = userEvent.setup();
    const api = makeApi();
    render(<WebClipsPanel api={api} origin="http://127.0.0.1:7490" token="tok" />);
    await screen.findByText("本地知识库选型指南");
    await user.type(screen.getByLabelText("粘贴网页地址"), "ftp://example.com/file");
    await user.click(screen.getByRole("button", { name: "收藏网页" }));
    expect(
      await screen.findByText("请粘贴以 http(s):// 开头的网页地址。"),
    ).toBeInTheDocument();
    expect(api.createWebClip).not.toHaveBeenCalled();
  });

  it("removes a clip after confirmation", async () => {
    const user = userEvent.setup();
    const api = makeApi();
    render(<WebClipsPanel api={api} origin="http://127.0.0.1:7490" token="tok" />);
    await screen.findByText("本地知识库选型指南");
    await user.click(screen.getByRole("button", { name: "删除网页收藏 本地知识库选型指南" }));
    // 二次确认弹窗会说明索引一并清理、原网页不受影响
    expect(screen.getByText(/清理它在搜索中的关键词与向量索引/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "删除收藏" }));
    expect(api.removeWebClip).toHaveBeenCalledWith("clip-1");
    expect(await screen.findByText(/关键词与向量索引已一并清理/)).toBeInTheDocument();
    expect(screen.queryByText("本地知识库选型指南")).not.toBeInTheDocument();
  });

  it("builds a draggable bookmarklet carrying origin and token", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal(
      "navigator",
      Object.create(Object.getPrototypeOf(navigator), {
        clipboard: { value: { writeText }, configurable: true },
      }),
    );
    try {
      const api = makeApi();
      render(<WebClipsPanel api={api} origin="http://127.0.0.1:7490" token="secret-token" />);
      const bookmark = await screen.findByRole("link", { name: /收藏到 MKB/ });
      expect(bookmark.getAttribute("href")).toMatch(/^javascript:/);
      expect(decodeURIComponent(bookmark.getAttribute("href") ?? "")).toContain(
        "http://127.0.0.1:7490",
      );
      expect(decodeURIComponent(bookmark.getAttribute("href") ?? "")).toContain("secret-token");
      await user.click(screen.getByRole("button", { name: "复制脚本" }));
      expect(writeText).toHaveBeenCalledWith(bookmark.getAttribute("href"));
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("buildBookmarklet", () => {
  it("pre-prunes noise nodes, truncates html and posts selection", () => {
    const href = buildBookmarklet("http://127.0.0.1:7490/", "tok-1");
    const script = decodeURIComponent(href.replace(/^javascript:/, ""));
    expect(script).toContain("/v1/web-clips");
    expect(script).toContain("Bearer \"+TOKEN");
    expect(script).toContain("1500000");
    expect(script).toContain("selected_text");
    expect(script).toContain("已经收藏过了");
    expect(script).toContain("无法连接本机服务");
  });
});
