import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";

import { VaultPage } from "./VaultPage";
import type { VaultEntry, VaultStatus } from "../../api/types";

const LOCKED: VaultStatus = { configured: true, unlocked: false, auto_lock_minutes: 15 };
const UNLOCKED: VaultStatus = { configured: true, unlocked: true, auto_lock_minutes: 15 };
const FRESH: VaultStatus = { configured: false, unlocked: false, auto_lock_minutes: 15 };

function folder(id: string, name: string, parentId: string | null = null): VaultEntry {
  return {
    id, parent_id: parentId, kind: "folder", name, size_bytes: 0,
    created_at: "2026-10-21T10:00:00Z", updated_at: "2026-10-21T10:00:00Z",
  };
}

function file(id: string, name: string, parentId: string | null, sizeBytes = 2048): VaultEntry {
  return {
    id, parent_id: parentId, kind: "file", name, size_bytes: sizeBytes,
    created_at: "2026-10-21T10:00:00Z", updated_at: "2026-10-21T10:00:00Z",
  };
}

describe("VaultPage", () => {
  it("shows the setup form for a fresh vault and creates a password", async () => {
    const user = userEvent.setup();
    const getVaultStatus = vi.fn().mockResolvedValue(FRESH);
    const setupVault = vi.fn().mockResolvedValue(UNLOCKED);
    const listVaultEntries = vi.fn().mockResolvedValue([]);
    render(
      <VaultPage
        api={{ getVaultStatus, setupVault, unlockVault: vi.fn(), listVaultEntries }}
      />,
    );
    expect(await screen.findByText("为保险箱设置密码")).toBeInTheDocument();
    // 两次密码不一致先被拦下
    await user.type(screen.getByLabelText("保险箱密码"), "secret6");
    await user.type(screen.getByLabelText("确认密码"), "secret7");
    await user.click(screen.getByRole("button", { name: "创建保险箱" }));
    expect(await screen.findByText("两次输入的密码不一致。")).toBeInTheDocument();
    expect(setupVault).not.toHaveBeenCalled();
    // 一致后提交成功进入解锁态界面
    await user.clear(screen.getByLabelText("确认密码"));
    await user.type(screen.getByLabelText("确认密码"), "secret6");
    await user.click(screen.getByRole("button", { name: "创建保险箱" }));
    expect(setupVault).toHaveBeenCalledWith("secret6");
    expect(await screen.findByText("把文件拖到这里，或点「添加文件」；所有内容加密后保存。")).toBeInTheDocument();
    expect(
      screen.getByText(/可存入任意类型文件（文档 \/ 图片 \/ 音视频 \/ 压缩包等）/),
    ).toBeInTheDocument();  });

  it("unlocks with the password and browses folders", async () => {
    const user = userEvent.setup();
    const contracts = folder("f1", "合同");
    const listVaultEntries = vi.fn().mockImplementation(async (parentId: string | null) => {
      if (parentId === null) return [contracts, file("d1", "报价.pdf", null)];
      return [file("d2", "框架合同.pdf", "f1")];
    });
    const unlockVault = vi.fn().mockResolvedValue(UNLOCKED);
    render(
      <VaultPage
        api={{
          getVaultStatus: vi.fn().mockResolvedValue(LOCKED),
          unlockVault,
          lockVault: vi.fn().mockResolvedValue(LOCKED),
          listVaultEntries,
        }}
      />,
    );
    expect(await screen.findByText("保险箱已锁定")).toBeInTheDocument();
    await user.type(screen.getByLabelText("保险箱密码"), "secret6");
    await user.click(screen.getByRole("button", { name: "解锁" }));
    expect(await screen.findByText("报价.pdf")).toBeInTheDocument();
    expect(unlockVault).toHaveBeenCalledWith("secret6");
    // 打开文件夹进入下级目录
    await user.click(screen.getByRole("button", { name: "合同" }));
    expect(await screen.findByText("框架合同.pdf")).toBeInTheDocument();
    // 点文件名打开应用内预览（PDF 走 iframe，不再依赖新标签页）
    await user.click(screen.getByRole("button", { name: "框架合同.pdf" }));
    const dialog = await screen.findByRole("dialog", { name: "文件预览" });
    expect(dialog.querySelector("iframe")).not.toBeNull();
    await user.click(screen.getByRole("button", { name: "关闭预览" }));
    // 面包屑回根目录
    await user.click(screen.getByRole("button", { name: "保险箱" }));
    expect(await screen.findByText("报价.pdf")).toBeInTheDocument();
  });

  it("shows the wrong-password message from the server", async () => {
    const user = userEvent.setup();
    const { ApiError } = await import("../../api/client");
    const unlockVault = vi.fn().mockRejectedValue(
      new ApiError("VAULT_WRONG_PASSWORD", "密码不正确，请重试。", false),
    );
    render(
      <VaultPage
        api={{
          getVaultStatus: vi.fn().mockResolvedValue(LOCKED),
          unlockVault,
        }}
      />,
    );
    expect(await screen.findByText("保险箱已锁定")).toBeInTheDocument();
    await user.type(screen.getByLabelText("保险箱密码"), "bad-password");
    await user.click(screen.getByRole("button", { name: "解锁" }));
    expect(await screen.findByText("密码不正确，请重试。")).toBeInTheDocument();
  });

  it("explains why legacy .doc files cannot be previewed", async () => {
    const user = userEvent.setup();
    const doc = file("d9", "新建 DOC 文档.doc", null);
    render(
      <VaultPage
        api={{
          getVaultStatus: vi.fn().mockResolvedValue(UNLOCKED),
          listVaultEntries: vi.fn().mockResolvedValue([doc]),
        }}
      />,
    );
    await user.click(await screen.findByRole("button", { name: "新建 DOC 文档.doc" }));
    expect(
      await screen.findByText(/老版 Office 二进制格式，无法在线预览/),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "下载" })).toBeInTheDocument();
  });

  it("creates a folder and deletes a file after confirmation", async () => {
    const user = userEvent.setup();
    let entries: VaultEntry[] = [file("d1", "绝密笔记.txt", null)];
    const listVaultEntries = vi.fn().mockImplementation(async () => entries);
    const createVaultFolder = vi.fn().mockImplementation(
      async (_parentId: string | null, name: string) => {
        const created = folder("f-new", name);
        entries = [created, ...entries];
        return created;
      },
    );
    const deleteVaultEntry = vi.fn().mockImplementation(async (id: string) => {
      entries = entries.filter((item) => item.id !== id);
    });
    render(
      <VaultPage
        api={{
          getVaultStatus: vi.fn().mockResolvedValue(UNLOCKED),
          listVaultEntries,
          createVaultFolder,
          deleteVaultEntry,
        }}
      />,
    );
    expect(await screen.findByText("绝密笔记.txt")).toBeInTheDocument();
    // 新建文件夹：内联表单
    await user.click(screen.getByRole("button", { name: "新建文件夹" }));
    await user.type(screen.getByLabelText("文件夹名称"), "证件");
    await user.click(screen.getByRole("button", { name: "创建" }));
    expect(createVaultFolder).toHaveBeenCalledWith(null, "证件");
    expect(await screen.findByText("证件")).toBeInTheDocument();
    // 删除文件需要二次确认（文件夹「证件」排在第一行，文件在第二行）
    await user.click(screen.getAllByRole("button", { name: "删除" }).at(-1)!);
    await user.click(screen.getByRole("button", { name: "彻底删除" }));
    expect(deleteVaultEntry).toHaveBeenCalledWith("d1");
    expect(await screen.findByText(/已删除「绝密笔记.txt」/)).toBeInTheDocument();
  });
});
