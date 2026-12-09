import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import { FavoritesPage } from "./FavoritesPage";

describe("FavoritesPage", () => {
  it("finds a saved snapshot and removes it", async () => {
    const user = userEvent.setup();
    const removeFavorite = vi.fn().mockResolvedValue(undefined);
    const item = {
      id: "fav-1", kind: "answer" as const, target_id: "msg-1",
      title: "合同期限", content: "期限为两年。", snapshot: { conversation_id: "chat-1" },
      created_at: "2026-09-30T10:00:00Z",
    };
    const api = {
      listFavorites: vi.fn().mockImplementation(async (query = "") => ({
        items: query && !item.content.includes(query) ? [] : [item],
        total: query && !item.content.includes(query) ? 0 : 1,
        page: 1, page_size: 20,
      })),
      removeFavorite,
      getConversation: vi.fn().mockResolvedValue([{ id: "msg-1", role: "assistant" }]),
    };
    const onOpenAnswer = vi.fn();
    render(<FavoritesPage api={api} onOpenAnswer={onOpenAnswer} />);
    expect(await screen.findByText("期限为两年。")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "打开原对话 合同期限" }));
    expect(onOpenAnswer).toHaveBeenCalledWith("chat-1");
    await user.type(screen.getByRole("searchbox", { name: "查找收藏" }), "两年");
    expect(await screen.findByText("期限为两年。")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "取消收藏 合同期限" }));
    // 二次确认弹窗：点确认才真正移除
    await user.click(screen.getByRole("button", { name: "取消收藏" }));
    expect(removeFavorite).toHaveBeenCalledWith("fav-1");
    expect(screen.queryByText("期限为两年。")).not.toBeInTheDocument();
  });

  it("switches to the web clips tab and back", async () => {
    const user = userEvent.setup();
    const listWebClips = vi.fn().mockResolvedValue({
      items: [{
        id: "clip-1", url: "https://example.com/a", url_key: "https://example.com/a",
        title: "选型指南", knowledge_base_id: "kb", file_name: "a-1234.md",
        file_path: "C:/uploads/web-clips/a-1234.md", created_at: "2026-10-09T08:00:00Z",
      }],
      total: 1, page: 1, page_size: 20,
    });
    const api = {
      listFavorites: vi.fn().mockResolvedValue({ items: [], total: 0, page: 1, page_size: 20 }),
      removeFavorite: vi.fn().mockResolvedValue(undefined),
      listWebClips,
      createWebClip: vi.fn(),
      removeWebClip: vi.fn(),
    };
    render(<FavoritesPage api={api} />);
    // 默认 tab 是"收藏"；切到"网页"后加载网页收藏列表
    expect(await screen.findByRole("searchbox", { name: "查找收藏" })).toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "网页" }));
    expect(await screen.findByText("选型指南")).toBeInTheDocument();
    expect(listWebClips).toHaveBeenCalled();
    // 切回"收藏"恢复原列表
    await user.click(screen.getByRole("radio", { name: "收藏" }));
    expect(await screen.findByRole("searchbox", { name: "查找收藏" })).toBeInTheDocument();
  });
});
