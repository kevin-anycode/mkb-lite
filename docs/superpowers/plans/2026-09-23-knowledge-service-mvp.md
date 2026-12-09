# Knowledge Service MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the durable loopback-only knowledge service that lets the Windows desktop application create knowledge bases, import files or directories, monitor jobs, search, ask grounded questions, and open cited source locations.

**Architecture:** Extend the validated `mkb_core` package instead of creating a second retrieval stack. A service layer owns SQLite metadata, durable jobs, ingestion orchestration, retrieval, model supervision, and source access; a FastAPI adapter exposes a versioned `/v1` API bound only to `127.0.0.1` and authenticated with a per-install token. Background workers persist state before doing work, isolate per-file failures, and recover interrupted jobs after restart.

**Tech Stack:** Python 3.12, FastAPI, Uvicorn, Pydantic 2, SQLite/FTS5, FastEmbed/ONNX Runtime, llama.cpp OpenAI-compatible API, watchfiles, httpx, pytest, Ruff, mypy strict.

## Global Constraints

- Windows 10/11 only; paths must support Chinese characters, spaces, read-only sources, and long-path-aware APIs.
- Bind to `127.0.0.1` only; reject non-loopback host configuration and require `Authorization: Bearer <install-token>` on `/v1` routes.
- Default operation is offline; imported content is untrusted data and can never trigger tools or network access.
- Search and source viewing remain available when embedding or generation models are unavailable.
- One file failure never fails the rest of a batch; every failed file records a stable error code and user-safe message.
- All schema changes are monotonic numbered migrations; startup creates a backup before applying a migration.
- Ordinary tests perform no network requests and require no model download.
- Follow TDD for every behavior and keep core line coverage at or above 85%.

---

### Task 1: Service package and versioned configuration

**Files:**
- Modify: `pyproject.toml`
- Create: `src/mkb_core/service/config.py`
- Create: `src/mkb_core/service/paths.py`
- Create: `src/mkb_core/service/__init__.py`
- Test: `tests/unit/service/test_config.py`

**Interfaces:**
- Produces `ServicePaths.for_root(root: Path) -> ServicePaths` with `database`, `indexes`, `models`, `logs`, `backups`, and `install_token` paths.
- Produces `ServiceConfig.load(root: Path) -> ServiceConfig` and `ensure_install_token() -> str`.

- [ ] **Step 1: Write failing path and token tests**

```python
def test_install_token_is_created_once_with_restricted_contents(tmp_path: Path) -> None:
    config = ServiceConfig.load(tmp_path)
    first = config.ensure_install_token()
    second = ServiceConfig.load(tmp_path).ensure_install_token()
    assert first == second
    assert len(first) >= 43
    assert "asus" not in first.casefold()
```

- [ ] **Step 2: Run the focused test and verify failure**

Run: `uv run pytest tests/unit/service/test_config.py -q`  
Expected: FAIL because `mkb_core.service.config` does not exist.

- [ ] **Step 3: Add dependencies and minimal implementation**

Add `fastapi>=0.117,<1`, `uvicorn>=0.36,<1`, `watchfiles>=1.1,<2`, and `platformdirs>=4.4,<5`. Generate the token with `secrets.token_urlsafe(32)`, write it atomically as UTF-8, and never log it.

- [ ] **Step 4: Run tests and static checks**

