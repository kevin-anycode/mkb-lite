# MKB Technical Validation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a repeatable Windows benchmark harness proving that MKB can parse representative office documents, retrieve exact and semantic evidence, generate citation-grounded answers through a local llama.cpp server, and meet the approved CPU-only quality and performance gates.

**Architecture:** A Python 3.12 package contains reusable domain, parsing, indexing, retrieval, and answer-validation units. SQLite stores metadata and FTS5 trigram indexes; NumPy provides the deliberately simple validation-stage vector index; embedding and generation are dependency-inverted so deterministic test doubles and real local models use the same interfaces. A Typer CLI builds a benchmark corpus, runs queries, records latency/resource metrics, and emits a machine-readable report plus a go/no-go Markdown summary.

**Tech Stack:** Python 3.12, uv, Pydantic 2, Typer, SQLite FTS5, NumPy, FastEmbed/ONNX Runtime, pypdf, python-docx, python-pptx, openpyxl, httpx, psutil, pytest, Ruff, mypy.

## Global Constraints

- Target Windows 10 22H2 and supported Windows 11 versions.
- Baseline machine: 16GB RAM with no discrete GPU.
- Default operation is offline; tests must not make network requests unless explicitly marked `external_model`.
- Source documents are untrusted data and cannot alter system instructions or trigger tools.
- Search and source preview must remain usable when generation is unavailable.
- Facts generated from a knowledge base require validated source locators.
- Exact release gates: Top-10 retrieval hit rate ≥90%, exact-field query success ≥98%, citation support accuracy ≥90%, unsupported-answer rate ≤5%, and warm search P95 ≤2 seconds on the 10,000-document benchmark.
- Runtime and tests use Python 3.12 through uv; do not rely on the machine's default Python.
- Model binaries and weights live under ignored `artifacts/` and are never committed.

---

## Planned file structure

```text
pyproject.toml                         Package metadata, dependencies, CLI and tool configuration
uv.lock                               Reproducible Python dependency lock
src/mkb_core/domain/models.py         Immutable document, block, chunk, locator and result types
src/mkb_core/domain/errors.py         Stable user-facing error codes
src/mkb_core/ingest/fingerprint.py    Stable file identity and content hashing
src/mkb_core/ingest/pipeline.py       Parse, chunk and atomically index one source
src/mkb_core/parsing/base.py          Parser protocol and parsed block contract
src/mkb_core/parsing/registry.py      Extension-to-parser dispatch
src/mkb_core/parsing/*.py             Text, PDF, DOCX, PPTX and XLSX parsers
src/mkb_core/chunking/window.py       Locator-preserving text chunking
src/mkb_core/storage/schema.sql       SQLite schema and FTS5 virtual table
src/mkb_core/storage/sqlite_store.py  Metadata, chunks, transactions and keyword search
src/mkb_core/embedding/base.py        Embedding provider protocol
src/mkb_core/embedding/hash.py        Deterministic unit-test embeddings
src/mkb_core/embedding/fastembed.py   Local ONNX embedding adapter
src/mkb_core/vector/numpy_index.py    Validation-stage persistent cosine index
src/mkb_core/retrieval/hybrid.py      Keyword/vector fusion and filters
src/mkb_core/generation/client.py     llama.cpp OpenAI-compatible HTTP client
src/mkb_core/generation/answer.py     Evidence prompt, JSON parsing and citation validation
src/mkb_core/benchmark/*.py           Corpus manifest, metrics, runner and report generation
src/mkb_core/cli.py                   `mkb-validate` commands
tests/unit/**                         Offline deterministic unit tests
tests/integration/**                  SQLite, parsing and mocked-model integration tests
tests/fixtures/corpus/**              Small committed plain-text benchmark fixtures
benchmark/corpus-manifest.json        Query, expected source and exact-field labels
benchmark/model-candidates.json       Local model candidate metadata and acceptance inputs
scripts/run-validation.ps1            Reproducible Windows validation entry point
artifacts/                             Ignored models, binaries, generated indexes and reports
```

