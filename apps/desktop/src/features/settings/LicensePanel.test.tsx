import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { LicenseStatus } from "../../api/types";
import { LicensePanel } from "./LicensePanel";

function license(overrides: Partial<LicenseStatus> = {}): LicenseStatus {
  return {
    edition: "trial",
    edition_label: "试用版",
    paid: false,
    licensed_to: "",
    seats: 1,
    machine_code: "AAAA-BBBB-CCCC-DDDD",
    features: ["meetings", "mail", "briefing"],
    limits: { ask_per_day: null, tools_per_day: null, knowledge_bases: null },
    usage: { ask_today: 0, tools_today: 0, day: "2026-10-30" },
    trial_started_at: "2026-10-29T00:00:00Z",
    trial_days_left: 13,
    expires_at: null,
    perpetual: false,
    note: "",
    ...overrides,
  };
}

describe("LicensePanel", () => {
  it("shows trial days, machine code and free-plan info", async () => {
    render(<LicensePanel api={{ getLicense: async () => license() }} />);

    expect(await screen.findByText(/还剩 13 天/)).toBeInTheDocument();
    expect(screen.getByText("AAAA-BBBB-CCCC-DDDD")).toBeInTheDocument();
    expect(screen.getByText("AI 问答：不限")).toBeInTheDocument();
  });

  it("shows pricing and the three-step purchase flow", async () => {
    render(<LicensePanel api={{ getLicense: async () => license() }} />);

    expect(await screen.findByText("购买专业版")).toBeInTheDocument();
    expect(screen.getByText("¥249")).toBeInTheDocument();
    expect(screen.getByText(/¥599 可升级终身/)).toBeInTheDocument();
    expect(screen.getByText(/复制上方的「本机机器码」/)).toBeInTheDocument();
    expect(screen.getByText(/回传授权码/)).toBeInTheDocument();
  });

  it("starts a store purchase and auto-activates after payment", async () => {
    const user = userEvent.setup();
    const startPurchase = vi.fn().mockResolvedValue({
      claim_id: "c_1",
      checkout_url: "http://shop.test/?claim=c_1",
      expires_at: null,
      plan: "pro-year",
      machine: "AAAA-BBBB-CCCC-DDDD",
      opened: true,
    });
    const pollPurchase = vi.fn().mockResolvedValue({
      status: "paid",
      plan_name: "专业版 · 年费",
      license_status: license({ edition: "pro", edition_label: "专业版", paid: true }),
    });
    render(
      <LicensePanel
        api={{ getLicense: async () => license(), startPurchase, pollPurchase }}
      />,
    );

    const buttons = await screen.findAllByRole("button", { name: /购买并自动激活/ });
    await user.click(buttons[0]);

    await waitFor(() => expect(startPurchase).toHaveBeenCalledWith("pro-year", ""));
    expect(
      await screen.findByText(/已自动激活/, {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /移除授权/ })).toBeInTheDocument();
    expect(pollPurchase).toHaveBeenCalledWith("c_1");
  });

  it("reports a purchase failure without leaving the card stuck", async () => {
    const user = userEvent.setup();
    const startPurchase = vi.fn().mockRejectedValue(new Error("连不上授权商店"));
    const pollPurchase = vi.fn();
    render(
      <LicensePanel
        api={{ getLicense: async () => license(), startPurchase, pollPurchase }}
      />,
    );

    const buttons = await screen.findAllByRole("button", { name: /购买并自动激活/ });
    await user.click(buttons[0]);

    expect(await screen.findByText("连不上授权商店")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /购买并自动激活/ })[0]).toBeEnabled();
  });

  it("hides the auto-activate buttons when the store is not configured", async () => {
    render(<LicensePanel api={{ getLicense: async () => license() }} />);

    expect(await screen.findByText("购买专业版")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /购买并自动激活/ })).not.toBeInTheDocument();
  });

  it("activates a pasted license and reports the paid edition", async () => {
    const user = userEvent.setup();
    const activateLicense = vi.fn().mockResolvedValue(
      license({
        edition: "pro",
        edition_label: "专业版",
        paid: true,
        licensed_to: "张三",
        perpetual: true,
        trial_days_left: null,
      }),
    );
    const onChange = vi.fn();
    render(
      <LicensePanel
        api={{ getLicense: async () => license(), activateLicense }}
        onChange={onChange}
      />,
    );

    await user.type(await screen.findByLabelText("授权码"), "  MKB1.abc.def  ");
    await user.click(screen.getByRole("button", { name: /激活授权/ }));

    await waitFor(() => expect(activateLicense).toHaveBeenCalledWith("MKB1.abc.def"));
    expect(await screen.findByText("专业版 · 张三")).toBeInTheDocument();
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ edition: "pro" }));
    expect(screen.getByRole("button", { name: /移除授权/ })).toBeInTheDocument();
  });

  it("removes an activated license", async () => {
    const user = userEvent.setup();
    const clearLicense = vi.fn().mockResolvedValue(license());
    render(
      <LicensePanel
        api={{
          getLicense: async () => license({ edition: "pro", edition_label: "专业版", paid: true }),
          clearLicense,
        }}
      />,
    );

    await user.click(await screen.findByRole("button", { name: /移除授权/ }));

    await waitFor(() => expect(clearLicense).toHaveBeenCalled());
    expect(await screen.findByText(/还剩 13 天/)).toBeInTheDocument();
  });
});
