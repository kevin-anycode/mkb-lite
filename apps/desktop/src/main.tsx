import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./app/App";
import { UpdateNotice } from "./components/UpdateNotice";
import { MkbClient } from "./api/client";
import { captureLaunchToken, FetchTransport } from "./api/fetch-transport";
import { isTauriEnvironment } from "./api/env";
import { startLocalService, TauriTransport } from "./api/tauri-transport";
import { applyAppearance, loadAppearance } from "./settings/appearance-store";
import "./styles/global.css";

applyAppearance(loadAppearance());

let api: MkbClient;
let startService: (() => Promise<void>) | undefined;

if (isTauriEnvironment()) {
  api = new MkbClient(new TauriTransport());
  startService = startLocalService;
} else {
  const launchToken = captureLaunchToken();
  api = new MkbClient(new FetchTransport(window.location.origin, launchToken ?? ""));
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <>
      <UpdateNotice />
      <App api={api} startService={startService} />
    </>
  </StrictMode>,
);
