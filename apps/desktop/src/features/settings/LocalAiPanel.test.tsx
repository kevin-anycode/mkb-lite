import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import type { ModelCatalog, ModelInstallation } from "../../api/types";
import { LocalAiPanel, type ModelApi } from "./LocalAiPanel";

const catalog: ModelCatalog = {
  profiles: [
    { profile: "FAST", label: "轻快", download_bytes: 1_500_000_000, install_bytes: 1_900_000_000, available: true, recommended: false },
    { profile: "BALANCED", label: "均衡", download_bytes: 2_600_000_000, install_bytes: 3_200_000_000, available: true, recommended: true },
    { profile: "QUALITY", label: "高质量", download_bytes: 6_000_000_000, install_bytes: 7_000_000_000, available: false, recommended: false },
  ],
  recommendation_reason: "适合这台电脑，兼顾速度与回答质量。",
  install_allowed: true,
  free_disk_bytes: 20_000_000_000,
};

const notInstalled: ModelInstallation = {
  status: "NOT_INSTALLED",
  profile: null,
  bytes_downloaded: 0,
  bytes_total: 0,
  component_label: null,
  error_code: null,
  error_message: null,
  ai_available: false,
  models: [],
};

function api(overrides: Partial<ModelApi> = {}): ModelApi {
  return {
    getModelCatalog: vi.fn().mockResolvedValue(catalog),
    getModelInstallation: vi.fn().mockResolvedValue(notInstalled),
    startModelInstallation: vi.fn().mockResolvedValue({ ...notInstalled, status: "DOWNLOADING", profile: "BALANCED", bytes_total: 2_600_000_000, component_label: "回答模型" }),
    pauseModelInstallation: vi.fn().mockResolvedValue({ ...notInstalled, status: "PAUSED", profile: "BALANCED" }),
    resumeModelInstallation: vi.fn().mockResolvedValue({ ...notInstalled, status: "DOWNLOADING", profile: "BALANCED" }),
    retryModelInstallation: vi.fn().mockResolvedValue({ ...notInstalled, status: "PENDING", profile: "BALANCED" }),
    ...overrides,
  };
}

describe("LocalAiPanel", () => {
  it("recommends an available profile and keeps unavailable choices disabled", async () => {
    render(<LocalAiPanel api={api()} />);

    expect(await screen.findByRole("heading", { name: "本地 AI" })).toBeInTheDocument();
    // radio 在 catalog+installation 异步加载完成后才出现（此前是“正在检测电脑配置…”），
    // 必须等待它本身，否则高负载下会在加载完成前同步断言导致偶发失败。
    expect(await screen.findByRole("radio", { name: /均衡/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /高质量/ })).toBeDisabled();
    expect(screen.getByText(/约 2.4 GB/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "安装本地 AI" })).toBeEnabled();
  });

  it("starts installation, exposes real progress, and polls until AI is ready", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const modelApi = api({
      getModelInstallation: vi.fn()
        .mockResolvedValueOnce(notInstalled)
        .mockResolvedValueOnce({ ...notInstalled, status: "READY", profile: "BALANCED", bytes_downloaded: 2_600_000_000, bytes_total: 2_600_000_000, ai_available: true }),
    });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<LocalAiPanel api={modelApi} />);

    await user.click(await screen.findByRole("button", { name: "安装本地 AI" }));
    expect(await screen.findByRole("progressbar", { name: "本地 AI 安装进度" })).toBeInTheDocument();
    expect(screen.getByText("正在下载回答模型" )).toBeInTheDocument();

    await act(async () => vi.advanceTimersByTime(1_000));
    expect(await screen.findByText("本地 AI 已就绪")).toBeInTheDocument();
    vi.useRealTimers();
  });

  it("supports pausing and resuming a download", async () => {
    const modelApi = api({
      getModelInstallation: vi.fn().mockResolvedValue({ ...notInstalled, status: "DOWNLOADING", profile: "BALANCED", bytes_total: 100, bytes_downloaded: 20, component_label: "回答模型" }),
    });
    const user = userEvent.setup();
    render(<LocalAiPanel api={modelApi} />);

    await user.click(await screen.findByRole("button", { name: "暂停下载" }));
    expect(modelApi.pauseModelInstallation).toHaveBeenCalledOnce();
    await user.click(await screen.findByRole("button", { name: "继续下载" }));
    expect(modelApi.resumeModelInstallation).toHaveBeenCalledOnce();
  });

  it("offers a retry after a safe installation failure", async () => {
    const modelApi = api({
      getModelInstallation: vi.fn().mockResolvedValue({ ...notInstalled, status: "FAILED", profile: "BALANCED", error_code: "DOWNLOAD_FAILED", error_message: "下载中断，请检查网络后重试。" }),
    });
    const user = userEvent.setup();
    render(<LocalAiPanel api={modelApi} />);

    expect(await screen.findByRole("alert")).toHaveTextContent("下载中断，请检查网络后重试。");
    await user.click(screen.getByRole("button", { name: "重试安装" }));
    expect(modelApi.retryModelInstallation).toHaveBeenCalledOnce();
  });
});
