import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import { PetPanel, type PetApi } from "./PetPanel";

function makeApi(initial: {
  available: boolean;
  enabled: boolean;
  scale?: number;
  kind?: "dolphin" | "capybara" | "simba";
}) {
  let config = { scale: 1, kind: "dolphin" as const, ...initial };
  const updatePet = vi.fn(
    async (input: { enabled?: boolean; scale?: number; kind?: "dolphin" | "capybara" | "simba" }) => {
      config = { ...config, ...input };
      return config;
    },
  );
  const api: PetApi = {
    getPet: async () => config,
    updatePet,
    getLicense: async () =>
      ({
        paid: initial.kind != null && initial.kind !== "dolphin",
      }) as never,
  };
  return { api, updatePet };
}

describe("PetPanel", () => {
  it("reflects the stored state and toggles the pet", async () => {
    const user = userEvent.setup();
    const { api, updatePet } = makeApi({ available: true, enabled: true });
    render(<PetPanel api={api} />);

    const toggle = await screen.findByRole("checkbox", { name: /显示桌面宠物/ });
    expect(toggle).toBeChecked();

    await user.click(toggle);

    expect(updatePet).toHaveBeenCalledWith({ enabled: false });
    await waitFor(() => expect(toggle).not.toBeChecked());
    expect(await screen.findByRole("status")).toHaveTextContent("已隐藏");
  });

  it("shows the pet again when switched back on", async () => {
    const user = userEvent.setup();
    const { api } = makeApi({ available: true, enabled: false });
    render(<PetPanel api={api} />);

    const toggle = await screen.findByRole("checkbox", { name: /显示桌面宠物/ });
    expect(toggle).not.toBeChecked();

    await user.click(toggle);

    await waitFor(() => expect(toggle).toBeChecked());
    expect(await screen.findByRole("status")).toHaveTextContent("已回到屏幕右下角");
  });

  it("resizes the pet from the segmented control", async () => {
    const user = userEvent.setup();
    const { api, updatePet } = makeApi({ available: true, enabled: true, scale: 1 });
    render(<PetPanel api={api} />);

    const standard = await screen.findByRole("radio", { name: "标准" });
    expect(standard).toBeChecked();

    await user.click(screen.getByRole("radio", { name: "大" }));

    expect(updatePet).toHaveBeenCalledWith({ scale: 1.2 });
    await waitFor(() => expect(screen.getByRole("radio", { name: "大" })).toBeChecked());
    expect(await screen.findByRole("status")).toHaveTextContent("「大」");
  });

  it("shows the stored custom size as the closest preset", async () => {
    const api: PetApi = {
      getPet: async () => ({ available: true, enabled: true, scale: 0.8, kind: "dolphin" }),
    };
    render(<PetPanel api={api} />);

    expect(await screen.findByRole("radio", { name: "小" })).toBeChecked();
  });

  it("stays hidden on devices without the pet", async () => {
    const api: PetApi = { getPet: async () => ({ available: false, enabled: false, scale: 1, kind: "dolphin" }) };
    render(<PetPanel api={api} />);

    await waitFor(() =>
      expect(screen.queryByRole("region", { name: "桌面宠物" })).not.toBeInTheDocument(),
    );
  });

  it("renders nothing when the api has no pet methods", () => {
    const { container } = render(<PetPanel api={{}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("switches the pet kind from the dropdown and reports the new look", async () => {
    const user = userEvent.setup();
    const { api, updatePet } = makeApi({ available: true, enabled: true, kind: "capybara" });
    render(<PetPanel api={api} />);

    const trigger = await screen.findByRole("button", { name: /卡皮巴拉/ });
    expect(trigger).toHaveAttribute("aria-expanded", "false");

    await user.click(trigger);
    const dolphin = await screen.findByRole("option", { name: /海豚/ });
    await user.click(dolphin);

    expect(updatePet).toHaveBeenCalledWith({ kind: "dolphin" });
    expect(await screen.findByRole("status")).toHaveTextContent("已切换到海豚");
    expect(await screen.findByRole("button", { name: /海豚/ })).toBeInTheDocument();
  });

  it("keeps pro pets locked without a paid license", async () => {
    const user = userEvent.setup();
    const { api, updatePet } = makeApi({ available: true, enabled: true });
    render(<PetPanel api={api} />);

    await user.click(await screen.findByRole("button", { name: /海豚/ }));
    const simba = await screen.findByRole("option", { name: /辛巴/ });
    const lockedAttr =
      simba.getAttribute("aria-disabled") ?? simba.getAttribute("data-locked");
    if (lockedAttr !== null) {
      expect(lockedAttr).toBe("true");
    }
    await user.click(simba);

    expect(updatePet).not.toHaveBeenCalledWith(expect.objectContaining({ kind: "simba" }));
    expect(await screen.findByRole("status")).toHaveTextContent("辛巴是 Pro 宠物");
  });
});