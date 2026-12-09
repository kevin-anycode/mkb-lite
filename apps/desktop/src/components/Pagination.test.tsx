import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { Pagination } from "./Pagination";

describe("Pagination", () => {
  it("hides itself when everything fits on one page", () => {
    const { container } = render(
      <Pagination onChange={() => undefined} page={1} pageSize={20} total={13} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the range and pages forward and back", async () => {
    const onChange = vi.fn();
    render(
      <Pagination itemLabel="个文档" onChange={onChange} page={2} pageSize={20} total={53} />,
    );

    expect(screen.getByText("第 21–40 个文档，共 53 个文档 · 第 2 / 3 页")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "下一页" }));
    expect(onChange).toHaveBeenCalledWith(3);

    await userEvent.click(screen.getByRole("button", { name: "上一页" }));
    expect(onChange).toHaveBeenCalledWith(1);
  });

  it("disables navigation at the boundaries", () => {
    const { unmount } = render(
      <Pagination onChange={() => undefined} page={1} pageSize={20} total={40} />,
    );
    expect(screen.getByRole("button", { name: "上一页" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "下一页" })).toBeEnabled();
    unmount();

    render(<Pagination onChange={() => undefined} page={2} pageSize={20} total={40} />);
    expect(screen.getByRole("button", { name: "上一页" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "下一页" })).toBeDisabled();
  });
});
