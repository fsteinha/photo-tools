# P6-T05 Implementation Plan — Authorization Middleware

**Work-plan status:** Done

**Requirements:** FR-002, FR-004, FR-012, NFR-007

**Dependencies:** P6-T02 (authenticated sessions), P6-T04 (ToolRunner). No Phase 6 task depends on a later task.

## Goal and scope

Implement request-time authorization over the authenticated UID:

- `src/websrv/authorization.py` — checks composed into Flask routes/blueprints:
  - `require_auth(request)` → 401 redirect to `/login` (or JSON `UNAUTHORIZED`) when no valid session.
  - `require_profile_access(uid, profile_id)` → allowed when the UID is present in the profile's `allowed_uids`; otherwise 403. Missing/invalid registry or profile → fail closed.
  - `require_collection_access(uid, profile_id, collection_id)` → collection file resolution under `/var/lib/photo-tools/collections/<uid>/<profile-id>.json` (or equivalent configured root); ownership check; 403 on mismatch. Collection content is never served to a UID not allowed on the profile.
  - `require_job_access(uid, job_id)` → job records (P5-T04) are stamped with the creating UID; status/ownership check → 403 on mismatch. Job ID from the request is validated against the record (`JOB_NOT_FOUND`, `JOB_INVALID`) before serving.
  - Administration-gated checks (create/register/delete profiles, change permissions) require the container-local `photo-admin` group membership — checked against the container-local UID + group; never delegated to the client.
- Out of scope: Flask session/cookie handling (T02), runner mechanics (T04), route wiring (T06).

## File layout

- `src/websrv/authorization.py` — decorators and helpers.
- `test/test_authorization.py` — focused tests (Flask test client; throwaway `tmp_path` workspace; stubbed admin group).

## Contract

| Helper | Behavior |
|---|---|
| `require_auth` | Session present + valid → proceeds; else redirect/error 401. |
| `require_profile_access` | UID ∈ `allowed_uids` → proceeds; else 403. Fails closed on registry/validation errors. |
| `require_collection_access` | uid-partitioned file read (no cross-UID access) → proceeds; else 403. |
| `require_job_access` | Record exists, belongs to UID → proceeds; `JOB_NOT_FOUND`/`JOB_INVALID` → 403/404. |
| Admin gate | `photo-admin` group + matching UID → proceeds; else 403. |

## Storage and file behavior

- Authorization reads the profile registry, collections, and job records read-only; never modifies them.
- Failures are logged (bounded) with operation ID and context; no paths or secrets.

## Security and compatibility rules

- Every check re-validates access per request; no caching of authorization decisions across requests.
- Never trust client-supplied profile/collection/job identity for authorization; resolve server-side from session UID + stored files.
- Any failure in the authorization stack (registry, store, group lookup) fails closed with a safe error.

## Acceptance criteria

- Unauthenticated request → 401; unauthorized profile → 403; cross-user collection → 403; cross-user job → 403; admin-only operations deny non-admins.
- No user can enumerate profiles/collections outside their UID.
- `test/test_authorization.py` passes via `pytest` in a throwaway workspace.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_authorization.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented: `src/websrv/authorization.py` — `require_auth`, `require_profile_access` (via `ProfileRegistry.get_accessible`), `require_collection_access` (uid-partitioned file read, path-traversal-safe collection id, 403 on mismatch), `require_job_access` (uid-partitioned job record read, owner check), `require_admin` (injected `photo-admin` group lookup, fail-closed). `src/scripts/export_tool.py` now stamps `owner_uid` on new job records. `create_app(..., auth=...)` unchanged.

Verification: `test/test_authorization.py` (8 tests) passes; full suite `344 passed`.
