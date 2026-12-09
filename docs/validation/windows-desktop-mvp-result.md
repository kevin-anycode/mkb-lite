# Windows Desktop MVP Acceptance Result

**Date:** 2026-09-23  
**Decision:** PASS for unsigned internal testing

## Accepted scope

The Windows desktop MVP now provides a Tauri 2 application with local-only service startup,
first-run onboarding, file/folder import, knowledge-base and task views, keyword/hybrid search,
grounded question answering, cited source inspection, and persisted appearance settings. The
interface offers spruce blue, paper warm, midnight blue, and high-contrast themes, two densities,
six accents, and 90–150% text scaling without exposing model or embedding terminology.

## Verification evidence

- Python core: 99 passed, 1 intentionally deselected hardware/model benchmark.
- React/Vitest: 29 passed across 9 test files; TypeScript production build passed.
- Rust bridge: 6 lifecycle/security tests passed; `cargo check` passed.
- Static analysis: Ruff, mypy, and ESLint passed.
- Browser acceptance: onboarding, directory import, unavailable-model keyword search, cited ask,
  source preview, theme switching, and restart persistence passed with no console errors.
- Visual matrix: 4 themes × 4 viewports (1024×700, 1280×720, 1440×900, 1920×1080) ×
  3 scales (100%, 125%, 150%) = 48 combinations; no horizontal overflow.
- axe WCAG 2 A/AA scan: zero violations on the persisted high-contrast application state.
- Packaged service smoke: a clean data directory migrated to schema version 2 and started on a
  random loopback port while reporting the absent model as `UNAVAILABLE`.
- Release lifecycle smoke: the packaged desktop app launched two PyInstaller service processes;
  normal window close removed both, leaving zero orphan processes.

## Installer artifact

- File: `apps/desktop/src-tauri/target/x86_64-pc-windows-gnu/release/bundle/nsis/MKB_0.1.1_x64-setup.exe`
- Size: 73,227,065 bytes
- SHA-256: `D3217AC5A1CFECB5EFF94B27C390A65DD04D18CBEC1C62014E01EFA30540C8EC`
- Signature: unsigned (`NotSigned`), suitable only for internal testing.
- Packaging regression: the explicit GNU target includes `WebView2Loader.dll`; silent installation to
  `F:\MKB` and launch/normal-exit smoke testing passed with zero orphan service processes.

## Known release boundaries

- This package does not yet bundle or automatically download the local embedding and generation
  models. Search remains available; AI answer generation reports unavailable until model
  management is delivered in the next roadmap phase.
- Acceptance was executed on Windows 11. Windows 10 physical-machine coverage, code signing,
  SmartScreen reputation, model/OCR management, online/offline installers, updater rollback, and
  backup/restore remain public-beta gates.
- Payments, OA/ERP connectors, and the email assistant remain later roadmap phases; none are
  represented as finished in this MVP.

## Reproduction

Run `scripts/acceptance_ui.py` through the Web application test server helper, then run the Python,
frontend, and Rust commands recorded in the implementation plan. Build the service with
`scripts/build_windows_service.ps1`, followed by `npm run tauri -- build --bundles nsis` from
`apps/desktop`.