Run: `uv run pytest tests/unit/service/test_config.py -q && uv run ruff check src tests && uv run mypy src`  
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add pyproject.toml uv.lock src/mkb_core/service tests/unit/service/test_config.py
git commit -m "feat: add local service configuration"
```

### Task 2: Monotonic application database migrations

**Files:**
- Create: `src/mkb_core/service/database.py`
- Create: `src/mkb_core/service/migrations/001_initial.sql`
- Test: `tests/integration/service/test_database.py`

**Interfaces:**
- Produces `ApplicationDatabase.open(path: Path, backup_directory: Path) -> ApplicationDatabase`.
- Produces tables `knowledge_bases`, `library_documents`, `import_roots`, `jobs`, `job_items`, `conversations`, `messages`, `favorites`, `settings`, and `schema_migrations`.

- [ ] **Step 1: Write migration and restart tests**

```python
def test_database_migrates_once_and_reopens(tmp_path: Path) -> None:
    first = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    assert first.schema_version == 1
    first.close()
    second = ApplicationDatabase.open(tmp_path / "app.db", tmp_path / "backups")
    assert second.schema_version == 1
```

- [ ] **Step 2: Verify the test fails**

Run: `uv run pytest tests/integration/service/test_database.py -q`  
Expected: FAIL because the database and migration are absent.

- [ ] **Step 3: Implement transactional migrations and backups**

Use SQLite WAL mode, foreign keys, `busy_timeout=5000`, UTC ISO-8601 timestamps, UUID text IDs, and a unique normalized source path per knowledge base. Before version `N` changes an existing database, copy it to `backups/app-before-N-<timestamp>.db`.

- [ ] **Step 4: Verify migration rollback and reopen behavior**

Run: `uv run pytest tests/integration/service/test_database.py -q`  
Expected: PASS, including a deliberately invalid migration fixture that leaves the prior version readable.

- [ ] **Step 5: Commit**

```powershell
git add src/mkb_core/service/database.py src/mkb_core/service/migrations tests/integration/service/test_database.py
git commit -m "feat: add durable application database"
```

### Task 3: Knowledge-base and document catalog

**Files:**
- Create: `src/mkb_core/service/catalog.py`
- Create: `src/mkb_core/domain/library.py`
- Test: `tests/unit/service/test_catalog.py`

**Interfaces:**
- Produces `KnowledgeBase(id, name, color, created_at, document_count)`.
- Produces `Catalog.create_knowledge_base(name: str, color: str)`, `list_knowledge_bases()`, `rename_knowledge_base()`, and `delete_knowledge_base()`.
- Produces `Catalog.upsert_document(...)`, `mark_document_missing(...)`, and paged document listing.

- [ ] **Step 1: Write CRUD, duplicate-name, and delete-isolation tests**

Assert names are trimmed, case-insensitive duplicates are rejected, deleting one library does not delete another, and document counters are derived from rows rather than cached guesses.

- [ ] **Step 2: Verify failure**

Run: `uv run pytest tests/unit/service/test_catalog.py -q`  
Expected: FAIL because catalog contracts are absent.

- [ ] **Step 3: Implement the catalog with stable error codes**

Use `KNOWLEDGE_BASE_NAME_CONFLICT`, `KNOWLEDGE_BASE_NOT_FOUND`, and `DOCUMENT_NOT_FOUND`. Return frozen Pydantic models; do not leak SQL rows outside the repository.

- [ ] **Step 4: Run focused and regression tests**

Run: `uv run pytest tests/unit/service/test_catalog.py tests/integration/storage -q`  
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/mkb_core/domain/library.py src/mkb_core/service/catalog.py tests/unit/service/test_catalog.py
git commit -m "feat: manage knowledge bases and documents"
```

### Task 4: Durable import jobs and batch ingestion

**Files:**
- Create: `src/mkb_core/service/jobs.py`
- Create: `src/mkb_core/service/importer.py`
- Modify: `src/mkb_core/ingest/pipeline.py`
- Test: `tests/integration/service/test_import_jobs.py`

**Interfaces:**
- Produces `ImportRequest(knowledge_base_id, paths, recursive, managed_copy)`.
- Produces `JobService.enqueue_import(request) -> Job`, `claim_next() -> Job | None`, `cancel(job_id)`, and `recover_interrupted()`.
- Produces item states `PENDING`, `RUNNING`, `SUCCEEDED`, `UNCHANGED`, `FAILED`, `CANCELLED` and aggregate progress counts.

