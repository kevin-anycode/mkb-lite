import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import { ComparePage, type CompareApi } from "./ComparePage";
import type { CompareHistoryPage, CompareResult } from "../../api/types";

const baseResult: CompareResult = {
  id: "cmp-1",
  left_path: "C:/docs/合同v1.txt",
  right_path: "C:/docs/合同v2.txt",
  left_name: "合同v1.txt",
  right_name: "合同v2.txt",
  left_paragraphs: 4,
  right_paragraphs: 4,
  modified_count: 1,
  added_count: 1,
  removed_count: 1,
  same_count: 1,
  created_at: "2026-10-09T01:00:00Z",
  items: [
    {
      kind: "same",
      left_text: "第一条 双方一致同意。",
      right_text: "第一条 双方一致同意。",
      left_index: 1,
      right_index: 1,
      similarity: 1,
    },
    {
      kind: "modified",
      left_text: "第二条 违约金为10%。",
      right_text: "第二条 违约金为20%。",
      left_index: 2,
      right_index: 2,
      similarity: 0.94,
    },
    {
      kind: "removed",
      left_text: "第三条 已删除条款。",
      right_text: null,
      left_index: 3,
      right_index: null,
      similarity: null,
    },
    {
      kind: "added",
      left_text: null,
      right_text: "第四条 新增条款。",
      left_index: null,
      right_index: 4,
      similarity: null,
    },
  ],
};

const emptyHistory: CompareHistoryPage = {
  items: [],
  total: 0,
  page: 1,
  page_size: 20,
};

function buildApi(overrides: Partial<CompareApi> = {}): CompareApi {
  return {
    compareByPaths: async () => {
      throw new Error("not used");
    },
    compareByFiles: async () => baseResult,
    listCompareHistory: async () => emptyHistory,
    getCompareResult: async () => baseResult,
    ...overrides,
  };
}

/** 拦截动态创建的 file input：click 时按点击顺序注入文件并触发 onchange。 */
function captureFileInputs(files: File[]) {
  const original = document.createElement.bind(document);
  let next = 0;
  vi.spyOn(document, "createElement").mockImplementation(
    (tag: string, options?: ElementCreationOptions) => {
      const element = original(tag as keyof HTMLElementTagNameMap, options);
      if (tag === "input") {
        const input = element as HTMLInputElement;
        input.click = () => {
          const file = files[next] ?? null;
          next += 1;
          Object.defineProperty(input, "files", {
            value: file ? [file] : [],
            configurable: true,
          });
          input.onchange?.(new Event("change"));
        };
      }
      return element;
    },
  );
}

function file(name: string): File {
  return new File(["内容"], name, { type: "text/plain" });
}

function findHeading(text: string) {
  // 标题里左右名之间隔着 <span>↔</span>，getByText 只看直接文本节点，需按整体内容匹配。
  return screen.findByText((_content, element) =>
    element?.tagName === "H2" && element.textContent === text,
  );
}

