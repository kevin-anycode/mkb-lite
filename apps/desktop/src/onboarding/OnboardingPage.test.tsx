import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import { OnboardingPage } from "./OnboardingPage";

describe("OnboardingPage", () => {
  it("uses ordinary-language experience modes and advances by keyboard", async () => {
    const user = userEvent.setup();
    render(
      <OnboardingPage
        onComplete={vi.fn()}
        onPickDirectory={vi.fn()}
        onPickFiles={vi.fn()}
      />,
    );

    expect(screen.getByRole("heading", { name: "欢迎使用 MKB" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /均衡/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /高质量/ })).toBeDisabled();
    expect(screen.queryByText(/Embedding|大模型|参数/)).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "继续" }));
    expect(screen.getByRole("heading", { name: "选择你的资料" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /选择文件夹/ })).toHaveFocus();
  });

  it("offers file and directory import and persists completion", async () => {
    const user = userEvent.setup();
    const pickDirectory = vi.fn().mockResolvedValue(true);
    const complete = vi.fn();
    render(
      <OnboardingPage
        onComplete={complete}
        onPickDirectory={pickDirectory}
        onPickFiles={vi.fn()}
      />,
    );

    await user.click(screen.getByRole("button", { name: "继续" }));
    await user.click(screen.getByRole("button", { name: /选择文件夹/ }));
    expect(pickDirectory).toHaveBeenCalledOnce();
    expect(screen.getByRole("heading", { name: "资料已准备好" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "开始使用" }));
    expect(localStorage.getItem("mkb.onboarding.complete")).toBe("true");
    expect(complete).toHaveBeenCalledOnce();
  });
});
