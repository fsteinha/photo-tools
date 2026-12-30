# P6-T07 Implementation Plan — Route Input Validation and Safe Error Responses

**Work-plan status:** Done

**Requirements:** FR-006, NFR-002, NFR-004, NFR-007

**Dependencies:** P6-T06 (routes). No Phase 6 task depends on this one.

## Goal and scope

Harden every route against client-influenced input:

- `src/websrv/validation.py` — validators/decoders:
  - Route IDs: `profile_id` (`^[a-z0-9-]{1,64}$`), `collection_id` (UUID-style/slug), `image_id` (positive integer), `job_id` (P5-T04 format), `uid` (server-resolved from session — never from the request).
  - Request bodies: enforce JSON object shape, string length caps, bounded tag counts, bounded collection name lengths, explicit enum/strategy whitelists.
  - Query parameters: validated against expected enums (strategy, pagination bounds); range checks.
  - File uploads: content-type and extension allowlist (`.jpg`, `.jpeg`, `.png`, `.webp` — configurable), fixed size cap (`MAX_UPLOAD_BYTES`), no partial-write; reject empty files.
  - No arbitrary config paths or server file paths from the client — anything path-like is rejected (`INVALID_ARGUMENTS`, 4xx); config is only ever resolved server-side from the registry.
  - Every response is sanitized: no absolute paths, no server paths, no environment details in error messages.
- Error surface: safe, machine-readable error envelopes (`INVALID_ARGUMENTS`, `PAYLOAD_TOO_LARGE`, `UPLOAD_REJECTED`, `VALIDATION_FAILED`, `NOT_FOUND`, `UNAUTHORIZED`, `FORBIDDEN`).

Out of scope: Flask sessions/auth (T02), template rendering (Phase 7).

## File layout

- `src/websrv/validation.py` — validators + error mapping.
- `test/test_validation.py` — focused tests (throwaway `tmp_path`).

## Contract

| Input | Rule |
|---|---|
| `profile_id` / `collection_id` / `job_id` / `image_id` | Shape + range validated; failure → `INVALID_ARGUMENTS`. |
| `uid` | Never accepted from the client; taken from the session. |
| Path-like strings (config, host paths, temp files) | Rejected outright. |
| Tag/collection names | Length + charset-validated; bounded counts. |
| Uploads | Size + type-checked pre-parse; rejected before staging. |
| Errors | Generic messages; no internal stack traces or paths. |

## Storage and file behavior

- No storage writes; pure validation layer.

## Security and compatibility rules

- Reject rather than guess: unknown enums, oversized payloads, or path-like values fail closed.
- Fail-closed on malformed JSON, malformed multipart, or missing required fields.
- Every error response is rate-limit-compatible and loggable (bounded context).

## Acceptance criteria

- Every accepted route input is validated against its contract; path-like strings are rejected; responses never contain paths.
- `test/test_validation.py` passes via `pytest` in a throwaway workspace.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_validation.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented: `src/websrv/validation.py` — fail-closed validators for profile_id, collection_id, job_id, image_id(s), names, tags, strategies, upload filename/bytes (extension allowlist, size cap, reject path-like values, empty uploads). `create_app` registers a `ValidationError` error handler (400 with safe code/message); routes.py now validates every input before any tool/registry access. 413 preserved for oversized uploads.

Verification: `test/test_validation.py` (12 tests) + `test/test_routes.py` (14 tests, regression) pass; full suite `370 passed`.
