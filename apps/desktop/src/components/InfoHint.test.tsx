import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import { HelpProvider } from "../features/help/helpContext";
import { InfoHint } from "./InfoHint";

function renderHint(props: { text: string; topic?: string }, openHelp = vi.fn()) {
  render(
    <HelpProvider value={{ openHelp }}>
      <InfoHint {...props} />
    </HelpProvider>,
  );
  return openHelp;
}

describe("InfoHint", () => {
  it("exposes the explanation as an accessible tooltip", () => {
    renderHint({ text: "按文件内容判定重复，与文件名无关。" });

    expect(screen.getByRole("tooltip")).toHaveTextContent("按文件内容判定重复，与文件名无关。");
    expect(screen.getByRole("button", { name: "帮助提示" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "查看帮助 →" })).not.toBeInTheDocument();
  });

  it("deep-links to the help topic from the bubble", async () => {
    const user = userEvent.setup();
    const openHelp = renderHint({ text: "说明文字。", topic: "duplicates" });

    await user.click(screen.getByRole("button", { name: "查看帮助 →" }));
    expect(openHelp).toHaveBeenCalledWith("duplicates");
  });

  it("clicking the question mark opens the topic when provided", async () => {
    const user = userEvent.setup();
    const openHelp = renderHint({ text: "说明文字。", topic: "vault" });

    await user.click(screen.getByRole("button", { name: "帮助提示" }));
    expect(openHelp).toHaveBeenCalledWith("vault");
  });
});