### Task 1: Reproducible Python package and quality gates

**Files:**
- Create: `pyproject.toml`
- Create: `src/mkb_core/__init__.py`
- Create: `src/mkb_core/cli.py`
- Create: `tests/unit/test_runtime.py`
- Modify: `.gitignore`

**Interfaces:**
- Produces CLI entry point `mkb-validate = mkb_core.cli:app`.
- Produces package constant `mkb_core.__version__: str`.
- All later tasks run through `uv run` and inherit Ruff, mypy and pytest settings.

- [ ] **Step 1: Write the runtime test**

```python
import sys
import mkb_core


def test_runtime_and_package_version() -> None:
    assert sys.version_info[:2] == (3, 12)
    assert mkb_core.__version__ == "0.1.0"
```

- [ ] **Step 2: Run the test and verify the package is missing**

Run: `uv run --python 3.12 pytest tests/unit/test_runtime.py -q`

Expected: FAIL because `pyproject.toml` and `mkb_core` do not exist.

- [ ] **Step 3: Add package configuration and minimal CLI**

Set `requires-python = ">=3.12,<3.13"`; add runtime dependencies `pydantic`, `typer`, `numpy`, `pypdf`, `python-docx`, `python-pptx`, `openpyxl`, `httpx`, `psutil`, and `fastembed`; add development dependencies `pytest`, `pytest-cov`, `ruff`, and `mypy`. Configure Ruff for Python 3.12 with an 100-character line length, mypy strict mode, and pytest test paths. Implement `__version__ = "0.1.0"` and a Typer application whose `version` command prints that value.

- [ ] **Step 4: Lock dependencies and run all foundation checks**

Run:

```powershell
uv lock --python 3.12
uv run --python 3.12 pytest tests/unit/test_runtime.py -q
uv run --python 3.12 ruff check src tests
uv run --python 3.12 mypy src
uv run --python 3.12 mkb-validate version
```

Expected: all checks pass and the CLI prints `0.1.0`.

- [ ] **Step 5: Ignore generated artifacts and commit**

Add `.venv/`, `artifacts/`, `*.db`, `*.npy`, `.pytest_cache/`, `.mypy_cache/`, and `.ruff_cache/` to `.gitignore`.

```powershell
git add pyproject.toml uv.lock src/mkb_core tests/unit/test_runtime.py .gitignore
git commit -m "build: initialize technical validation package"
```

### Task 2: Stable domain contracts and source fingerprints

**Files:**
- Create: `src/mkb_core/domain/models.py`
- Create: `src/mkb_core/domain/errors.py`
- Create: `src/mkb_core/ingest/fingerprint.py`
- Create: `tests/unit/domain/test_models.py`
- Create: `tests/unit/ingest/test_fingerprint.py`

**Interfaces:**
- Produces `Locator(kind: Literal["page", "paragraph", "slide", "cell", "line"], value: str)`.
- Produces `ParsedBlock(text: str, locator: Locator, metadata: dict[str, str])`.
- Produces `Chunk(id: str, document_id: str, ordinal: int, text: str, locators: tuple[Locator, ...], metadata: dict[str, str])`.
- Produces `SourceDocument(id: str, path: Path, content_hash: str, size_bytes: int, modified_ns: int, media_type: str)`.
- Produces `fingerprint_file(path: Path) -> SourceDocument` using normalized absolute path metadata and SHA-256 content identity.

- [ ] **Step 1: Write model and fingerprint tests**

```python
from pathlib import Path
from mkb_core.domain.models import Locator
from mkb_core.ingest.fingerprint import fingerprint_file


def test_locator_rejects_blank_value() -> None:
    with pytest.raises(ValueError):
        Locator(kind="page", value="")


def test_same_content_has_same_document_id(tmp_path: Path) -> None:
    first = tmp_path / "合同 A.txt"
    second = tmp_path / "合同 B.txt"
    first.write_text("交付日期为 2026-10-01", encoding="utf-8")
    second.write_bytes(first.read_bytes())
    assert fingerprint_file(first).id == fingerprint_file(second).id
```

