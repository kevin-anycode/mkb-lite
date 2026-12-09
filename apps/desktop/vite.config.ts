import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

// 浏览器联调：MKB_SERVICE_ORIGIN 指向本机服务时，把 API 代理到开发端口。
// 例如 MKB_SERVICE_ORIGIN=http://127.0.0.1:7490 npx vite。Tauri 开发不受影响。
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ".", "");
  const serviceOrigin = env.MKB_SERVICE_ORIGIN;

  return {
    plugins: [react()],
    clearScreen: false,
    server: {
      host: "127.0.0.1",
      port: 1420,
      strictPort: true,
      proxy: serviceOrigin
        ? {
            "/v1": { target: serviceOrigin, changeOrigin: true },
            "/health": { target: serviceOrigin, changeOrigin: true },
          }
        : undefined,
    },
    test: {
      environment: "jsdom",
      globals: true,
      setupFiles: "./src/test/setup.ts",
    },
  };
});
