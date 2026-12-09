import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { DEFAULT_APPEARANCE, applyAppearance, useAppearanceStore } from "../../settings/appearance-store";
import { SettingsPage } from "./SettingsPage";

const modelApi = {
  getModelCatalog: async () => ({ profiles: [], recommendation_reason: "", install_allowed: false, free_disk_bytes: 0 }),
  getModelInstallation: async () => ({ status: "NOT_INSTALLED" as const, profile: null, bytes_downloaded: 0, bytes_total: 0, component_label: null, error_code: null, error_message: null, ai_available: false, models: [] }),
  startModelInstallation: async () => modelApi.getModelInstallation(),
  pauseModelInstallation: async () => modelApi.getModelInstallation(),
  resumeModelInstallation: async () => modelApi.getModelInstallation(),
  retryModelInstallation: async () => modelApi.getModelInstallation(),
};

describe("SettingsPage", () => {
  beforeEach(() => {
    localStorage.clear();
    useAppearanceStore.setState(DEFAULT_APPEARANCE);
    applyAppearance(DEFAULT_APPEARANCE, document.documentElement, false);
  });

  it("applies and persists theme, density, scale, and accent choices", async () => {
    const user = userEvent.setup();
    render(<SettingsPage api={modelApi} onPickFolder={async () => null} serviceState="本机服务已就绪" />);

    await user.click(screen.getByRole("radio", { name: "纸张暖色" }));
    await user.click(screen.getByRole("radio", { name: "紧凑" }));
    await user.selectOptions(screen.getByRole("combobox", { name: "文字大小" }), "125");
    await user.click(screen.getByRole("radio", { name: "紫色" }));

    expect(document.documentElement.dataset.theme).toBe("paper-warm");
    expect(document.documentElement.dataset.density).toBe("compact");
    expect(document.documentElement.style.getPropertyValue("--type-scale")).toBe("1.25");
    expect(JSON.parse(localStorage.getItem("mkb.appearance.v1")!)).toMatchObject({ theme: "paper-warm", density: "compact", typeScale: 125, accent: "violet" });
  });

  it("explains local privacy and service state", () => {
    render(<SettingsPage api={modelApi} onPickFolder={async () => null} serviceState="本机服务已就绪" />);
    expect(screen.getByText("本机服务已就绪")).toBeInTheDocument();
    expect(screen.getByText(/文档内容默认不会离开这台电脑/)).toBeInTheDocument();
  });

  it("renders the shell integration panel when the api is available", async () => {
    render(
      <SettingsPage
        api={modelApi}
        shellApi={{
          getShellIntegration: async () => ({
            installed: true,
            keys_present: 4,
            keys_total: 4,
            script_path: "C:/MKB/mkb-shell.ps1",
            script_found: true,
            exe_path: "C:/MKB/mkb-service.exe",
            labels: ["加入文件库", "用 MKB 搜索内容"],
            command_preview: "powershell.exe",
          }),
        }}
        onPickFolder={async () => null}
        serviceState="本机服务已就绪"
      />,
    );
    expect(await screen.findByText("资源管理器右键菜单")).toBeInTheDocument();
    await screen.findByText(/已启用（4\/4 项）/);
  });
});