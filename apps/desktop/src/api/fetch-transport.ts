import type { DesktopTransport } from "./client";
import type { CompareResult, ErrorPayload, VaultUploadResult } from "./types";

const TOKEN_STORAGE_KEY = "mkb.local.token";

/**
 * Reads the one-time launch token (?token=...) into localStorage and strips
 * it from the address bar. The launcher only embeds the token in the initial
 * URL; later visits reuse the stored value. 其余查询参数（如划词搜索的
 * ?view=search 深链）会保留在地址栏，供 App 解析。
 */
export function captureLaunchToken(): string | null {
  const params = new URLSearchParams(window.location.search);
  const fromUrl = params.get("token");
  if (fromUrl) {
    localStorage.setItem(TOKEN_STORAGE_KEY, fromUrl);
    params.delete("token");
    const rest = params.toString();
    window.history.replaceState({}, "", window.location.pathname + (rest ? `?${rest}` : ""));
    return fromUrl;
  }
  return localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function storedToken(): string | null {
  return localStorage.getItem(TOKEN_STORAGE_KEY);
}

/**
 * 右键搜索深链（功能 2）：读取 ?shell=<actionId> 并立即从地址栏清除
 * （replaceState，仿 captureLaunchToken）。动作只消费一次：后续刷新地址栏
 * 已无 shell 参数，服务端 consume 置为 consumed 再兜底防重复。
 */
export function captureShellActionId(): string | null {
  const params = new URLSearchParams(window.location.search);
  const actionId = params.get("shell");
  if (actionId) {
    params.delete("shell");
    const rest = params.toString();
    window.history.replaceState({}, "", window.location.pathname + (rest ? `?${rest}` : ""));
    return actionId;
  }
  return null;
}

/**
 * 原始文件的流式地址：给 <iframe> 做 PDF 原格式预览用。
 * iframe 带不了 Authorization 头，token 走查询参数（服务只监听本机回环地址）。
 */
export function sourceFileUrl(documentId: string): string {
  const token = encodeURIComponent(storedToken() ?? "");
  return `${window.location.origin}/v1/sources/${encodeURIComponent(documentId)}/file?token=${token}`;
}

/**
 * 保险箱条目的解密流地址：新标签页/iframe 预览与下载共用。
 * 服务端解密后 inline 返回；未知类型由浏览器落为下载。
 */
export function vaultEntryContentUrl(entryId: string): string {
  const token = encodeURIComponent(storedToken() ?? "");
  return `${window.location.origin}/v1/vault/entries/${encodeURIComponent(entryId)}/content?token=${token}`;
}

/**
 * 保险箱文件直传：File 内容经 multipart 直接交给服务端加密入库，
 * 不经过 /v1/uploads（那里会留下明文托管副本，违背保险箱语义）。
 */
export async function uploadVaultFilesToService(
  files: File[],
  parentId: string | null,
  token: string,
  baseUrl = window.location.origin,
): Promise<VaultUploadResult> {
  const form = new FormData();
  for (const file of files) {
    form.append("files", file, file.name);
  }
  const query = parentId ? `?parent_id=${encodeURIComponent(parentId)}` : "";
  const response = await fetch(`${baseUrl}/v1/vault/files${query}`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: form,
  });
  const payload = (await response.json().catch(() => null)) as
    | { data?: VaultUploadResult; error?: { code: string; message: string; retryable?: boolean } }
    | null;
  if (!response.ok || !payload?.data) {
    throw {
      code: payload?.error?.code ?? "VAULT_UPLOAD_FAILED",
      message: payload?.error?.message ?? "文件放入保险箱失败，请重试。",
      retryable: payload?.error?.retryable ?? true,
    } satisfies ErrorPayload;
  }
  return payload.data;
}

/**
 * Browser file picking: a hidden input plus an upload to the local service.
 * Returns managed local paths so the normal import pipeline stays unchanged.
 *
 * 取消文件对话框时 Chromium 不派发 change 事件，Promise 必须自行收尾，
 * 否则调用方的 busy 状态永远卡住（聊天附件按钮转圈、发送禁用）。
 */
