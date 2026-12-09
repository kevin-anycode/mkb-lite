# Windows Desktop MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver the installable Windows 10/11 desktop experience for importing local documents, searching, asking cited questions, previewing sources, monitoring tasks, and choosing one of four accessible themes without exposing model terminology.

**Architecture:** Add a Tauri 2 shell with a React 19/TypeScript/Vite frontend under `apps/desktop`. The Rust shell owns local-service launch, token delivery, native file/folder pickers, window lifecycle, and source reveal; React consumes a generated typed client for the frozen loopback API. Feature folders own pages while a shared design-token layer keeps all themes geometrically identical.

**Tech Stack:** Tauri 2, Rust stable, React 19, TypeScript 5, Vite 7, React Router 7, TanStack Query 5, Zustand 5, Lucide React, Vitest, Testing Library, Playwright, axe-core.

## Global Constraints

- Windows 10/11 only; minimum window 1024×700 and validation at 125%/150% scaling.
- Use `design-system/mkb/MASTER.md`; iOS-inspired cards with Windows keyboard, pointer, context-menu, and focus behavior.
- Themes are token-only: `spruce-blue`, `paper-warm`, `midnight-blue`, and `high-contrast`.
- Search and source preview remain usable when generation is unavailable.
- The frontend never reads the install token from disk and never receives unrestricted shell execution.
- Imported content is untrusted text; render as text, never as executable HTML.
- Every behavior follows red-green-refactor; ordinary tests require no network or downloaded model.

---

### Task 1: Complete the desktop-facing API contract

**Files:**
- Modify: `src/mkb_core/service/catalog.py`, `src/mkb_core/service/jobs.py`, `src/mkb_core/service/conversations.py`
- Modify: `src/mkb_core/api/app.py`
- Test: `tests/integration/api/test_desktop_contract.py`
- Regenerate: `docs/api/openapi-v1.json`

**Interfaces:** Produces paged documents, job list/cancel, conversation list, knowledge-base rename/delete, and authenticated source-reveal-path endpoints. Every response keeps `schema_version: 1`; only the reveal command may contain an absolute path and it never launches a process.

- [ ] Write failing contract tests for `PATCH/DELETE /v1/knowledge-bases/{id}`, `GET /v1/knowledge-bases/{id}/documents`, `GET /v1/jobs`, `POST /v1/jobs/{id}/cancel`, `GET /v1/conversations`, and `GET /v1/sources/{document_id}/path`.
- [ ] Run `uv run pytest tests/integration/api/test_desktop_contract.py -q` and verify the routes are absent.
- [ ] Add thin authenticated routes and the minimal service methods, keeping absolute paths out of all non-reveal DTOs.
- [ ] Regenerate sorted UTF-8 OpenAPI and assert it contains no token, user directory, or exception string.
- [ ] Run API tests, Ruff, and mypy; commit `feat: complete desktop API contract`.

### Task 2: Scaffold the Tauri/React application and quality gates

**Files:**
- Create: `apps/desktop/package.json`, `apps/desktop/vite.config.ts`, `apps/desktop/tsconfig.json`
- Create: `apps/desktop/src-tauri/Cargo.toml`, `apps/desktop/src-tauri/tauri.conf.json`, `apps/desktop/src-tauri/src/lib.rs`
- Create: `apps/desktop/src/main.tsx`, `apps/desktop/src/app/App.tsx`
- Test: `apps/desktop/src/app/App.test.tsx`

**Interfaces:** Produces `npm run dev`, `npm run test`, `npm run lint`, `npm run typecheck`, and `npm run tauri build`; the application window is 1360×860 with a 1024×700 minimum.

- [ ] Add a failing smoke test expecting the six primary navigation destinations.
- [ ] Scaffold Tauri 2 and Vite without telemetry or runtime CDN assets.
- [ ] Add Vitest/Testing Library and deterministic test setup.
- [ ] Make the smoke test pass with semantic placeholder routes only.
- [ ] Run frontend tests/typecheck plus `cargo check`; commit `feat: scaffold Windows desktop app`.

### Task 3: Implement design tokens, themes, density, and typography

**Files:**
- Create: `apps/desktop/src/styles/tokens.css`, `themes.css`, `global.css`
- Create: `apps/desktop/src/settings/appearance-store.ts`
- Test: `apps/desktop/src/settings/appearance-store.test.ts`

**Interfaces:** Produces persisted `AppearanceSettings { theme, followSystem, density, typeScale, accent }` and applies settings through root data attributes/CSS variables.

- [ ] Write failing tests for four themes, system mode, two densities, 90–150% scale, six accents, and invalid-setting recovery.
- [ ] Implement token-only themes using Windows system fonts, visible focus, 36px targets, reduced motion, and WCAG 4.5:1 text contrast.
- [ ] Verify settings survive reload without layout-specific theme branches.
- [ ] Run unit tests and axe checks; commit `feat: add accessible appearance system`.

