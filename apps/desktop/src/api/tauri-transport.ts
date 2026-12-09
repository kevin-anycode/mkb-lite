import { invoke } from "@tauri-apps/api/core";

import type { DesktopTransport } from "./client";

export class TauriTransport implements DesktopTransport {
  request<T>(method: string, path: string, body?: unknown): Promise<T> {
    return invoke<T>("api_request", {
      request: { method, path, body: body ?? null },
    });
  }
}

let startupRequest: Promise<void> | undefined;

export async function startLocalService(): Promise<void> {
  startupRequest ??= invoke("start_local_service").then(() => undefined).catch((error: unknown) => {
    startupRequest = undefined;
    throw error;
  });
  await startupRequest;
}
