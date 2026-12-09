# One-Click Local AI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship a Windows 10/11 build in which a non-technical user can install the recommended local AI from Settings, watch real download progress, and use document-grounded question answering without configuring model names or paths.

**Architecture:** The authenticated Python loopback service owns hardware detection, a trusted component catalog, resumable downloads, SHA-256 verification, atomic activation, and a runtime model controller. React only renders safe status and invokes fixed model-management operations. Search and document management stay available throughout installation or failure.

**Tech Stack:** Python 3.12, FastAPI, SQLite, httpx, psutil, FastEmbed, llama.cpp/llama-server, React 19, TypeScript, Tauri 2, Vitest, pytest.

## Global Constraints

- Windows 10 and Windows 11 x64 are the only supported desktop platforms for this release.
- Ordinary users never enter model IDs, URLs, hashes, executable paths, context sizes, or GPU-layer values.
- Documents, questions, answers, knowledge-base names, usernames, and device identifiers never appear in model download requests.
- Model downloads may contact only HTTPS hosts present in the trusted catalog.
- A component becomes active only after every declared file passes size and SHA-256 verification.
- Failed installation never disables keyword search, document management, or source viewing.
- Existing knowledge bases and user data survive model installation, removal, reinstall, and rollback.
- Initial supported profiles are `FAST` and `BALANCED`; `QUALITY` remains visible but unavailable until a verified component is published.
- Tests use local HTTP fixtures and never download multi-gigabyte production models.

---

### Task 1: Hardware report and trusted built-in catalog

**Files:**
- Create: `src/mkb_core/models/__init__.py`
- Create: `src/mkb_core/models/hardware.py`
- Create: `src/mkb_core/models/catalog.py`
- Create: `src/mkb_core/models/builtin-catalog.json`
- Test: `tests/unit/models/test_hardware.py`
- Test: `tests/unit/models/test_catalog.py`

**Interfaces:**
- Produces: `HardwareReport`, `HardwareDetector.detect(models_root)`, `ExperienceProfile`, `ModelCatalog.load_builtin()`, and `ModelCatalog.recommend(report)`.
- Catalog file entries contain literal component ID, version, license, compressed/install bytes, ordered files, HTTPS mirrors, SHA-256, and relative activation paths.

- [ ] **Step 1: Write failing hardware recommendation tests** for the `<12 GiB`, `12–23 GiB`, `>=24 GiB plus >=8 GiB NVIDIA`, and disk-space safety-margin boundaries.
- [ ] **Step 2: Run `uv run pytest tests/unit/models/test_hardware.py -q`** and verify failures are caused by missing model hardware types.
- [ ] **Step 3: Implement deterministic, privacy-safe detection** with `psutil`, `shutil.disk_usage`, Windows version, CPU counts, and a timeout-bounded `nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits` probe.
- [ ] **Step 4: Write failing catalog validation tests** for non-HTTPS URLs, traversal paths, duplicate IDs, invalid SHA-256, negative sizes, unknown hosts, and unavailable `QUALITY` selection.
- [ ] **Step 5: Implement immutable Pydantic catalog models** with `extra="forbid"`, canonical validation, and profile recommendation output containing only user-safe explanations.
- [ ] **Step 6: Run both test files and `uv run mypy src/mkb_core/models`** and verify they pass.
- [ ] **Step 7: Commit** with `feat: add trusted local AI catalog`.

### Task 2: Persistent resumable download and atomic activation

**Files:**
- Create: `src/mkb_core/service/migrations/003_model_installation.sql`
- Create: `src/mkb_core/models/downloader.py`
- Create: `src/mkb_core/models/installation.py`
- Test: `tests/integration/models/test_downloader.py`
- Test: `tests/integration/models/test_installation.py`

**Interfaces:**
- Consumes: `CatalogComponent` and the application `models` directory.
- Produces: `InstallationState`, `InstallationService.status()`, `start(profile)`, `pause()`, `resume()`, `retry()`, and `remove()`.
- `InstallationState.status` is one of `NOT_INSTALLED`, `PENDING`, `DOWNLOADING`, `PAUSED`, `VERIFYING`, `ACTIVATING`, `READY`, `FAILED`, or `CANCELLED` and includes byte totals, current component label, safe error, and `ai_available`.

