# P7-T03 Implementation Plan — Date Tree and View Switching

**Work-plan status:** Done

**Requirements:** FR-009, FR-010, FR-013

**Dependencies:** P7-T02 (shell); Phase 3 (generic tree contract + build_tree); Phase 6 (routes).

## Goal and scope

Render the left navigation as a usable date tree and support switching to the collections list:

- Server-side render of the generic tree from the P3-T03 contract: nodes carry `id`, `label`, `image_count`, `children`, and `query_selector` — never hard-coding year/month/day in the template markup beyond the date strategy's default rendering.
- `GET /tree?profile=…&strategy=date` renders the left panel tree from the tool response (via the existing runner/JSON path), with expansion state carried in query parameters (e.g., `?node=<id>`), not client-side state.
- Selecting a tree node shows photos in that node and its descendants (`?node=<query-selector>` passed to `/api/images` or server-side rendering).
- `GET /collections` renders the left panel as the list of collections for the current user/profile (names + counts); selecting a collection shows its members in the right panel.

The tree template iterates a generic node structure and does not bake in the date hierarchy; folder/tag strategies can reuse the same rendering with different selectors.

Out of scope: thumbnails (P7-T04), collection mutation controls (P7-T05).

## File layout

- `src/websrv/templates/tree.html` — generic recursive tree rendering.
- `src/websrv/templates/collections_list.html` — collection list for the left panel.
- `src/websrv/routes.py` — extend tree/collections GET handlers to render the left panel data.
- `test/test_ui_tree.py` — tree rendering tests.

## Contract

| Route | Behavior |
|---|---|
| `GET /tree?profile=…&strategy=date&node=<selector>` | 200 HTML; left panel tree (expanded state from query); right panel renders node image selection state (populated by P7-T04). |
| `GET /collections?profile=…` | 200 HTML; left panel collections list; right panel empty/placeholder (populated by P7-T05). |

## Security and compatibility rules

- Tree data comes from the tool response; the template never interprets raw paths.
- Node expansion/selection uses the tool's `query_selector`; invalid selectors fail closed (4xx).
- Collections list only returns the signed-in user's own collections for the authorized profile.

## Acceptance criteria

- The default date strategy renders year/month/day as a generic tree.
- Node selection passes the descendant filter; collections list renders per-user.
- `test/test_ui_tree.py` passes via `pytest`.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_ui_tree.py -q`
- `./test/run.sh --skip-install`

## Implementation result

Implemented and verified. `GET /tree?profile=…&strategy=date&node=<selector>` renders the left panel as a generic recursive tree (`tree.html`, macro-based) built from the tool's `nodes` payload; expansion state is derived from the selected `?node=` selector (ancestors auto-expand). Node clicks navigate via query params only (`?profile=…&strategy=…&node=<selector>`) — no client-side state. Invalid strategies/selectors and unknown selectors fail closed with HTTP 400; tool failure renders a safe error panel (no paths/stack traces). `GET /collections?profile=…` renders the left panel as the signed-in user's collections (names + member counts from `collections_root/<uid>/<profile_id>.json`); selecting one (`?collection=<id>`) highlights it and shows a right-panel summary; unknown collection ids fail closed with HTTP 400.

Note: the tree tool is invoked with `--config <record.config_path>` (the existing `/api/tree` route's `--profile-id` argument is stale and is not reused).

Tests: `test/test_ui_tree.py` (8 tests). Focused run: 8 passed. Full suite: 410 passed.
