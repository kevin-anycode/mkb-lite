import { isTauriEnvironment } from "./api/env";

/**
 * Best-effort user notification: Tauri plugin inside the desktop shell,
 * Web Notifications when served directly in the browser (localhost is a
 * secure context, so the API is available).
 */
export async function notifyUser(title: string, body: string): Promise<boolean> {
  try {
    if (isTauriEnvironment()) {
      const notification = await import("@tauri-apps/plugin-notification");
      let granted = await notification.isPermissionGranted();
      if (!granted) {
        granted = (await notification.requestPermission()) === "granted";
      }
      if (!granted) return false;
      notification.sendNotification({ title, body });
      return true;
    }
    if (typeof Notification === "undefined") return false;
    let permission = Notification.permission;
    if (permission === "default") {
      permission = await Notification.requestPermission();
    }
    if (permission !== "granted") return false;
    new Notification(title, { body });
    return true;
  } catch {
    return false;
  }
}