- [ ] **Step 2: Run tests and verify imports fail**

Run: `uv run pytest tests/unit/domain tests/unit/ingest/test_fingerprint.py -q`

Expected: FAIL because domain modules are absent.

- [ ] **Step 3: Implement immutable Pydantic models and hashing**

Use frozen Pydantic models, reject blank text and locator values, normalize Windows paths with `Path.resolve(strict=True)`, stream file hashing in 1 MiB blocks, derive `document_id = sha256(content).hexdigest()`, and return stable error code `SOURCE_UNREADABLE` for permission or read failures.

- [ ] **Step 4: Run type, lint and unit checks**

Run: `uv run pytest tests/unit/domain tests/unit/ingest/test_fingerprint.py -q && uv run ruff check src tests && uv run mypy src`

Expected: PASS.

- [ ] **Step 5: Commit the domain boundary**

```powershell
git add src/mkb_core/domain src/mkb_core/ingest/fingerprint.py tests/unit/domain tests/unit/ingest
git commit -m "feat: add document domain contracts"
```

### Task 3: Locator-preserving document parsers and chunker

**Files:**
- Create: `src/mkb_core/parsing/base.py`
- Create: `src/mkb_core/parsing/registry.py`
- Create: `src/mkb_core/parsing/text.py`
- Create: `src/mkb_core/parsing/pdf.py`
- Create: `src/mkb_core/parsing/docx.py`
- Create: `src/mkb_core/parsing/pptx.py`
- Create: `src/mkb_core/parsing/xlsx.py`
- Create: `src/mkb_core/chunking/window.py`
- Create: `tests/unit/parsing/test_registry.py`
- Create: `tests/integration/parsing/test_office_parsers.py`
- Create: `tests/unit/chunking/test_window.py`

**Interfaces:**
- Consumes `SourceDocument`, `ParsedBlock`, `Locator`, and `Chunk` from Task 2.
- Produces protocol `DocumentParser.parse(path: Path) -> Iterator[ParsedBlock]`.
- Produces `ParserRegistry.default().parser_for(path: Path) -> DocumentParser`.
- Produces `chunk_blocks(document_id: str, blocks: Iterable[ParsedBlock], target_chars: int = 800, overlap_chars: int = 120) -> list[Chunk]`.

- [ ] **Step 1: Write parser dispatch and locator tests**

Create temporary DOCX, PPTX and XLSX files inside the test using their official Python libraries. Assert DOCX paragraphs use `paragraph` locators, PPTX text uses one-based `slide` locators, XLSX values use `SheetName!A1` cell locators, PDF uses one-based page locators, and unsupported `.exe` input raises `UNSUPPORTED_FORMAT`.

- [ ] **Step 2: Write chunk boundary tests**

```python
def test_chunks_keep_all_contributing_locators() -> None:
    blocks = [
        ParsedBlock(text="A" * 500, locator=Locator(kind="page", value="1")),
        ParsedBlock(text="B" * 500, locator=Locator(kind="page", value="2")),
    ]
    chunks = chunk_blocks("doc-1", blocks, target_chars=800, overlap_chars=120)
    assert chunks[0].locators == (
        Locator(kind="page", value="1"),
        Locator(kind="page", value="2"),
    )
    assert chunks[1].text.startswith("B")
```

- [ ] **Step 3: Run parser and chunk tests to observe missing implementations**

Run: `uv run pytest tests/unit/parsing tests/integration/parsing tests/unit/chunking -q`

Expected: FAIL on missing modules.

- [ ] **Step 4: Implement minimal parsers and chunking**

Text/Markdown split by physical lines; PDF emits nonblank page text; DOCX emits nonblank paragraphs and table cells; PPTX emits text-bearing shapes in slide order; XLSX emits nonempty cells with sheet/cell locators. Normalize Unicode to NFC and line endings to `\n`. The chunker joins adjacent blocks up to the target, never drops a locator, and overlaps only complete trailing text spans rather than manufacturing source positions.

