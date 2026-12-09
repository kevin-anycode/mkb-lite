import { readFileSync } from "node:fs";
import { join } from "node:path";

import { render, screen } from "@testing-library/react";
import { createElement } from "react";
import { expect, it } from "vitest";

import { FavoritesPage } from "./FavoritesPage";

// 相对 cwd 的路径在 vitest 从仓库根运行时会解析到错误位置；
// 以本测试文件为基准定位样式，保证从任何目录运行都稳定。
const globalCssPath = join(import.meta.dirname, "../../styles/global.css");

it("uses the same search bar styling as the document search page", async () => {
  const style = document.createElement("style");
  style.textContent = readFileSync(globalCssPath, "utf8");
  document.head.append(style);
  try {
    render(createElement(FavoritesPage, {
      api: {
        listFavorites: async () => ({ items: [], total: 0, page: 1, page_size: 20 }),
        removeFavorite: async () => undefined,
      },
    }));
    await screen.findByText("还没有收藏");
    const search = screen.getByRole("searchbox", { name: "查找收藏" });
    const bar = search.closest(".search-form");
    expect(bar).not.toBeNull();
    expect(bar.querySelector("svg")).not.toBeNull();
    expect(getComputedStyle(search).height).toBe("42px");
  } finally {
    style.remove();
  }
});
