import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { pickFilesInBrowser } from "./fetch-transport";

/**
 * 回归背景：聊天窗口（Edge --app）点回形针后取消系统文件对话框，
 * Chromium 不派发 change 事件，Promise 永不 resolve，busy 卡在
 * "attach"——附件按钮一直转圈、发送按钮永久禁用。
 */

type InputListener = (event: Event) => void;

class FakeFileInput {
  listeners: Record<string, InputListener[]> = {};
  files: File[] = [];
  clickCount = 0;

  addEventListener(type: string, listener: InputListener) {
    (this.listeners[type] ??= []).push(listener);
  }

  click() {
    this.clickCount += 1;
  }

  dispatch(type: string) {
    for (const listener of this.listeners[type] ?? []) {
      listener(new Event(type));
    }
  }
}

let fakeInput: FakeFileInput | null = null;

describe("pickFilesInBrowser", () => {
  beforeEach(() => {
    localStorage.setItem("mkb.local.token", "test-token");
    fakeInput = null;
    // 拦截 createElement，让隐藏 input 可被测试驱动。
    vi.spyOn(document, "createElement").mockImplementation(((tag: string) => {
      if (tag === "input") {
        fakeInput = new FakeFileInput();
        return fakeInput as unknown as HTMLInputElement;
      }
      return document.createElementNS(null, tag);
    }) as typeof document.createElement);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("cancel 事件后以空数组收尾（不再悬挂）", async () => {
    const pending = pickFilesInBrowser();
    expect(fakeInput?.clickCount).toBe(1);

    fakeInput!.dispatch("cancel");

    await expect(pending).resolves.toEqual([]);
  });

  it("旧内核不派发 cancel：窗口重新聚焦后按取消收尾", async () => {
    vi.useFakeTimers();
    Object.defineProperty(document, "hasFocus", { value: () => true, configurable: true });
    const pending = pickFilesInBrowser();

    // 对话框关闭后焦点回到窗口且没有任何 change 事件。
    fakeInput!.dispatch("click");
    window.dispatchEvent(new Event("focus"));
    await vi.advanceTimersByTimeAsync(400);

    await expect(pending).resolves.toEqual([]);
    vi.useRealTimers();
  });

  it("选中文件：change 后撤掉焦点兜底，上传期间再聚焦也不改写结果", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({
      ok: true,
      json: async () => ({ data: { paths: ["C:/managed/a.txt"] } }),
    })));
    const pending = pickFilesInBrowser();
    fakeInput!.files = [new File(["x"], "a.txt")];

    fakeInput!.dispatch("change");
    // change 之后窗口重新聚焦也不应把结果改写成"取消"。
    window.dispatchEvent(new Event("focus"));

    await expect(pending).resolves.toEqual(["C:/managed/a.txt"]);
  });
});
