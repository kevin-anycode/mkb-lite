import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { LicenseGate } from "./LicenseGate";

describe("LicenseGate", () => {
  it("explains the paid module and opens settings", async () => {
    const user = userEvent.setup();
    const onOpenSettings = vi.fn();
    render(<LicenseGate feature="mail" onOpenSettings={onOpenSettings} />);

    expect(screen.getByText("「邮件待办」是专业版功能")).toBeInTheDocument();
    expect(screen.getByText(/已有文件和笔记都会保留/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /查看价格并购买/ }));
    expect(onOpenSettings).toHaveBeenCalled();
  });

  it("falls back to the raw feature name", () => {
    render(<LicenseGate feature="custom_feature" onOpenSettings={() => undefined} />);
    expect(screen.getByText("「custom_feature」是专业版功能")).toBeInTheDocument();
  });
});