export function pickFilesInBrowser(): Promise<string[]> {
  return new Promise((resolve, reject) => {
    const input = document.createElement("input");
    input.type = "file";
    input.multiple = true;
    let settled = false;
    const detachFallback = () => window.removeEventListener("focus", onWindowFocus);
    const settle = (finish: () => void) => {
      if (settled) return;
      settled = true;
      detachFallback();
      finish();
    };
    // 用户取消（cancel 事件）或对话框关闭后焦点回到窗口：按取消处理。
    // focus 兜底覆盖不派发 cancel 的旧内核；cancel 先到则 settled 已置位。
    const onWindowFocus = () => {
      window.setTimeout(() => {
        if (!settled && document.hasFocus()) {
          settle(() => resolve([]));
        }
      }, 300);
    };
    input.addEventListener("change", () => {
      // change 已到即视为对话框正常关闭，撤掉取消兜底，
      // 避免随后上传期间焦点事件把 Promise 提前按"取消"resolve 掉。
      detachFallback();
      const files = Array.from(input.files ?? []);
      if (files.length === 0) {
        resolve([]);
        return;
      }
      // 上传失败必须 reject：吞掉后调用方拿到空数组会静默返回，
      // 用户以为文件已发出，对方却什么都收不到。
      uploadFilesForImport(files, storedToken() ?? "").then(resolve, reject);
    });
    input.addEventListener("cancel", () => settle(() => resolve([])));
    input.addEventListener("click", () => {
      window.addEventListener("focus", onWindowFocus);
    });
    input.click();
  });
}

export class FetchTransport implements DesktopTransport {
  constructor(
    private readonly baseUrl: string,
    private readonly token: string,
  ) {}

  async request<T>(method: string, path: string, body?: unknown): Promise<T> {
    let response: Response;
    try {
      response = await fetch(this.baseUrl + path, {
        method,
        headers: {
          ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
          Authorization: `Bearer ${this.token}`,
        },
        body: body !== undefined ? JSON.stringify(body) : undefined,
      });
    } catch {
      throw {
        code: "SERVICE_UNREACHABLE",
        message: "本机服务暂时无法访问，请稍后重试。",
        retryable: true,
      } satisfies ErrorPayload;
    }
    if (response.status === 204) {
      return undefined as T;
    }
    let payload: unknown;
    try {
      payload = await response.json();
    } catch {
      payload = null;
    }
    if (!response.ok) {
      const candidate = (payload as { error?: unknown } | null)?.error;
      if (
        typeof candidate === "object" &&
        candidate !== null &&
        "code" in candidate &&
        "message" in candidate
      ) {
        const error = candidate as { code: string; message: string; retryable?: boolean };
        throw {
          code: error.code,
          message: error.message,
          retryable: error.retryable ?? false,
        } satisfies ErrorPayload;
      }
      throw {
        code: "SERVICE_ERROR",
        message: "本机服务返回了无法解析的响应。",
        retryable: true,
      } satisfies ErrorPayload;
    }
    return payload as T;
  }
}

/**
 * Upload raw files from the browser to the local service and receive the
 * managed local paths for import. Only meaningful in browser mode where the
 * page origin is the service itself.
 */
export async function uploadFilesForImport(
  files: File[],
  token: string,
  baseUrl = window.location.origin,
): Promise<string[]> {
  const form = new FormData();
  for (const file of files) {
    form.append("files", file, file.name);
  }
  const response = await fetch(`${baseUrl}/v1/uploads`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: form,
  });
  if (!response.ok) {
    throw {
      code: "UPLOAD_FAILED",
      message: "文件上传失败，请重试。",
      retryable: true,
    } satisfies ErrorPayload;
  }
  const payload = (await response.json()) as { data: { paths: string[] } };
  return payload.data.paths;
}

/**
 * 浏览器 multipart 对比入口（vite dev 联调用）：把恰好两份文件直接发给
 * /v1/compare/files，返回与按路径对比一致的 CompareResult。
 */
export async function compareFilesForCompare(
  files: [File, File],
  token: string,
  baseUrl = window.location.origin,
): Promise<CompareResult> {
  const form = new FormData();
  for (const file of files) {
    form.append("files", file, file.name);
  }
  const response = await fetch(`${baseUrl}/v1/compare/files`, {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: form,
  });
  const payload = (await response.json().catch(() => null)) as
    | { data?: CompareResult; error?: { code: string; message: string; retryable?: boolean } }
    | null;
  if (!response.ok || !payload?.data) {
    throw {
      code: payload?.error?.code ?? "COMPARE_FAILED",
      message: payload?.error?.message ?? "文档对比失败，请重试。",
      retryable: payload?.error?.retryable ?? true,
    } satisfies ErrorPayload;
  }
  return payload.data;
}
