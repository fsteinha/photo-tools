# P7-T04 Implementation Plan — Paginated Thumbnails and Multi-Image Selection

**Work-plan status:** Done

**Requirements:** FR-010, FR-011, FR-014

**Dependencies:** P7-T03 (tree view); Phase 3 (paginated listing); Phase 6 (routes/validation).

## Goal and scope

Render the right panel as a paginated thumbnail grid with multi-image selection:

- `GET /images/<id>` — server-side route streaming the image bytes for an authorized image ID, resolved only within the profile's configured photo root (no traversal, no arbitrary paths; 404 for unknown IDs; 403 for foreign IDs). Content-Type is guessed from the file extension; response is bounded by the existing max content length.
- `GET /tree?profile=…&node=…&page=N` (and `GET /collections?profile=…&id=…`) — right panel renders a page of thumbnail images with stable IDs, file basename, date, and tag summary; previous/next pagination links (page size 20, bounded).
- Each card has a selection checkbox; selected IDs travel in the query string (`?selected=1,2,3`), so selection is stateless and deep-linkable.
- Page 1 default; out-of-range pages render an empty grid with an explicit message, never a silent clamp.

Out of scope: tag application (P7-T05), grid-level error states (P7-T06), upload plumbing (Phase 8).

## File layout

- `src/websrv/templates/grid.html` — thumbnail grid + pagination + selection checkbox fragment.
- `src/websrv/templates/image_card.html` — single card.
- `src/websrv/routes.py` — extend tree/collections GET handlers with grid rendering + `GET /images/<id>`.
- `test/test_ui_grid.py` — pagination, selection, and image-serving tests.

## Contract

| Route | Behavior |
|---|---|
| `GET /images/<id>` | 200 image/JPEG/PNG/WebP bytes; 403 foreign; 404 unknown; never serves outside the profile root. |
| `GET /tree?…&page=N&selected=<csv>` | 200 HTML; paginated grid; selection carried in query. |
| `GET /collections?…&selected=<csv>` | 200 HTML; same grid for collection members. |

## Security and compatibility rules

- Image bytes are served only after ownership/profile validation.
- Photo storage paths are never returned to the client; the route resolves the file server-side and guards against path traversal/symlink escapes.
- Selection IDs are validated server-side; unknown IDs are ignored or rejected fail-closed.

## Acceptance criteria

- Pagination is explicit and bounded; empty/out-of-range pages render a clear empty state.
- Multi-image selection survives pagination and is visible in the control bar.
- Image serving resolves only within the configured photo root.
- `test/test_ui_grid.py` passes via `pytest`.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_ui_grid.py -q`
- `./test/run.sh --skip-install`

## Implementation result

Done. 8 tests in `test/test_ui_grid.py` (all passing; full suite 418 passed).

- `GET /images/<image_id>` in `src/websrv/routes.py`: authorized profile via `_require_profile` (403 otherwise); reads the server-managed profile config JSON (never rendered) for `db_path`/`images_path`; resolves the stored path via `CPigDb.get_image_stored_path`/`resolve_image_path`; guards against path escape via `candidate.resolve().relative_to(root)` (404 on escape); size cap 25 MB (413); 404 for unknown ids/missing config/missing file.
- `_parse_page_param`/`_parse_selected_param`: `page` must be a positive integer (else 400); selection is capped at 50 unique positive ids, kept as a sorted list.
- `_grid_context(uid, record, selector=..., page=..., selected=...)`: tree mode runs the `list-images` tool with `--page`/`--page-size 20`; collections mode reads the collection doc and fetches metadata for the explicit `image_ids` via read-only sqlite (`mode=ro`). No items or tool failure → explicit error box in the grid panel (never a silent clamp).
- `src/websrv/templates/grid.html`: paginated grid (page size 20) with `← Previous`/`→ Next` links + `?selected=` carry-through; checkbox toggling uses `history.replaceState` to keep the URL deep-linkable; current page/total pages shown; empty grid renders a clear empty state.
- `tree.html` includes `grid.html` in the right panel when a node is selected; `collections_list.html` shows a collection-header strip above the grid (member count).
- Selection persists across pages via the `selected` query param; `grid_selected` passed to the template.
- `GET /tree`/`GET /collections` render `main.html` shells (P7-T02) and fail closed (400) on invalid page/selector.
- Full suite: 418 passed via `./test/run.sh --skip-install`.
