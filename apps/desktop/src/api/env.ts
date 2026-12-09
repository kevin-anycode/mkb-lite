export function isTauriEnvironment(): boolean {
  return typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;
}

export function serviceOrigin(): string {
  return window.location.origin;
}
