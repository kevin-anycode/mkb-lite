import { useEffect, useState } from "react";

/**
 * 服务更新检测（部署重启后桌面窗口里的旧页面不会自动刷新）：
 * 定期拉取首页 HTML，对比构建脚本文件名；不一致时提示用户点击刷新，
 * 避免一直停留在旧版本页面上（旧版可能出现样式缺失或功能不全）。
 */
export function UpdateNotice() {
  const [stale, setStale] = useState(false);

  useEffect(() => {
    const currentScript = document.querySelector<HTMLScriptElement>(
      "script[type='module'][src*='/assets/index-']",
    )?.src;
    if (!currentScript) {
      return;
    }
    const currentName = currentScript.split("/").pop();
    let cancelled = false;
    const check = async () => {
      try {
        const response = await fetch(`${window.location.origin}/`, { cache: "no-store" });
        if (!response.ok) {
          return;
        }
        const html = await response.text();
        const match = /assets\/(index-[\w-]+\.js)/.exec(html);
        if (!cancelled && match && match[1] !== currentName) {
          setStale(true);
        }
      } catch {
        // 服务重启窗口期拉取失败不算过期，下一轮再试
      }
    };
    const timer = window.setInterval(check, 30_000);
    void check();
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, []);

  if (!stale) {
    return null;
  }
  return (
    <button
      className="update-notice"
      onClick={() => window.location.reload()}
      title="点击立即刷新到新版本"
      type="button"
    >
      <b>MKB 已更新</b>
      <span>当前窗口还是旧版本，点击刷新后使用（不会丢失数据）</span>
    </button>
  );
}