describe("ComparePage", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("compares two picked files and shows four-state stats and rows", async () => {
    const user = userEvent.setup();
    const compareByFiles = vi.fn(async (_files: [File, File]) => baseResult);
    captureFileInputs([file("合同v1.txt"), file("合同v2.txt")]);
    render(<ComparePage api={buildApi({ compareByFiles })} />);

    await user.click(screen.getByRole("button", { name: "选择左侧文件" }));
    await user.click(screen.getByRole("button", { name: "选择右侧文件" }));
    await user.click(screen.getByRole("button", { name: /开始对比/ }));

    expect(compareByFiles).toHaveBeenCalledTimes(1);
    const [picked] = compareByFiles.mock.calls[0];
    expect(picked.map((item: File) => item.name)).toEqual(["合同v1.txt", "合同v2.txt"]);

    expect(await findHeading("合同v1.txt ↔ 合同v2.txt")).toBeInTheDocument();
    expect(screen.getByText("修改 1")).toBeInTheDocument();
    expect(screen.getByText("新增 1")).toBeInTheDocument();
    expect(screen.getByText("删除 1")).toBeInTheDocument();
    expect(screen.getByText("相同 1")).toBeInTheDocument();
    expect(screen.getByText("第二条 违约金为20%。")).toBeInTheDocument();
    expect(screen.getByText(/相似度 94%/)).toBeInTheDocument();
  });

  it("hides identical rows with the only-diff filter", async () => {
    const user = userEvent.setup();
    captureFileInputs([file("a.txt"), file("b.txt")]);
    render(<ComparePage api={buildApi()} />);
    await user.click(screen.getByRole("button", { name: "选择左侧文件" }));
    await user.click(screen.getByRole("button", { name: "选择右侧文件" }));
    await user.click(screen.getByRole("button", { name: /开始对比/ }));
    expect((await screen.findAllByText("第一条 双方一致同意。")).length).toBe(2);

    await user.click(screen.getByRole("checkbox", { name: "只看差异" }));

    expect(screen.queryAllByText("第一条 双方一致同意。")).toHaveLength(0);
    expect(screen.getByText("第二条 违约金为20%。")).toBeInTheDocument();
  });

  it("flips directions when swapping sides", async () => {
    const user = userEvent.setup();
    captureFileInputs([file("a.txt"), file("b.txt")]);
    render(<ComparePage api={buildApi()} />);
    await user.click(screen.getByRole("button", { name: "选择左侧文件" }));
    await user.click(screen.getByRole("button", { name: "选择右侧文件" }));
    await user.click(screen.getByRole("button", { name: /开始对比/ }));
    await findHeading("合同v1.txt ↔ 合同v2.txt");

    await user.click(screen.getByRole("button", { name: "交换左右文档" }));

    expect(await findHeading("合同v2.txt ↔ 合同v1.txt")).toBeInTheDocument();
    // 删除条款翻转后变成右侧新增：出现在 data-kind="added" 的行里。
    const flippedRow = screen
      .getByText("第三条 已删除条款。")
      .closest(".compare-diff-row");
    expect(flippedRow).toHaveAttribute("data-kind", "added");
  });

  it("reopens a past comparison from history", async () => {
    const user = userEvent.setup();
    const getCompareResult = vi.fn(async () => baseResult);
    render(
      <ComparePage
        api={buildApi({
          getCompareResult,
          listCompareHistory: async () => ({
            items: [
              {
                id: "cmp-9",
                left_path: "",
                right_path: "",
                left_name: "旧稿.md",
                right_name: "新稿.md",
                left_paragraphs: 6,
                right_paragraphs: 7,
                modified_count: 2,
                added_count: 1,
                removed_count: 0,
                same_count: 5,
                created_at: "2026-10-08T18:00:00Z",
              },
            ],
            total: 1,
            page: 1,
            page_size: 20,
          }),
        })}
      />,
    );

    await user.click(
      await screen.findByRole("button", { name: /旧稿\.md ↔ 新稿\.md/ }),
    );

    expect(getCompareResult).toHaveBeenCalledWith("cmp-9");
    expect(await findHeading("合同v1.txt ↔ 合同v2.txt")).toBeInTheDocument();
    expect(screen.getByText("修改 1")).toBeInTheDocument();
  });

  it("surfaces a recoverable error message when compare fails", async () => {
    const user = userEvent.setup();
    captureFileInputs([file("big.txt"), file("small.txt")]);
    render(
      <ComparePage
        api={buildApi({
          compareByFiles: async () => {
            throw new Error("文件超过 20 MB 上限：big.txt");
          },
        })}
      />,
    );
    await user.click(screen.getByRole("button", { name: "选择左侧文件" }));
    await user.click(screen.getByRole("button", { name: "选择右侧文件" }));
    await user.click(screen.getByRole("button", { name: /开始对比/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "文件超过 20 MB 上限：big.txt",
    );
    expect(screen.getByRole("button", { name: /开始对比/ })).toBeEnabled();
  });

  it("shows an empty invitation before any comparison", async () => {
    render(<ComparePage api={buildApi()} />);
    expect(await screen.findByText("选择两份文档开始对比")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /开始对比/ })).toBeDisabled();
    expect(screen.queryByRole("checkbox", { name: "只看差异" })).toBeDisabled();
  });
});