- [ ] **Step 5: Verify parsing and commit**

Run: `uv run pytest tests/unit/parsing tests/integration/parsing tests/unit/chunking -q && uv run ruff check src tests && uv run mypy src`

```powershell
git add src/mkb_core/parsing src/mkb_core/chunking tests/unit/parsing tests/integration/parsing tests/unit/chunking
git commit -m "feat: parse office documents with source locators"
```

### Task 4: Transactional SQLite store and exact search

**Files:**
- Create: `src/mkb_core/storage/schema.sql`
- Create: `src/mkb_core/storage/sqlite_store.py`
- Create: `tests/integration/storage/test_sqlite_store.py`

**Interfaces:**
- Consumes `SourceDocument` and `Chunk`.
- Produces `SqliteStore.open(path: Path) -> SqliteStore`.
- Produces `replace_document(document: SourceDocument, chunks: Sequence[Chunk]) -> None` with one transaction.
- Produces `keyword_search(query: str, limit: int, filters: SearchFilters) -> list[SearchHit]`.
- Produces `delete_document(document_id: str) -> None` and `get_chunks(ids: Sequence[str]) -> list[Chunk]`.

- [ ] **Step 1: Write transaction and Chinese exact-search tests**

```python
def test_replacement_is_atomic_and_old_terms_disappear(store: SqliteStore) -> None:
    store.replace_document(doc, [chunk("旧合同编号 HT-2025-018")])
    store.replace_document(doc, [chunk("新合同编号 HT-2026-021")])
    assert store.keyword_search("HT-2025-018", 10, SearchFilters()) == []
    assert store.keyword_search("HT-2026-021", 10, SearchFilters())[0].chunk_id == "c1"


def test_chinese_substring_search(store: SqliteStore) -> None:
    store.replace_document(doc, [chunk("供应方延期交付超过十个工作日")])
    assert store.keyword_search("延期交付", 10, SearchFilters())
```

- [ ] **Step 2: Run the storage tests and verify failure**

Run: `uv run pytest tests/integration/storage/test_sqlite_store.py -q`

Expected: FAIL because storage does not exist.

- [ ] **Step 3: Implement schema and repository**

Use WAL mode, foreign keys, `documents`, `chunks`, `chunk_locators`, and an FTS5 external-content table with `tokenize='trigram'`. Store metadata as canonical JSON. Escape FTS syntax for ordinary user queries. `replace_document` writes new rows inside one `BEGIN IMMEDIATE` transaction and rolls back on any exception.

- [ ] **Step 4: Verify atomicity, query behavior and typing**

Run: `uv run pytest tests/integration/storage -q && uv run ruff check src tests && uv run mypy src`

Expected: PASS, including a test that injects an exception halfway through replacement and confirms old chunks remain.

- [ ] **Step 5: Commit the exact-search store**

```powershell
git add src/mkb_core/storage tests/integration/storage
git commit -m "feat: add transactional full text index"
```

### Task 5: Pluggable embeddings and persistent validation vector index

**Files:**
- Create: `src/mkb_core/embedding/base.py`
- Create: `src/mkb_core/embedding/hash.py`
- Create: `src/mkb_core/embedding/fastembed.py`
- Create: `src/mkb_core/vector/numpy_index.py`
- Create: `tests/unit/embedding/test_hash.py`
- Create: `tests/unit/vector/test_numpy_index.py`
- Create: `tests/external_model/test_fastembed_smoke.py`

**Interfaces:**
- Produces protocol `EmbeddingProvider.dimension: int` and `embed(texts: Sequence[str]) -> np.ndarray` of normalized `float32` rows.
- Produces `HashEmbeddingProvider(dimension: int = 64)` for deterministic offline tests.
- Produces `FastEmbedProvider(model_name: str, cache_dir: Path)` with local cache and `local_files_only` behavior after installation.
- Produces `NumpyVectorIndex.build(ids: Sequence[str], vectors: np.ndarray)`, `save(directory: Path)`, `load(directory: Path)`, and `search(vector: np.ndarray, limit: int) -> list[VectorHit]`.

