# P6-T06 Implementation Plan — Web Routes for Profiles, Browsing, Collections, Tags, Uploads, Downloads

**Work-plan status:** Done

**Requirements:** FR-005, FR-006, FR-010, FR-012, FR-014, FR-015, FR-016

**Dependencies:** P6-T02 (auth), P6-T04 (runner), P6-T05 (authorization); Phase 2 (profile setup service), Phase 3 (tree/list tools), Phase 4 (collections, batch tags), Phase 5 (export jobs). No Phase 7 task depends on a Phase 6 task.

## Goal and scope

Wire the web routes around the existing tools, returning JSON responses and redirects as appropriate:

- `src/websrv/routes/` (or `src/websrv/views.py`) — blueprints for:
  - **Setup** — `GET /setup` / `POST /api/profiles/setup` — create or register a profile via `ProfileSetupService`/guard; never implicit default creation. Unauthenticated → `401`/login redirect.
  - **Profiles** — `GET /api/profiles` — list profiles accessible to the UID.
  - **Tree/images** — `GET /api/tree?profile=…&strategy=date` and `GET /api/images?profile=…&node=…` — via `tree_tool.py`/`list_images.py`; paginated responses; no paths leaked.
  - **Collections** — `GET/POST/DELETE /api/collections`, `POST /api/collections/{id}/members` — via `collections_tool.py`; mutations via tool; never modify the collection file outside the runner.
  - **Tags** — `POST /api/tags` — batch tag set via `set_tags.py` (stable IDs only).
  - **Uploads** — `POST /api/uploads` — staged write to a size-limited temporary directory, validate image type, invoke `add_image.py` (EXIF creation-date limitation communicated), cleanup on success/failure; no successful report until the tool confirms.
  - **Downloads** — `POST /api/downloads` — start export via `export_tool.py` (defer or synchronous) → returns job ID; `GET /api/jobs/{id}` — status/result.
- All routes invoke tools through the P6-T04 runner; authorization through P6-T05; no in-process domain logic.

Out of scope: templates/UI markup (Phase 7), background worker/queue (Phase 8 — synchronous with bounded jobs is acceptable for this task), PAM account administration (operator flow).

## File layout

- `src/websrv/routes.py` (or `src/websrv/routes/`) — route handlers and service wiring.
- `test/test_routes.py` — focused route tests (Flask test client; throwaway `tmp_path` workspace; stubbed tools via temp scripts).

## Contract

| Route | Behavior |
|---|---|
| `GET /` | Redirect to `/setup` if no accessible profile; else to `/tree`. |
| `GET /api/profiles` | `{"profiles": [{"id", "display_name"}]}` (UID-scoped). |
| `POST /api/profiles/setup` | Validated create/register via setup service; safe error envelope on failure. |
| `GET /api/tree` / `GET /api/images` | Tree/page of images via tools; envelope-validated. |
| `GET/POST/DELETE /api/collections` | List/create/delete via tool; per-UID scoping. |
| `POST /api/collections/{id}/members` | Add/remove via tool. |
| `POST /api/tags` | Set tags via batch tool on IDs. |
| `POST /api/uploads` | Stage + import; cleanup; tool-confirmed success. |
| `POST /api/downloads` | Start export → `{job_id, status}`. |
| `GET /api/jobs/{id}` | Status/result of an owned job (404/403 on foreign/unknown). |

No client-supplied file paths, config paths, or host paths are accepted; every route validates its IDs server-side.

## Storage and file behavior

- Uploads stage in a bounded temp area (not on the persistent mount); staging is always cleaned up.
- Exports and jobs use the P5-T04 contract (job records).
- Collection files remain read-only outside the tools; the web layer never writes them directly.

## Security and compatibility rules

- Authorization is checked on every route (no implicit defaults).
- Request bodies, query strings, and IDs are validated; malformed requests fail closed (4xx).
- No raw filesystem paths, credentials, or session data in responses.
- Failures (timeouts, tool errors) are returned as actionable, bounded errors — never raw stack traces.

## Acceptance criteria

- All routes return JSON with a versioned envelope and no paths; unauthenticated routes redirect; authorized-but-unpermitted routes return 403; unknown IDs return 404; timeout/failure surfaced as actionable errors.
- Upload staging is size-limited and always cleaned up; a failed import never reports success.
- `test/test_routes.py` passes via `pytest` in a throwaway workspace.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_routes.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented: `src/websrv/routes.py` — thin route handlers over the P6-T04 runner and P6-T05 authorization checks; `create_app(..., routes={...})` wires shared session store, registry, runner, roots, and registers blueprint; app-wide `AuthorizationError` handler returns a versioned JSON envelope. Routes: `/`, `/setup`, `/api/profiles`, `/api/tree`, `/api/images`, `/api/collections` (list/create/delete/members), `/api/tags`, `/api/uploads` (staged, magic-byte-validated, size-limited, always cleaned up), `/api/downloads`, `/api/jobs/{id}`.

Verification: `test/test_routes.py` (14 tests, Flask test client + stubbed tools) passes; full suite `358 passed`.
