# P7-T05 Implementation Plan — Collection Management and Tag Controls

**Work-plan status:** Done

**Requirements:** FR-011, FR-012, FR-014

**Dependencies:** P7-T04 (grid + selection); Phase 4 (collections tool); Phase 6 (routes).

## Goal and scope

Add per-user collection management and tag controls to the right panel:

- **Collections list** (left panel or collection header): create a collection (name), select an existing collection, remove/delete (with confirmation), rename.
- **Add/remove selected images**: from the control bar, add the currently selected photos to the active collection; remove a member via a per-card remove action.
- **Tag control bar**: set tags on the selected photos (multi-select) via the existing `/api/tags` route, with a single text field for a comma-separated tag list; the result is surfaced inline (per-image result or explicit error).
- Collection persistence is per-user, per-profile; deletion never touches photos or database records.
- Destructive actions (delete collection) require explicit confirmation before submitting.

Out of scope: upload UI (Phase 8), pagination details (P7-T04).

## File layout

- `src/websrv/templates/collection_bar.html` — create/rename/delete form fragments.
- `src/websrv/templates/tag_bar.html` — tag control bar.
- `src/websrv/routes.py` — extend collection/tag POST handlers to render results; add rename/delete (confirm) endpoints.
- `test/test_ui_collections.py` — collection action tests.

## Contract

| Route | Behavior |
|---|---|
| `POST /collections` (form action) | Create collection; 302 back to the collection view. |
| `POST /collections/<id>/rename` | Rename with confirmation; 302. |
| `POST /collections/<id>/delete` | Delete with confirmation (token or JS confirm); 302. |
| `POST /collections/<id>/members` | Add/remove selected IDs; 302. |
| `POST /tags` (form action) | Validate + apply; 302 with inline result. |

## Security and compatibility rules

- Every mutation targets only the signed-in user's collections for the authorized profile.
- Destructive actions are confirmed and never implicit; deletion never deletes photos.
- All inputs pass the existing fail-closed validators.

## Acceptance criteria

- Create/select/add/remove/rename/delete all work from the UI.
- Tag submission applies to selected images and reports per-image outcome.
- `test/test_ui_collections.py` passes via `pytest`.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_ui_collections.py -q`
- `./test/run.sh --skip-install`

## Implementation result

**Status:** Done

- Added form POST endpoints in `src/websrv/routes.py`: `POST /collections` (create), `POST /collections/<id>/rename`, `POST /collections/<id>/delete` (requires `confirm=yes`; JS confirm dialog), `POST /collections/<id>/members` (add/remove via `action=add|remove`), `POST /tags` (applies comma-separated tags to selected images via `set-tags`).
- All mutations: session auth, per-profile authorization via `_require_profile`, per-user collection access via `require_collection_access`, fail-closed validators (`validate_name`, `validate_profile_id`, `validate_collection_id`, `validate_image_id_list`, `validate_tags`), CSRF required.
- Redirects back to a sanitized `return_to` (only `/tree`/`/collections` paths with a whitelist of params; external URLs/protocol-relative/traversal rejected) with `notice`/`error`/`tag_result`/`tag_message` query params.
- New templates: `collection_bar.html` (create/rename/delete/add-selected form fragments) and `tag_bar.html` (tag form), both included in `collections_list.html` (when grid present) and `tree.html` (tag bar only).
- Per-card remove action in `grid.html` (collections view, only when `selected_collection` present).
- `grid.html` checkbox/JS selection preserved; collection forms carry hidden `image_ids`/`action`/`confirm` fields.
- 15 new tests in `test/test_ui_collections.py` (create/rename/delete + confirmation/members/tags/CSRF/return_to safety/rendering). Full suite: 433 passed.