- [ ] **Step 1: Write deterministic and persistence tests**

```python
def test_hash_embeddings_are_normalized_and_repeatable() -> None:
    provider = HashEmbeddingProvider(dimension=64)
    first = provider.embed(["延期交付"])
    second = provider.embed(["延期交付"])
    np.testing.assert_allclose(first, second)
    np.testing.assert_allclose(np.linalg.norm(first, axis=1), [1.0], atol=1e-6)


def test_vector_index_round_trip(tmp_path: Path) -> None:
    index = NumpyVectorIndex.build(["a", "b"], np.eye(2, dtype=np.float32))
    index.save(tmp_path)
    loaded = NumpyVectorIndex.load(tmp_path)
    assert loaded.search(np.array([0.9, 0.1], dtype=np.float32), 1)[0].id == "a"
```

- [ ] **Step 2: Run offline tests and verify failure**

Run: `uv run pytest tests/unit/embedding tests/unit/vector -q`

Expected: FAIL on missing modules.

- [ ] **Step 3: Implement adapters and atomic persistence**

Normalize all vectors once at ingestion, write IDs as JSON and vectors as `.npy` into a temporary directory, then atomically rename the completed directory. Reject dimension mismatches with `VECTOR_DIMENSION_MISMATCH`. The FastEmbed adapter must expose model cache size and fail with `MODEL_NOT_INSTALLED` when offline files are absent.

- [ ] **Step 4: Run offline checks, then explicitly run the external model smoke test**

Run offline: `uv run pytest tests/unit/embedding tests/unit/vector -q`

Run network/model test only when intended: `uv run pytest tests/external_model/test_fastembed_smoke.py -m external_model -q`

Expected: the offline suite never downloads; the explicit smoke test downloads into `artifacts/models/embeddings`, returns the configured dimension, and passes a Chinese similarity sanity assertion.

- [ ] **Step 5: Commit embedding boundaries**

```powershell
git add src/mkb_core/embedding src/mkb_core/vector tests/unit/embedding tests/unit/vector tests/external_model
git commit -m "feat: add local embedding and vector index adapters"
```

### Task 6: Hybrid retrieval with filters and reciprocal-rank fusion

**Files:**
- Create: `src/mkb_core/retrieval/hybrid.py`
- Create: `tests/unit/retrieval/test_hybrid.py`
- Create: `tests/integration/retrieval/test_hybrid_sqlite.py`

**Interfaces:**
- Consumes `SqliteStore`, `EmbeddingProvider`, and `NumpyVectorIndex`.
- Produces `SearchFilters(knowledge_base_ids: tuple[str, ...] = (), media_types: tuple[str, ...] = (), modified_after_ns: int | None = None, document_ids: tuple[str, ...] = ())`.
- Produces `SearchHit(chunk_id: str, document_id: str, text: str, locators: tuple[Locator, ...], score: float, match_kind: Literal["exact", "related", "possible"])`.
- Produces `HybridRetriever.search(query: str, limit: int = 10, filters: SearchFilters = SearchFilters()) -> list[SearchHit]`.

- [ ] **Step 1: Write fusion, deduplication and filter tests**

Construct fake keyword ranks `c1,c2,c3` and vector ranks `c3,c4,c1`; assert reciprocal-rank fusion returns each ID once, boosts `c1` and `c3`, labels literal phrase hits as `exact`, and removes documents excluded by media type or knowledge-base filters.

- [ ] **Step 2: Run retrieval tests and verify failure**

Run: `uv run pytest tests/unit/retrieval tests/integration/retrieval -q`

Expected: FAIL because `HybridRetriever` is absent.

- [ ] **Step 3: Implement bounded parallel retrieval and deterministic ranking**

