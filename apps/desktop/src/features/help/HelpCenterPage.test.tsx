import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { HelpCenterPage } from "./HelpCenterPage";
import { HELP_TOPICS, findHelpTopic } from "./helpContent";

describe("HelpCenterPage", () => {
  it("renders all topics grouped by navigation", () => {
    render(<HelpCenterPage />);

    expect(screen.getByRole("heading", { name: "帮助与使用指南" })).toBeInTheDocument();
    for (const topic of HELP_TOPICS) {
      expect(screen.getByRole("heading", { name: topic.title, level: 2 })).toBeInTheDocument();
    }
    // 每个主题在目录里各有一个按钮；分组标签可见
    for (const topic of HELP_TOPICS) {
      expect(screen.getByRole("button", { name: topic.title })).toBeInTheDocument();
    }
    expect(screen.getByText("入门")).toBeInTheDocument();
    expect(screen.getByText("参考")).toBeInTheDocument();
  });

  it("filters topics by search keyword", async () => {
    const user = userEvent.setup();
    render(<HelpCenterPage />);

    const input = screen.getByLabelText("搜索帮助主题");
    await user.clear(input);
    await user.type(input, "保险箱");

    expect(screen.queryByRole("heading", { name: "快速上手", level: 2 })).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "保险箱", level: 2 })).toBeInTheDocument();
  });

  it("shows an empty state when nothing matches", async () => {
    const user = userEvent.setup();
    render(<HelpCenterPage />);

    await user.type(screen.getByLabelText("搜索帮助主题"), "不存在的词xyz");
    expect(screen.getByText("没有找到相关主题")).toBeInTheDocument();
  });

  it("scrolls to and flashes the deep-linked topic", async () => {
    const user = userEvent.setup();
    render(<HelpCenterPage initialTopic={findHelpTopic("vault")!.id} />);

    const vaultCard = document.getElementById("help-topic-vault");
    expect(vaultCard).not.toBeNull();
    expect(vaultCard).toHaveClass("help-topic-flash");

    // 目录点击同样能定位并高亮
    await user.click(screen.getByRole("button", { name: "常见问题" }));
    expect(document.getElementById("help-topic-faq")).toHaveClass("help-topic-flash");
  });
});
