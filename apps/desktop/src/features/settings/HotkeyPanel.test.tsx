import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import { HotkeyPanel, acceleratorFromKeyboardEvent, type HotkeyApi } from "./HotkeyPanel";

const config = {
  enabled: true,
  launch_window: true,
  accelerator: "Ctrl+Alt+K",
  registered: true,
  conflict: false,
  error: null,
};

describe("acceleratorFromKeyboardEvent", () => {
  it("builds normalized accelerator from key event", () => {
    expect(
      acceleratorFromKeyboardEvent({ ctrlKey: true, altKey: true, shiftKey: false, metaKey: false, key: "k" }),
    ).toBe("Ctrl+Alt+K");
    expect(
      acceleratorFromKeyboardEvent({ ctrlKey: false, altKey: false, shiftKey: false, metaKey: true, key: "F5" }),
    ).toBe("Win+F5");
    expect(
      acceleratorFromKeyboardEvent({ ctrlKey: true, altKey: false, shiftKey: false, metaKey: false, key: " " }),
    ).toBe("Ctrl+Space");
    expect(
      acceleratorFromKeyboardEvent({ ctrlKey: true, altKey: false, shiftKey: false, metaKey: false, key: "7" }),
    ).toBe("Ctrl+7");
  });

  it("rejects modifier-only presses, bare keys, and unsupported keys", () => {
    expect(
      acceleratorFromKeyboardEvent({ ctrlKey: true, altKey: false, shiftKey: false, metaKey: false, key: "Control" }),
    ).toBeNull();
    expect(
      acceleratorFromKeyboardEvent({ ctrlKey: false, altKey: false, shiftKey: false, metaKey: false, key: "k" }),
    ).toBeNull();
    expect(
      acceleratorFromKeyboardEvent({ ctrlKey: true, altKey: false, shiftKey: false, metaKey: false, key: "Enter" }),
    ).toBeNull();
    expect(
      acceleratorFromKeyboardEvent({ ctrlKey: true, altKey: false, shiftKey: false, metaKey: false, key: "F25" }),
    ).toBeNull();
  });
});

describe("HotkeyPanel", () => {
  it("loads and displays the current hotkey config", async () => {
    const api: HotkeyApi = {
      getHotkey: vi.fn().mockResolvedValue(config),
      updateHotkey: vi.fn(),
    };
    render(<HotkeyPanel api={api} />);

    expect(await screen.findByText("Ctrl+Alt+K")).toBeInTheDocument();
    expect(screen.getByText("划词搜索")).toBeInTheDocument();
    // 决策点 ㉒：剪贴板覆盖风险必须在面板里明示
    expect(screen.getByText(/非文本内容，划词后将被选中的文字覆盖且无法恢复/)).toBeInTheDocument();
  });

  it("shows the conflict message when the accelerator is taken", async () => {
    const api: HotkeyApi = {
      getHotkey: vi.fn().mockResolvedValue(config),
      updateHotkey: vi.fn().mockResolvedValue({
        ...config,
        accelerator: "Ctrl+Alt+M",
        registered: false,
        conflict: true,
        error: "快捷键 Ctrl+Alt+M 已被其他程序占用，请换一个组合。",
      }),
    };
    render(<HotkeyPanel api={api} />);
    await screen.findByText("Ctrl+Alt+K");

    // 进入录制态后按 Ctrl+Alt+M（原生 keydown 直接派发给录制按钮）
    await userEvent.click(
      screen.getAllByRole("button", { name: "修改快捷键" })[0],
    );
    const recorder = screen.getByRole("button", { name: /按下新的快捷键/ });
    recorder.focus();
    recorder.dispatchEvent(
      new KeyboardEvent("keydown", { key: "m", ctrlKey: true, altKey: true, bubbles: true }),
    );

    await waitFor(() =>
      expect(api.updateHotkey).toHaveBeenCalledWith({
        enabled: true,
        launch_window: true,
        accelerator: "Ctrl+Alt+M",
      }),
    );
    expect(await screen.findByText(/已被其他程序占用/)).toBeInTheDocument();
  });

  it("test button re-checks registration and reports ok", async () => {
    const user = userEvent.setup();
    const getHotkey = vi.fn().mockResolvedValue(config);
    const api: HotkeyApi = { getHotkey, updateHotkey: vi.fn() };
    render(<HotkeyPanel api={api} />);
    await screen.findByText("Ctrl+Alt+K");

    await user.click(screen.getByRole("button", { name: "测试快捷键" }));
    expect(await screen.findByText(/自检通过：快捷键 Ctrl\+Alt\+K 已注册生效/)).toBeInTheDocument();
    expect(getHotkey).toHaveBeenCalledTimes(2); // 挂载一次 + 自检一次
  });

  it("toggling enabled off calls updateHotkey and explains the effect", async () => {
    const user = userEvent.setup();
    const updateHotkey = vi.fn().mockResolvedValue({
      ...config,
      enabled: false,
      registered: false,
    });
    const api: HotkeyApi = { getHotkey: vi.fn().mockResolvedValue(config), updateHotkey };
    render(<HotkeyPanel api={api} />);
    await screen.findByText("Ctrl+Alt+K");

    await user.click(screen.getByRole("checkbox", { name: /启用划词搜索/ }));
    await waitFor(() =>
      expect(updateHotkey).toHaveBeenCalledWith({
        enabled: false,
        launch_window: true,
        accelerator: "Ctrl+Alt+K",
      }),
    );
    expect(await screen.findByText(/停用后按快捷键不会有任何反应|划词搜索已停用/)).toBeInTheDocument();
  });
});