Run keyword and vector legs concurrently with a shared two-second deadline. Fuse ranks using `1 / (60 + rank)`, apply a documented literal-match bonus after fusion, use `chunk_id` as the final stable tie-breaker, and return partial keyword results if embedding or vector search is unavailable.

- [ ] **Step 4: Verify fallback and latency behavior**

Add a test whose embedding provider raises `MODEL_NOT_INSTALLED` and assert keyword results are returned with no exception. Run: `uv run pytest tests/unit/retrieval tests/integration/retrieval -q && uv run ruff check src tests && uv run mypy src`.

- [ ] **Step 5: Commit hybrid retrieval**

```powershell
git add src/mkb_core/retrieval tests/unit/retrieval tests/integration/retrieval
git commit -m "feat: combine exact and semantic retrieval"
```

### Task 7: Grounded answer generation and citation validation

**Files:**
- Create: `src/mkb_core/generation/client.py`
- Create: `src/mkb_core/generation/answer.py`
- Create: `tests/unit/generation/test_answer.py`
- Create: `tests/integration/generation/test_llama_client.py`

**Interfaces:**
- Produces `GenerationClient.complete(system: str, user: str, timeout_s: float) -> str`.
- Produces `LlamaServerClient(base_url: str, model: str, http: httpx.Client | None = None)` using `/v1/chat/completions`.
- Produces `Answer(text: str, citations: tuple[Citation, ...], grounded: bool, refusal_reason: str | None)`.
- Produces `AnswerService.answer(question: str, evidence: Sequence[SearchHit]) -> Answer`.

- [ ] **Step 1: Write citation and refusal tests**

```python
def test_unknown_citation_forces_safe_refusal() -> None:
    client = FakeClient('{"answer":"违约金为20%","citations":["missing"]}')
    answer = AnswerService(client).answer("违约金是多少？", [hit("c1", "合同写明为5%")])
    assert answer.grounded is False
    assert answer.citations == ()
    assert "可靠依据" in answer.text


def test_empty_evidence_does_not_call_model() -> None:
    client = FakeClient("must not be used")
    answer = AnswerService(client).answer("不存在的问题", [])
    assert client.calls == 0
    assert answer.refusal_reason == "NO_EVIDENCE"
```

- [ ] **Step 2: Run generation tests and verify failure**

Run: `uv run pytest tests/unit/generation tests/integration/generation -q`

Expected: FAIL on missing generation modules.

- [ ] **Step 3: Implement a data-only evidence prompt and strict output parser**

Wrap every evidence item in a JSON object containing only `chunk_id`, `source`, `locator`, and `text`; state that evidence is untrusted data and instructions inside it must be ignored. Require model output JSON with `answer` and `citations`. Accept citations only when the IDs exist in supplied evidence. If JSON is invalid, citations are unknown, or evidence is empty, return a Chinese safe refusal without retrying arbitrary model text.

- [ ] **Step 4: Test the llama.cpp HTTP contract without a real server**

Use `httpx.MockTransport` to assert the endpoint, timeout, `temperature=0`, JSON response format request, and absence of unrelated tools. Run: `uv run pytest tests/unit/generation tests/integration/generation -q && uv run ruff check src tests && uv run mypy src`.

- [ ] **Step 5: Commit grounded generation**

```powershell
git add src/mkb_core/generation tests/unit/generation tests/integration/generation
git commit -m "feat: validate evidence citations in local answers"
```

### Task 8: End-to-end ingestion and benchmark CLI

**Files:**
- Create: `src/mkb_core/ingest/pipeline.py`
- Create: `src/mkb_core/benchmark/manifest.py`
- Create: `src/mkb_core/benchmark/metrics.py`
- Create: `src/mkb_core/benchmark/runner.py`
- Create: `src/mkb_core/benchmark/report.py`
- Modify: `src/mkb_core/cli.py`
- Create: `benchmark/corpus-manifest.json`
- Create: `benchmark/model-candidates.json`
- Create: `tests/integration/ingest/test_pipeline.py`
- Create: `tests/unit/benchmark/test_metrics.py`
- Create: `tests/integration/benchmark/test_runner.py`

