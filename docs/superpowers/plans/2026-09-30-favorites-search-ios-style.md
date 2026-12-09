# Favorites Search iOS Style Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Match the favorites search bar to the existing document search page without changing filtering behavior.

**Architecture:** Reuse the existing `.search-form` shell and Search icon from `SearchPage.tsx`. Add only a two-column layout modifier for live-filtering favorites; remove the standalone pill styling.

**Tech Stack:** React 19, CSS, Vitest, Windows PowerShell deployment.

## Global Constraints

- Match the document search bar's 60px outer height, 16px radius, background, border, and shadow.
- Keep favorites' input-as-you-type filtering and accessible label; do not restyle other inputs.
- Use existing MKB `.search-form` rules and theme tokens.
- After code changes, run `scripts/deploy_local.ps1` as required by `AGENTS.md`.

---

### Task 1: Favorites search styling

**Files:**
- Modify: `apps/desktop/src/features/favorites/FavoritesPage.test.tsx`
- Modify: `apps/desktop/src/features/favorites/FavoritesPage.style.test.js`
- Modify: `apps/desktop/src/features/favorites/FavoritesPage.tsx`
- Modify: `apps/desktop/src/styles/global.css`

**Interfaces:**
- Consumes: existing `.search-form` CSS and `#favorite-search` input.
- Produces: shared visual search bar with a two-column modifier; no API or component interface changes.

- [x] Add a Vitest assertion that the favorites field uses `.search-form` and its icon/input styling.
- [x] Run the focused test and confirm it fails for the missing shared shell.
- [x] Reuse `.search-form`, add a two-column modifier, and remove the independent pill rule.
- [x] Re-run focused/full tests, typecheck, lint, production build, and browser visual comparison.
- [x] Run `scripts/deploy_local.ps1`; report installed build success separately from the existing database's failed health check.
