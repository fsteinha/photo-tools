# P7-T06 Implementation Plan — Actionable Loading, Empty, Missing-Image, and Error States

**Work-plan status:** Done

**Requirements:** FR-010, FR-012, NFR-005, NFR-009

**Dependencies:** P7-T04, P7-T05 (grid and collection views).

## Goal and scope

Make the UI failure behavior explicit and actionable:

- **Loading** — long-running operations (collection create, export/download, uploads) show an explicit loading indicator/disabled controls, not a dead page.
- **Empty states** — empty tree, empty grid, empty collections list, empty collection members: explicit "no results" messaging with an actionable hint.
- **Missing images** — when a collection member is missing from the photo root, the card shows a "missing" badge with its ID, and the user can remove the stale reference without corrupting the rest of the collection.
- **Error states** — tool failures (timeout, invalid payload, unavailable tool) render an actionable error banner with the stable error code and a retry path; never raw stack traces or server paths. Unauthenticated errors redirect to login.

Out of scope: background job queueing (Phase 8); upload pipeline (Phase 8).

## File layout

- `src/websrv/templates/states.html` — reusable loading/empty/error/missing-image fragments.
- `src/websrv/templates/grid.html` — consume the fragments.
- `src/websrv/routes.py` — populate state flags (`state=loading|empty|error|missing`).
- `test/test_ui_states.py` — state rendering tests.

## Contract

| Render path | State | Rendered output |
|---|---|---|
| Grid data empty | empty | "No photos yet" + hint |
| Tree empty | empty | Same pattern |
| Image missing | missing | Badge + remove-stale-reference action |
| Tool error | error | Banner: code + safe message + retry |
| Operation pending | loading | Disabled controls + indicator |

## Security and compatibility rules

- Errors never include stack traces, absolute paths, credentials, or session data.
- Missing-image reporting is per-user and scoped; no foreign data leaks.
- State rendering cannot silently fall back to empty content on failure.

## Acceptance criteria

- Every empty/missing/error path renders an actionable message, not a blank panel or a 500 page.
- Stale collection members are removable without corruption.
- `test/test_ui_states.py` passes via `pytest`.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_ui_states.py -q`
- `./test/run.sh --skip-install`

## Implementation result

**Status:** Done

- New `src/websrv/templates/states.html` with reusable macros: `empty_state(title, hint)`, `error_banner(title, message)` (includes a safe retry link back to the current URL), `loading_indicator()`.
- `grid.html` now: renders error banner with retry on tool failure; renders actionable "No photos yet" empty state; detects missing images (per-item `missing` flag) and renders a badge instead of a broken `<img>`; JS disables submit buttons + shows submitting state on form submit (loading indicator). Fixed the `grid.items` dict-method-shadowing bug in the empty-state check (now `grid["items"]`).
- `routes.py` `_grid_context`: populates `missing` per item by checking stored-path existence via `CPigDb` (both tree and collection modes).
- `tree.html`: empty tree state uses the shared macro with an actionable hint ("Import photos or adjust the date strategy…"). Removed stale P7-T04 placeholder.
- `collections_list.html`: empty collections state uses the shared macro with a create hint; stale P7-T05 placeholder removed.
- `.state-*` CSS added.
- 6 new tests in `test/test_ui_states.py` (empty grid, tree error banner with retry, missing-image badge, collections empty hint, loading markup, empty tree hint). Full suite: 439 passed.
