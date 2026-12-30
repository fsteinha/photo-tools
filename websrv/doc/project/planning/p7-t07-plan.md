# P7-T07 Implementation Plan — UI Test Suite

**Work-plan status:** Done

**Requirements:** FR-009, FR-010, FR-011, FR-012, FR-014, NFR-007

**Dependencies:** P7-T01..P7-T06 (all UI tasks).

## Goal and scope

Add the black-box UI regression suite over the public Flask interface:

- `test/test_ui.py` — end-to-end-ish UI tests via the Flask test client in a throwaway tmp workspace with stubbed tools:
  - Navigation: tree renders nodes; selecting a node updates the right panel; switching views (tree ↔ collections) works.
  - Selection: multi-image selection survives pagination; selected IDs are visible and drive actions.
  - Collection actions: create, add/remove members, rename, delete (with confirmation) all return to the collection view.
  - Tag submission: submitting the tag bar applies tags via the tool and reports outcome.
  - States: empty grid/tree, missing-image badge, error banner.
- No weakened security checks: UI tests assert only against the existing behavior; any weakened check is a bug to fix, not a test to relax.

Out of scope: real browser automation (no Playwright/Selenium dependency), production mounts.

## File layout

- `test/test_ui.py` — UI integration tests.

## Security and compatibility rules

- All tests use throwaway tmp workspaces, never a real photo library.
- Tests never bypass authorization; they assert denial behavior as-is.
- No weakened checks; all assertions match production behavior.

## Acceptance criteria

- `test/test_ui.py` passes via `pytest`; full suite green.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_ui.py -q`
- `./test/run.sh --skip-install`
- Update this doc and the master plan row when done.

## Implementation result

**Status:** Done

- Added `test/test_ui.py` with 13 black-box UI regression tests over the public Flask interface (Flask test client, throwaway tmp workspace, stubbed tools, no real browser):
  - Navigation: tree renders nodes; selecting a node updates the right panel; tree ↔ collections view switching.
  - Selection: selected IDs survive pagination (URL-carried); selected IDs drive the tag form (`value="1,2"`).
  - Collection actions: create, add/remove members, rename, delete (missing confirmation → error; confirmed → success) all return to the collection view with the right outcome.
  - Tag submission: applies via the tool and reports `tag_result=ok`; CSRF is enforced (missing token → 400).
  - States: empty grid, missing-image badge, error banner with retry.
- No checks were weakened; tests assert against existing behavior only.
- Full suite: 452 passed (`./test/run.sh --skip-install`).
