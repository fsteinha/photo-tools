# P7-T01 Implementation Plan — Profile Selector and First-Run Setup Assistant

**Work-plan status:** Done

**Requirements:** FR-004, FR-005, FR-006

**Dependencies:** Phase 2 (profile registry/setup service), Phase 6 (auth, routes, validation). No Phase 7 task depends on a Phase 6 task.

## Goal and scope

Render the human-facing profile setup and selection UI:

- `GET /setup` — server-rendered first-run assistant with two modes: **Create a new database** (database path + photo storage path) and **Register an existing database** (database path + photo storage root, confirmed). Unauthenticated → login redirect. No implicit default creation; if no usable database exists, the assistant is shown instead of a silent default.
- `POST /setup` — form POST that submits the chosen mode and field values to the existing setup flow via `ProfileSetupService`/`/api/profiles/setup` without duplicating validation logic. Success → redirect to `/tree`. Failure → re-render the assistant with a safe error message (no server paths, no stack traces).
- Top-bar profile selector — a dropdown in the shell listing the profiles accessible to the current UID (via `GET /api/profiles` data, server-rendered). Selecting a profile navigates to `/tree?profile=<id>`.

The browser never supplies a raw filesystem path for a database or photo root: the assistant only submits values to the existing server-side setup service, which resolves and validates them against administrator-configured mounts.

Out of scope: tree rendering (P7-T03), grid (P7-T04), upload UI (Phase 8), non-server-rendered SPA frameworks.

## File layout

- `src/websrv/templates/setup.html` — the assistant page.
- `src/websrv/templates/base.html` — shell with top bar (profile selector + actions).
- `src/websrv/routes.py` — extend the `/setup` and `/` GET/POST routes to render HTML instead of JSON envelopes (keeping `/api/profiles` JSON for the API surface).
- `websrv/static/css/` — minimal vanilla CSS for the shell.
- `test/test_ui_setup.py` — focused UI tests (Flask test client; throwaway tmp workspace; stubbed setup service).

## Contract

| Route | Behavior |
|---|---|
| `GET /setup` | 200 HTML; two mode sections; no paths or secrets; unauthenticated → redirect to login. |
| `POST /setup` | Validate + call the setup service; success → 302 to `/tree?profile=<id>`; failure → 200 re-render with safe error. |
| Top-bar profile selector | Lists only the UID-accessible profiles; selecting one navigates to the tree. |

## Storage and file behavior

- Reuses the P6-T06 `/api/profiles/setup` flow and the P2 profile registry; no new storage.

## Security and compatibility rules

- Never expose filesystem paths, credentials, or session data in rendered HTML.
- The assistant must not create or select a default database — missing usable config renders the assistant.
- All setup input passes through the existing fail-closed validators (P6-T07).

## Acceptance criteria

- First-run flow shows setup instead of silently creating a default database.
- Create/register modes submit through the existing service with no path injection.
- Profile selector lists only accessible profiles.
- `test/test_ui_setup.py` passes via `pytest`.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_ui_setup.py -q`
- `./test/run.sh --skip-install`
- Update this doc and the master plan row when done.

## Implementation result

Implemented and verified. `GET /setup` renders the server-side first-run assistant (`src/websrv/templates/setup.html`, extends `base.html`) with two modes (create-new / register-existing), mount choices from the injected `setup_service`, and no filesystem paths or secrets in markup. `POST /setup` builds a `ProfileSetupRequest` from the form and delegates to the injected service — it never re-implements validation — and redirects to `/tree?profile=<id>` on success, re-rendering with a safe error otherwise (HTTP 4xx/5xx as mapped by the service). The top bar renders a server-side profile selector listing only the UID-accessible profiles (`routes.tree_page` with `?profile=<id>`). `app.py` registers a `csrf_token` context processor so forms can submit without bypassing the CSRF guard. The `/tree` and `/collections` GET routes render the shared base shell with an empty right panel (full layout lands in P7-T02).

Tests: `test/test_ui_setup.py` (8 tests, incl. CSRF rejection, safe error rerender, selector visibility). Focused run: 8 passed. Full suite: 397 passed.
