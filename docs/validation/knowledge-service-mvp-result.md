# Knowledge Service MVP Acceptance Result

**Date:** 2026-09-23  
**Decision:** PASS for desktop integration

## Accepted user journey

The local service now supports the durable product path required by the Windows desktop client:

1. create and persist a knowledge base;
2. enqueue individual files or directories and process them in a background worker;
3. recover interrupted work and reconcile monitored directories;
4. search with escaped highlights, filters, pagination, and keyword fallback;
5. ask grounded questions using at most three gated evidence chunks;
6. reject low-confidence or fabricated citations without unsafe model output;
7. persist conversations and citation snapshots across restart and source deletion;
8. retrieve cited excerpts without exposing absolute paths in normal payloads;
9. expose the flow through a bearer-authenticated, loopback-only `/v1` API;
10. keep search available when local embedding or generation models are unavailable.

The frozen desktop contract is `docs/api/openapi-v1.json`.

## Verification evidence

| Gate | Result |
|---|---:|
| Offline automated tests | 94 passed, 1 external-model test deselected |
| Core line coverage | 90% |
| Ruff | Pass |
| mypy strict | Pass |
| `git diff --check` | Pass |
| End-to-end import/search/ask/source/restart journey | Pass |
| Real loopback process startup and `/health` check | Pass |
| Missing-model degradation | Pass (`model_status=UNAVAILABLE`) |
| Model crash restart | Pass; 1/2/5 second backoff, maximum 3 restarts per hour |

Commands used:

```powershell
uv run pytest -m "not external_model" --cov=mkb_core --cov-report=term-missing
uv run ruff check src tests
uv run mypy src
git diff --check
```

## Security and privacy checks

- Service binding rejects non-loopback addresses.
- Every `/v1` route requires a per-install bearer token; `/health` is the only public route.
- The API rejects request bodies above 2 MiB and wildcard CORS is not enabled.
- Error payloads do not expose local paths, tokens, or internal exception text.
- Imported content is evidence only and cannot select tools, commands, or network destinations.
- Search DTOs omit absolute paths; source reveal remains a separate authenticated operation.

## Remaining release condition

This result accepts the Knowledge Service MVP for the next development phase. Public beta remains
blocked on the previously recorded physical Windows 10/11, 16 GB RAM, CPU-only hardware run. Model
installation, signed downloads, OCR, desktop UI, installer, updater, licensing, connectors, and the
email assistant remain owned by their later roadmap phases.