- [ ] **Step 1: Write failing local-server tests** covering a fresh download, `Range` resume with `If-Range`, a server that ignores `Range`, and a redirect to an untrusted host.
- [ ] **Step 2: Run the downloader tests** and confirm failure because `ResumableDownloader` does not exist.
- [ ] **Step 3: Implement streaming download** with `.part` files, allowlisted HTTPS production URLs, injectable local-test transport, 1 MiB chunks, persisted bytes, response-length validation, and bounded mirror retry.
- [ ] **Step 4: Add failing installation tests** for SHA mismatch, insufficient disk, process restart recovery, atomic activation, removal isolation, and preservation of the last active package.
- [ ] **Step 5: Add migration 003 and implement `InstallationService`** so staging is verified before `Path.replace()` activates an immutable package and atomically rewrites `models/active.json`.
- [ ] **Step 6: Run `uv run pytest tests/integration/models -q` plus database migration tests** and verify pass.
- [ ] **Step 7: Commit** with `feat: install local AI components safely`.

### Task 3: Runtime activation and existing-index upgrade

**Files:**
- Create: `src/mkb_core/runtime/model_controller.py`
- Modify: `src/mkb_core/runtime/model_host.py`
- Modify: `src/mkb_core/runtime/service_host.py`
- Modify: `src/mkb_core/ingest/pipeline.py`
- Test: `tests/integration/runtime/test_model_controller.py`
- Test: `tests/integration/runtime/test_service_host.py`

**Interfaces:**
- Consumes: verified `models/active.json` and package manifests.
- Produces: thread-safe `ManagedEmbeddingProvider`, `ManagedGenerationClient`, and `RuntimeModelController.activate()` / `deactivate()`.
- Installation completion calls `RuntimeModelController.activate()`; no desktop restart is required.

- [ ] **Step 1: Write failing controller tests** proving unavailable delegates degrade safely, verified activation starts a fake llama server, delegate switching is atomic, and failed health checks retain the previous version.
- [ ] **Step 2: Run the controller tests** and verify the missing controller is the failure.
- [ ] **Step 3: Implement managed delegates and activation** with package-root containment checks, manifest hash revalidation, one health-check timeout, and rollback to the previous verified package.
- [ ] **Step 4: Write a failing service integration test** proving an install-completion callback changes `/v1/health` model state without restarting the API.
- [ ] **Step 5: Wire the controller into `ServiceHost`** and pass managed delegates to search, imports, and answers.
- [ ] **Step 6: Expose a public index rebuild operation** and rebuild vector indexes for existing knowledge bases after embedding activation while leaving keyword search online.
- [ ] **Step 7: Run runtime, import, search, and ask suites** and verify installed/uninstalled states both pass.
- [ ] **Step 8: Commit** with `feat: activate installed AI without restart`.

### Task 4: Authenticated model-management API and desktop bridge

**Files:**
- Modify: `src/mkb_core/api/app.py`
- Modify: `src/mkb_core/runtime/service_host.py`
- Modify: `tests/integration/api/test_desktop_contract.py`
- Modify: `apps/desktop/src-tauri/src/commands.rs`
- Modify: `apps/desktop/src-tauri/service-core/src/lib.rs`
- Modify: `apps/desktop/src-tauri/service-core/tests/service_bridge.rs`

**Interfaces:**
- Produces the fixed routes `GET /v1/hardware`, `GET /v1/model-catalog`, `GET /v1/model-installation`, `POST /v1/model-installation/start`, `POST /pause`, `POST /resume`, `POST /retry`, and `DELETE /v1/model-installation`.
- `start` accepts only `{ "profile": "FAST" | "BALANCED" }`; no URL or path fields are accepted.

- [ ] **Step 1: Add failing API contract tests** for authentication, safe response shape, invalid profile rejection, state transitions, and deletion preserving knowledge bases.
- [ ] **Step 2: Run the API test** and verify the routes return 404.
- [ ] **Step 3: Implement request/response models and routes** using the same versioned envelope and safe error mapping as existing endpoints.
- [ ] **Step 4: Add failing Rust whitelist tests** for every new fixed path and for rejection of URL/path query injection.
- [ ] **Step 5: Extend the bridge whitelist** without adding generic proxy access.
- [ ] **Step 6: Run Python API and Rust bridge tests** and verify pass.
- [ ] **Step 7: Commit** with `feat: expose local AI installation API`.

