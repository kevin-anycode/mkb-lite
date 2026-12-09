import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import type { ShellIntegrationStatus } from "../../api/types";
import { ShellIntegrationPanel, type ShellApi } from "./ShellIntegrationPanel";

const installed: ShellIntegrationStatus = {
  installed: true,
  keys_present: 4,
  keys_total: 4,
  script_path: "C:/Users/x/AppData/Local/MKB/mkb-shell.ps1",
  script_found: true,
  exe_path: "C:/Users/x/AppData/Local/MKB/mkb-service.exe",
  labels: ["加入文件库", "用 MKB 搜索内容"],
  command_preview: 'powershell.exe -NoProfile -File "mkb-shell.ps1" -Action import -Path "%1"',
};

function api(overrides: Partial<ShellApi> = {}): ShellApi {
  return {
    getShellIntegration: async () => installed,
    installShellIntegration: async () => installed,
    uninstallShellIntegration: async () => ({ ...installed, installed: false, keys_present: 0 }),
    ...overrides,
  };
}

describe("ShellIntegrationPanel", () => {
  it("loads and displays the current integration status", async () => {
    render(<ShellIntegrationPanel api={api()} />);

    expect(await screen.findByText("资源管理器右键菜单")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByText(/已启用（4\/4 项）/)).toBeInTheDocument(),
    );
    expect(screen.getByRole("checkbox")).toBeChecked();
    expect(screen.getByText(/多选文件会合并为一条导入任务/)).toBeInTheDocument();
  });

  it("installs and uninstalls through the toggle", async () => {
    const user = userEvent.setup();
    const install = vi.fn(async () => installed);
    const uninstall = vi.fn(async () => ({ ...installed, installed: false, keys_present: 0 }));
    render(<ShellIntegrationPanel api={api({ installShellIntegration: install, uninstallShellIntegration: uninstall })} />);

    await user.click(await screen.findByRole("checkbox"));
    await waitFor(() => expect(uninstall).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(/右键菜单已移除/)).toBeInTheDocument();

    await user.click(screen.getByRole("checkbox"));
    await waitFor(() => expect(install).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(/已加入右键菜单/)).toBeInTheDocument();
  });

  it("surfaces a registry write failure instead of failing silently", async () => {
    const user = userEvent.setup();
    render(
      <ShellIntegrationPanel
        api={api({
          getShellIntegration: async () => ({ ...installed, installed: false, keys_present: 0 }),
          installShellIntegration: async () => {
            throw { code: "SHELL_MENU_WRITE_FAILED", message: "写入失败", retryable: false };
          },
        })}
      />,
    );

    await user.click(await screen.findByRole("checkbox"));
    expect(await screen.findByText("注册右键菜单失败，请确认当前用户可写注册表。")).toBeInTheDocument();
  });

  it("warns when the menu is registered but the notification script is missing", async () => {
    const user = userEvent.setup();
    render(
      <ShellIntegrationPanel
        api={api({
          getShellIntegration: async () => ({ ...installed, installed: false, keys_present: 0, script_found: false }),
          installShellIntegration: async () => ({ ...installed, script_found: false }),
        })}
      />,
    );

    await user.click(await screen.findByRole("checkbox"));
    expect(
      await screen.findByText("菜单已注册，但通知脚本缺失，右键动作暂时无法执行。"),
    ).toBeInTheDocument();
  });
});