### Task 4: Add the secure local-service bridge and typed client

**Files:**
- Create: `apps/desktop/src-tauri/src/service.rs`, `commands.rs`
- Create: `apps/desktop/src/api/client.ts`, `types.ts`, `provider.tsx`
- Test: Rust lifecycle tests and `apps/desktop/src/api/client.test.ts`

**Interfaces:** Rust produces `start_local_service`, `service_status`, `pick_files`, `pick_directory`, and `reveal_source`; React produces `MkbClient` with typed methods matching OpenAPI v1.

- [ ] Write failing tests for token injection, non-loopback rejection, startup JSON parsing, graceful cleanup, 401 translation, and path-free normal responses.
- [ ] Launch `mkb-service` hidden, keep the token inside Rust state, and proxy authenticated requests through constrained Tauri commands.
- [ ] Generate/check TypeScript DTOs from `docs/api/openapi-v1.json` and add user-safe error mapping.
- [ ] Run Rust and frontend tests; commit `feat: bridge desktop to local service`.

### Task 5: Build the responsive application shell and onboarding

**Files:**
- Create: `apps/desktop/src/app/AppShell.tsx`, `routes.tsx`
- Create: `apps/desktop/src/onboarding/OnboardingPage.tsx`
- Create: `apps/desktop/src/components/navigation/*`, `components/layout/*`
- Test: shell/onboarding component tests

**Interfaces:** Produces collapsible navigation, center workspace, responsive inspector slot, service/model status, and a three-step first-run flow using “快速/均衡/高质量” language only.

- [ ] Write failing keyboard, minimum-size, inspector-overlay, and first-run persistence tests.
- [ ] Implement Search, Ask, Knowledge Bases, Favorites, Tasks, and Settings navigation with Lucide icons.
- [ ] Implement file/folder selection, indexing progress, and clickable example questions.
- [ ] Verify no model/embedding jargon is shown; commit `feat: add desktop shell and onboarding`.

### Task 6: Build knowledge-base, import, and task-center flows

**Files:**
- Create: `apps/desktop/src/features/libraries/*`
- Create: `apps/desktop/src/features/tasks/*`
- Test: library/import/task component tests

**Interfaces:** Supports create/rename/delete, single-file and directory import, paged document status, partial failures, retry/cancel, and persistent task progress.

- [ ] Write failing tests for a mixed-success directory import and destructive confirmation.
- [ ] Implement optimistic-safe mutations with TanStack Query invalidation and plain-language status copy.
- [ ] Preserve completed items when one file fails and expose a diagnostic detail drawer.
- [ ] Run tests and commit `feat: manage libraries and imports`.

### Task 7: Build Search, Ask, and source inspector

**Files:**
- Create: `apps/desktop/src/features/search/*`, `features/ask/*`, `features/sources/*`
- Test: search/ask/source component tests

**Interfaces:** Search exposes filters and understandable match labels; Ask streams UI state around persisted results; citations open a source inspector and authenticated reveal action.

- [ ] Write failing tests for escaped snippets, filters, model-unavailable fallback, refusal, citation navigation, and inspector overlay below 1180px.
- [ ] Implement Search and Ask as peer routes, never render server text with `dangerouslySetInnerHTML`, and show citations beside each factual answer.
- [ ] Add copy, favorite-ready actions, keyboard shortcuts, and original-file reveal.
- [ ] Run tests/axe and commit `feat: add search ask and cited sources`.

### Task 8: Settings, visual regression, and Windows desktop acceptance

**Files:**
- Create: `apps/desktop/src/features/settings/*`
- Create: `apps/desktop/e2e/desktop.spec.ts`, `playwright.config.ts`
- Create: `docs/validation/windows-desktop-mvp-result.md`
- Modify: `docs/superpowers/plans/2026-09-23-release-roadmap.md`

**Interfaces:** Produces an installable unsigned internal-test `.msi`/NSIS bundle and an acceptance report; signing remains installer-phase work.

- [ ] Add Playwright journeys for onboarding, directory import, search, cited ask, source preview, theme switching, restart persistence, and model-unavailable search.
- [ ] Capture/compare 1024×700, 1280×720, 1440×900, and 1920×1080 at 100%/125%/150% scale for all four themes.
- [ ] Run Vitest, TypeScript, ESLint, Playwright, axe, Cargo tests/check, backend tests, Ruff, and mypy.
- [ ] Build the Tauri Windows bundle, smoke-test launch/exit/no orphan process, record results, and commit `docs: accept Windows desktop MVP`.

## Plan self-review

- Covers the approved shell, onboarding, four themes, scaling, import, task, search, ask, citation, source, settings, and degradation flows.
- Preserves the local-service security boundary and assigns native capabilities only to constrained Rust commands.
- Keeps model download/OCR, signing, updater, licensing, payment, connectors, and email automation in their later roadmap phases.
- Contains no placeholders; every task has concrete files, interfaces, failing tests, verification, and a commit boundary.
