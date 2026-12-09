import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import { FavoriteButton } from "./FavoriteButton";

it("saves and removes an answer favorite", async () => {
  const user = userEvent.setup();
  const item = { id: "fav-1", kind: "answer" as const, target_id: "msg-1", title: "合同", content: "两年", snapshot: {}, created_at: "2026-09-30T10:00:00Z" };
  const api = {
    lookupFavorite: vi.fn().mockResolvedValue(null),
    addFavorite: vi.fn().mockResolvedValue(item),
    removeFavorite: vi.fn().mockResolvedValue(undefined),
  };
  render(<FavoriteButton api={api} kind="answer" targetId="msg-1" />);
  await user.click(await screen.findByRole("button", { name: "收藏回答" }));
  expect(api.addFavorite).toHaveBeenCalledWith({ kind: "answer", target_id: "msg-1" });
  await user.click(screen.getByRole("button", { name: "取消收藏回答" }));
  expect(api.removeFavorite).toHaveBeenCalledWith("fav-1");
});