### Task 5: Settings experience, progress, and AI status

**Files:**
- Modify: `apps/desktop/src/api/types.ts`
- Modify: `apps/desktop/src/api/client.ts`
- Modify: `apps/desktop/src/api/client.test.ts`
- Create: `apps/desktop/src/features/settings/LocalAiPanel.tsx`
- Create: `apps/desktop/src/features/settings/LocalAiPanel.test.tsx`
- Modify: `apps/desktop/src/features/settings/SettingsPage.tsx`
- Modify: `apps/desktop/src/features/settings/SettingsPage.test.tsx`
- Modify: `apps/desktop/src/app/App.tsx`
- Modify: `apps/desktop/src/styles.css`

**Interfaces:**
- Produces `ModelApi` methods matching Task 4 and a `LocalAiPanel` that polls every second while active.
- The user sees “快速 / 均衡 / 高质量”, recommendation reason, total size, free space, progress, estimated remaining time, pause/continue/retry, and local privacy copy; no technical model terminology is shown in the primary UI.

- [ ] **Step 1: Add failing client tests** for all model-management routes and payloads.
- [ ] **Step 2: Implement typed client methods** and rerun the client test.
- [ ] **Step 3: Add failing component journeys** for not installed, downloading progress, pause/resume, failure/retry, ready, remove confirmation, and unavailable quality mode.
- [ ] **Step 4: Implement `LocalAiPanel`** with accessible progress semantics, user-safe errors, retry polling after transient service failure, and no raw backend exception text.
- [ ] **Step 5: Integrate the panel into Settings and App** and update Ask status copy so READY is shown as “本地 AI 已就绪”.
- [ ] **Step 6: Run Vitest, ESLint, typecheck, and production frontend build** and verify pass.
- [ ] **Step 7: Commit** with `feat: add one-click local AI settings`.

### Task 6: Windows release, real installation, and acceptance

**Files:**
- Modify: `scripts/build_windows_service.ps1`
- Modify: `tests/unit/test_windows_packaging.py`
- Modify: `apps/desktop/package.json`
- Modify: `apps/desktop/package-lock.json`
- Modify: `apps/desktop/src-tauri/Cargo.toml`
- Modify: `apps/desktop/src-tauri/Cargo.lock`
- Modify: `apps/desktop/src-tauri/tauri.conf.json`
- Create: `docs/release/model-components.md`

**Interfaces:**
- Produces a signed Windows x64 NSIS installer and a documented built-in catalog provenance record with source URL, upstream version, license, size, and SHA-256 for every production component.

- [ ] **Step 1: Add a packaging regression test** that launches the packaged service in a temporary data root and asserts the model catalog and migration 003 are readable.
- [ ] **Step 2: Build the packaged Python service and run the regression test** against the executable.
- [ ] **Step 3: Bump all desktop versions together** and build the GNU-target NSIS package.
- [ ] **Step 4: Install over `F:\MKB` without deleting user data** and verify the current 27-file task and knowledge base remain present.
- [ ] **Step 5: Use the Settings UI to install the local AI** and verify real byte progress, final hashes, active state, no orphan downloader, and automatic model health.
- [ ] **Step 6: Ask a question grounded in an imported document** and verify a non-empty local answer plus source citation; disconnect networking and repeat to prove inference is local.
- [ ] **Step 7: Run full Python, frontend, Rust bridge, lint, typecheck, and build gates**; record installer SHA-256.
- [ ] **Step 8: Commit** with `release: ship one-click local AI`.

## Self-Review

- Spec coverage: hardware recommendation, safe catalog, resume, validation, atomic activation, rollback, API, UI, runtime enablement, vector upgrade, removal isolation, and Windows acceptance each map to a task.
- Scope split: OCR and an all-models-bundled offline installer remain explicitly outside this milestone; neither is required for one-click online installation.
- Placeholder scan: no TBD/TODO steps remain; every task names exact files, interfaces, red tests, implementation behavior, verification, and commit boundary.
- Type consistency: profile values, installation states, controller activation, and API/client names are identical across backend and frontend tasks.