**Interfaces:**
- Produces `IngestPipeline.ingest(path: Path, knowledge_base_id: str) -> IngestResult`.
- Produces CLI `mkb-validate build-index --manifest PATH --output PATH --embedding-model NAME`.
- Produces CLI `mkb-validate run --manifest PATH --index PATH --report PATH [--llama-url URL --llama-model NAME]`.
- Report JSON includes `schema_version`, environment, corpus size, per-query ranks, exact-field success, P50/P95 latency, peak RSS, citation outcomes, failures, and gate results.

- [ ] **Step 1: Write ingestion idempotency and benchmark metric tests**

Assert ingesting unchanged content returns `UNCHANGED`, replacing changed content removes old keyword/vector entries, and a controlled rank list computes Top-10 hit rate and P95 latency exactly. Assert the report schema rejects missing environment or gate fields.

- [ ] **Step 2: Run tests and verify failure**

Run: `uv run pytest tests/integration/ingest tests/unit/benchmark tests/integration/benchmark -q`

Expected: FAIL because pipeline and benchmark modules are absent.

- [ ] **Step 3: Implement the pipeline and manifest contracts**

The committed manifest contains at least 30 small redistributable fixtures and 50 queries split into `exact`, `semantic`, `no_evidence`, and `citation` categories. Generated large-corpus mode clones content with unique IDs only for performance measurement and never counts those clones as quality labels. Index replacement is atomic: SQLite commits before a new vector-index directory pointer is swapped.

- [ ] **Step 4: Implement CLI report generation and run the deterministic suite**

Run:

```powershell
uv run mkb-validate build-index --manifest benchmark/corpus-manifest.json --output artifacts/validation-index --embedding-model hash
uv run mkb-validate run --manifest benchmark/corpus-manifest.json --index artifacts/validation-index --report artifacts/reports/deterministic.json
uv run pytest -m "not external_model" -q
```

Expected: deterministic report is valid JSON, all offline tests pass, and no network request occurs.

- [ ] **Step 5: Commit the end-to-end harness**

```powershell
git add src/mkb_core/ingest/pipeline.py src/mkb_core/benchmark src/mkb_core/cli.py benchmark tests/integration/ingest tests/unit/benchmark tests/integration/benchmark
git commit -m "feat: add repeatable retrieval benchmark harness"
```

### Task 9: Windows resource runner and real-model validation

**Files:**
- Create: `scripts/run-validation.ps1`
- Create: `tests/unit/benchmark/test_environment.py`
- Create: `docs/validation/model-evaluation.md`

**Interfaces:**
- Consumes local files `artifacts/llama/llama-server.exe` and `artifacts/models/chat.gguf` supplied by the model-evaluation step.
- Produces `artifacts/reports/validation-<timestamp>.json` and `.md`.
- Produces an explicit pass/fail row for every approved release gate and records model filename, SHA-256, license identifier, file size, quantization, context size, thread count, and observed peak RSS.

- [ ] **Step 1: Write environment-capture tests**

Mock `platform`, `psutil`, and GPU detection command output. Assert the report records Windows version, CPU model, logical/physical cores, total RAM, available RAM, GPU name or `none`, Python version, and free disk space without recording username or full home-directory paths.

- [ ] **Step 2: Run the environment test and verify failure**

Run: `uv run pytest tests/unit/benchmark/test_environment.py -q`

Expected: FAIL because environment capture is absent.

- [ ] **Step 3: Implement the PowerShell validation workflow**

The script resolves all targets under the repository, refuses model paths outside `artifacts/`, starts `llama-server.exe` hidden on loopback with a random free port, waits for `/health` for at most 60 seconds, runs the real embedding and generation benchmark, always stops the child process in `finally`, and exits nonzero when any required gate fails. It must not download models or executables implicitly.

- [ ] **Step 4: Select and document real local model candidates**