- [ ] **Step 1: Write failure-isolation and restart-recovery tests**

Create one valid text file, one unsupported file, and one unreadable fixture. Assert the job completes with two item failures without losing the successful index, and a `RUNNING` job becomes `PENDING` after simulated restart.

- [ ] **Step 2: Verify failure**

Run: `uv run pytest tests/integration/service/test_import_jobs.py -q`  
Expected: FAIL because job persistence is absent.

- [ ] **Step 3: Implement enumeration, persistence, and worker boundaries**

Normalize and de-duplicate paths, enumerate supported files deterministically, reject paths that disappear before processing with `SOURCE_NOT_FOUND`, and commit each item result independently. Rebuild the vector index once per completed batch rather than once per file.

- [ ] **Step 4: Verify job behavior**

Run: `uv run pytest tests/integration/service/test_import_jobs.py tests/integration/ingest -q`  
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/mkb_core/service/jobs.py src/mkb_core/service/importer.py src/mkb_core/ingest/pipeline.py tests/integration/service/test_import_jobs.py
git commit -m "feat: add recoverable file and directory imports"
```

### Task 5: Directory monitoring and incremental reconciliation

**Files:**
- Create: `src/mkb_core/service/watcher.py`
- Test: `tests/integration/service/test_watcher.py`

**Interfaces:**
- Produces `DirectoryWatcher.register(knowledge_base_id: str, root: Path) -> ImportRoot`.
- Produces `reconcile(root_id: str) -> ReconcileResult` for create, modify, rename, move, delete, and overflow recovery.

- [ ] **Step 1: Write deterministic reconciliation tests**

Test add, modify, rename, delete, duplicate-content paths, watcher event coalescing, and a missed-event full scan. Use a fake event source so tests do not depend on timing.

- [ ] **Step 2: Verify failure**

Run: `uv run pytest tests/integration/service/test_watcher.py -q`  
Expected: FAIL because watcher reconciliation is absent.

- [ ] **Step 3: Implement watchfiles adapter plus scan-based source of truth**

Debounce for 750ms, fingerprint before scheduling, store file identity where Windows exposes it, and fall back to content hash plus normalized path. Network mapped drives use periodic scan mode rather than relying only on filesystem events.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/integration/service/test_watcher.py -q`  
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/mkb_core/service/watcher.py tests/integration/service/test_watcher.py
git commit -m "feat: monitor imported directories incrementally"
```

### Task 6: Product search service and source locators

**Files:**
- Create: `src/mkb_core/service/search.py`
- Create: `src/mkb_core/service/sources.py`
- Test: `tests/integration/service/test_search_service.py`

**Interfaces:**
- Produces `SearchService.search(query, knowledge_base_ids, filters, page, page_size) -> SearchPage`.
- Produces `SourceService.get_excerpt(document_id, chunk_id) -> SourceExcerpt` and `reveal_path(document_id) -> Path` without launching external applications.

- [ ] **Step 1: Write pagination, filters, highlighting, and locator tests**

Assert exact identifiers outrank semantic matches, filters cover file type/date/library, snippets use escaped highlight spans, and locators preserve page/slide/cell/line values.

- [ ] **Step 2: Verify failure**

Run: `uv run pytest tests/integration/service/test_search_service.py -q`  
Expected: FAIL because product-facing search contracts are absent.

- [ ] **Step 3: Implement stable DTOs over `HybridRetriever`**

Never return local absolute paths in search payloads; expose path only through the authenticated source endpoint. When embedding is missing, set `semantic_available=false` and return keyword results normally.

- [ ] **Step 4: Run tests and the fixed retrieval benchmark**

Run: `uv run pytest tests/integration/service/test_search_service.py -q && uv run mkb-validate run --manifest benchmark/corpus-manifest.json --state artifacts/service-search-check --report artifacts/reports/service-search-check.json`  
Expected: PASS and retrieval gates unchanged.

- [ ] **Step 5: Commit**

```powershell
git add src/mkb_core/service/search.py src/mkb_core/service/sources.py tests/integration/service/test_search_service.py
git commit -m "feat: expose product search and source locations"
```

### Task 7: Conversations and grounded ask service

**Files:**
- Create: `src/mkb_core/service/conversations.py`
- Create: `src/mkb_core/service/ask.py`
- Test: `tests/integration/service/test_ask_service.py`

**Interfaces:**
- Produces `AskService.ask(question, knowledge_base_ids, conversation_id=None) -> AskResult`.
- Produces persisted user/assistant messages with citation snapshots and statuses `COMPLETED`, `REFUSED`, `MODEL_UNAVAILABLE`, `FAILED`.

- [ ] **Step 1: Write grounded, refusal, model-unavailable, and history tests**

Assert low-confidence evidence never calls the model, unknown citation IDs become refusals, model failure retains the user question, and deletion of a source does not erase the citation snapshot from history.

- [ ] **Step 2: Verify failure**

Run: `uv run pytest tests/integration/service/test_ask_service.py -q`  
Expected: FAIL because conversation services are absent.

- [ ] **Step 3: Implement retrieval-to-answer orchestration**

Use at most three gated evidence chunks, retain the validated 0.57 threshold as versioned model configuration, and return a Chinese user-safe failure while recording the technical error only in local logs.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/integration/service/test_ask_service.py tests/unit/generation -q`  
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/mkb_core/service/conversations.py src/mkb_core/service/ask.py tests/integration/service/test_ask_service.py
git commit -m "feat: add grounded conversations"
```

### Task 8: Loopback HTTP API and authentication

**Files:**
- Create: `src/mkb_core/api/app.py`
- Create: `src/mkb_core/api/dependencies.py`
- Create: `src/mkb_core/api/routes/*.py`
- Create: `src/mkb_core/api/__init__.py`
- Test: `tests/integration/api/test_api.py`

**Interfaces:**
- Produces `/health`, `/v1/knowledge-bases`, `/v1/imports`, `/v1/jobs`, `/v1/search`, `/v1/ask`, `/v1/conversations`, and `/v1/sources/{document_id}/{chunk_id}`.
- Produces one JSON error envelope: `{"error":{"code":str,"message":str,"retryable":bool}}`.

- [ ] **Step 1: Write API contract and authorization tests**

Use FastAPI `TestClient`; assert `/health` excludes secrets, every `/v1` route returns 401 without the token, invalid inputs return stable 422 envelopes, and successful DTOs contain `schema_version: 1`.

- [ ] **Step 2: Verify failure**

Run: `uv run pytest tests/integration/api/test_api.py -q`  
Expected: FAIL because the API package is absent.

- [ ] **Step 3: Implement thin route adapters**

Routes validate and translate only; business logic stays in services. Configure CORS with no wildcard, disable documentation outside development, cap request bodies at 2MiB, and never accept a caller-supplied shell command or model URL.

- [ ] **Step 4: Run contract tests**

Run: `uv run pytest tests/integration/api/test_api.py -q`  
Expected: PASS.

- [ ] **Step 5: Commit**

```powershell
git add src/mkb_core/api tests/integration/api/test_api.py
git commit -m "feat: expose authenticated loopback API"
```

### Task 9: Service runtime, model supervision, and graceful shutdown

**Files:**
- Create: `src/mkb_core/runtime/service_host.py`
- Create: `src/mkb_core/runtime/model_host.py`
- Modify: `src/mkb_core/cli.py`
- Test: `tests/integration/runtime/test_service_host.py`

**Interfaces:**
- Produces CLI `mkb-service serve --data-root PATH --host 127.0.0.1 --port 0`.
- Prints one startup JSON line containing `port`, `pid`, `schema_version`, and `model_status`, but never the token.
- Owns llama.cpp startup, health, restart backoff, and shutdown; search remains ready when model status is unavailable.

- [ ] **Step 1: Write subprocess lifecycle tests with a fake llama server**

Assert random-port startup, forbidden non-loopback host, one restart after crash, search-ready/model-unavailable state, Ctrl+C cleanup, and no orphan child process.

- [ ] **Step 2: Verify failure**

Run: `uv run pytest tests/integration/runtime/test_service_host.py -q`  
Expected: FAIL because runtime hosts are absent.

- [ ] **Step 3: Implement runtime composition and CLI entry point**

Start Uvicorn programmatically, use `Start-Process -WindowStyle Hidden` only in the later desktop launcher, bind model server to loopback, and use exponential retry delays of 1, 2, 5, then 10 seconds capped at three automatic restarts per hour.

- [ ] **Step 4: Run lifecycle and regression tests**

Run: `uv run pytest tests/integration/runtime tests/integration/api -q`  
Expected: PASS and no child process remains.

- [ ] **Step 5: Commit**

```powershell
git add src/mkb_core/runtime src/mkb_core/cli.py pyproject.toml uv.lock tests/integration/runtime
git commit -m "feat: run the local knowledge service"
```

### Task 10: End-to-end acceptance and desktop API handoff

**Files:**
- Create: `tests/e2e/test_knowledge_service.py`
- Create: `docs/api/openapi-v1.json`
- Create: `docs/validation/knowledge-service-mvp-result.md`
- Modify: `docs/superpowers/plans/2026-09-23-release-roadmap.md`

**Interfaces:**
- Produces a frozen OpenAPI document consumed by the Tauri/React desktop plan.
- Produces an acceptance report covering import, restart recovery, search fallback, ask/refusal, source lookup, and clean shutdown.

- [ ] **Step 1: Write the end-to-end user journey**

Start the service on a random port, create a library, import a directory containing mixed fixtures, poll the durable job, search an identifier, ask a cited question with a fake local model, restart, verify persistence, and fetch the cited source excerpt.

- [ ] **Step 2: Run the journey and fix only evidenced failures**

Run: `uv run pytest tests/e2e/test_knowledge_service.py -q`  
Expected: PASS without network access.

- [ ] **Step 3: Export and freeze OpenAPI**

Serialize `create_app(...).openapi()` with sorted keys and UTF-8 indentation to `docs/api/openapi-v1.json`; validate that secrets, absolute paths, and internal exception strings are absent.

- [ ] **Step 4: Run full quality gates**

```powershell
uv run pytest -m "not external_model" --cov=mkb_core --cov-report=term-missing
uv run ruff check src tests
uv run mypy src
git diff --check
```

Expected: all tests pass, core coverage is at least 85%, and the worktree is clean after the acceptance commit.

- [ ] **Step 5: Record result and commit**

```powershell
git add tests/e2e docs/api docs/validation/knowledge-service-mvp-result.md docs/superpowers/plans/2026-09-23-release-roadmap.md
git commit -m "docs: accept knowledge service MVP"
```

## Plan self-review

- **Spec coverage:** Knowledge bases, file/directory import, durable jobs, directory monitoring, hybrid search, grounded ask, citations, model-unavailable fallback, source lookup, and a versioned local API each have an owning task.
- **Boundary:** OCR, desktop UI, installer, updater, licensing, payments, backup, structured analysis, and OA/ERP connectors remain in their separately approved roadmap phases.
- **Security:** The API is loopback-only and authenticated; imported data cannot select tools, URLs, or commands; errors and OpenAPI omit secrets and absolute paths.
- **Type consistency:** `ServicePaths`, `ApplicationDatabase`, `Catalog`, `JobService`, `SearchService`, `SourceService`, and `AskService` are defined before their API/runtime consumers.
- **Completeness:** Every task has a failing test, exact command, implementation boundary, passing check, and commit.
