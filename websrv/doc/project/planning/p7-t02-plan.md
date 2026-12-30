# P7-T02 Implementation Plan — Main Layout: Left Navigation, Right-Side Grid

**Work-plan status:** Done

**Requirements:** FR-010, FR-013

**Dependencies:** Phase 6 (auth/routes); P7-T01 (profile selector); Phase 2 (profile registry).

## Goal and scope

Build the main photo view shell:

- `src/websrv/templates/base.html` — top bar (app title, profile selector, account actions: logout, upload action placeholder), left navigation panel (Date tree / Collections switch), right `<main>` content area.
- `src/websrv/templates/main.html` — the right-panel body wrapper used by the tree view and collections view.
- Minimal vanilla CSS in `websrv/static/css/`; no build step, no external CDN assets; responsive (mobile-friendly breakpoints).
- `GET /tree` and `GET /collections` render the shell with the correct left panel active state and an empty right panel placeholder (populated by P7-T03/P7-T04).
- Unauthenticated → login redirect, matching auth behavior.

The layout must be server-rendered: the browser receives complete HTML, so the shell is testable without a browser.

Out of scope: tree node rendering (P7-T03), thumbnail grid (P7-T04), collection actions (P7-T05).

## File layout

- `src/websrv/templates/base.html`, `main.html`, `collections.html`.
- `websrv/static/css/base.css` (+ `websrv/static/js/` stub if needed).
- `src/websrv/routes.py` — extend `GET /tree` and add `GET /collections` to render the shell.
- `test/test_ui_layout.py` — shell render tests (structure, navigation links, no path leakage, unauthenticated redirect).

## Contract

| Route | Behavior |
|---|---|
| `GET /tree` | 200 HTML shell; left nav shows tree active; right panel placeholder. |
| `GET /collections` | 200 HTML shell; left nav shows collections active; right panel placeholder. |

## Security and compatibility rules

- No paths, credentials, or session data in markup.
- Navigation state is server-rendered (URL query param `view=tree|collections` or template selection); no client-side secret reliance.
- Layout must degrade gracefully: no auth cookies, no errors for missing data.

## Acceptance criteria

- Left navigation switches between tree and collections views; both render within the shared shell.
- Unauthenticated users are redirected to login before the shell renders.
- `test/test_ui_layout.py` passes via `pytest`.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_ui_layout.py -q`
- `./test/run.sh --skip-install`

## Implementation result

Implemented and verified. The shell is now a responsive grid: top bar (brand, profile selector, sign-out), left `<aside>` navigation (Date tree / Collections, active state), and a right `<main>` panel. `base.html` renders the shell and `main.html` is the right-panel wrapper; vanilla CSS in `src/websrv/static/css/base.css` (no build step, no external assets, mobile breakpoint at 720px). `GET /tree` and `GET /collections` render `main.html` with the correct `active_view` and select the first accessible profile when none is given; out-of-range profile selections fall back to the accessible default. Shell renders only accessible profile metadata — no filesystem paths or session data.

Tests: `test/test_ui_layout.py` (5 tests: shell structure, active nav state, default profile, unauthenticated redirects). Focused run: 5 passed. Full suite: 402 passed.