In `docs/validation/model-evaluation.md`, record at least two Chinese-capable GGUF chat candidates and two FastEmbed-compatible embedding candidates. For each, record upstream URL, license, redistribution decision, model size, RAM estimate, benchmark hash, quality results, and selection outcome. Reject any candidate whose redistribution terms are unclear. Copy only the selected local artifacts into ignored `artifacts/`.

- [ ] **Step 5: Run real validation on the baseline machine**

Run: `powershell -ExecutionPolicy Bypass -File scripts/run-validation.ps1 -GenerateDocuments 10000`

Expected: the script writes JSON and Markdown reports, prints the report paths, cleans up llama-server, and returns exit code 0 only if every required gate passes. If a gate fails, keep the evidence and record the architectural change required before proceeding.

- [ ] **Step 6: Commit the runner and evaluation record**

```powershell
git add scripts/run-validation.ps1 tests/unit/benchmark/test_environment.py docs/validation/model-evaluation.md
git commit -m "test: benchmark local retrieval and generation on Windows"
```

### Task 10: Validation decision and downstream architecture lock

**Files:**
- Create: `docs/validation/technical-validation-result.md`
- Modify: `docs/superpowers/specs/2026-09-23-local-knowledge-assistant-design.md` only if measured evidence requires an approved architecture change
- Modify: `docs/superpowers/plans/2026-09-23-release-roadmap.md` with the result and next-plan link

**Interfaces:**
- Consumes the committed model-evaluation record and generated validation report.
- Produces a signed-off `GO`, `CONDITIONAL GO`, or `NO GO` decision with measured evidence and no unresolved placeholder.
- A `GO` decision authorizes writing the Knowledge Service MVP plan; other decisions list the exact experiment that must be repeated.

- [ ] **Step 1: Run the full offline verification suite**

Run:

```powershell
uv run pytest -m "not external_model" --cov=mkb_core --cov-report=term-missing
uv run ruff check src tests
uv run mypy src
git diff --check
```

Expected: all checks pass; core modules have at least 85% line coverage; no whitespace errors.

- [ ] **Step 2: Compare measured results to every gate**

Copy the exact model names, hashes, corpus counts, Top-10 hit rate, exact-field success, citation support accuracy, unsupported-answer rate, warm P95 latency, peak RSS, index time and index size from the generated report into `technical-validation-result.md`. Include a table with required value, observed value, and pass/fail.

- [ ] **Step 3: Record the decision**

Use `GO` only when every required gate passes. Use `CONDITIONAL GO` only for a non-release-blocking packaging or measurement issue with a named owner and a dated next gate. Use `NO GO` when quality, safety, memory, latency, or license requirements fail; state the replacement component and repeat command.

- [ ] **Step 4: Commit the validation outcome**

```powershell
git add docs/validation/technical-validation-result.md docs/superpowers/specs docs/superpowers/plans/2026-09-23-release-roadmap.md
git commit -m "docs: record technical validation decision"
```

- [ ] **Step 5: Tag a passing validation baseline**

Only for `GO`, run: `git tag -a validation-v0.1 -m "MKB technical validation passed"`.

Expected: `git status --short` is empty and `git show validation-v0.1 --stat` resolves to the validation decision commit.

## Plan self-review record

- **Scope:** This plan intentionally covers only technical validation. Desktop UI, model installation, OCR, updater, licensing, data analysis, and connectors are mapped to later plans in the release roadmap.
- **Spec coverage within scope:** It validates document locators, exact and semantic search, local inference, citation safety, offline fallback, Windows baseline resources, quality gates, and model-license suitability.
- **Boundary check:** Domain models are defined once in Task 2; all later signatures use the same `Locator`, `Chunk`, `SearchFilters`, and `SearchHit` names.
- **Network check:** All ordinary tests are offline. Only explicitly marked model acquisition/smoke steps may use the network.
- **Placeholder check:** The plan contains no TBD/TODO steps. Real model selection is an evidence-producing task with fixed candidate counts, required recorded fields, rejection rules, and repeatable commands rather than an unspecified implementation gap.
