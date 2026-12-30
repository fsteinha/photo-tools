# P8-T01 Implementation Plan — Authenticated Multipart Upload with Limits and Extension Allowlist

**Work-plan status:** Done

**Requirements:** FR-016, NFR-002, NFR-004, NFR-007

**Dependencies:** P6-T06 (routes), P6-T04 (runner). The browser UI was not part
of this endpoint task; it was added later as [P8-T08](./p8-t08-plan.md).

## Goal and scope
Tighten the upload endpoint so it is a real multipart upload, not a JSON/base64 wrapper:

- Accept `multipart/form-data` `POST /api/uploads` with `file` (image), `profile_id`, optional `tags`.
- Enforce configurable per-request size limits (default 10 MiB) independent of Flask's global limit.
- Validate the filename extension allowlist (`.jpg`, `.jpeg`, `.png`, `.gif`, `.tif`, `.tiff`, `.heic`, `.webp` — exact list must match configured image extensions) and reject path-like or empty names.
- Reject oversized/invalid files with structured errors (`PAYLOAD_TOO_LARGE`, `INVALID_IMAGE`, `INVALID_REQUEST`) and HTTP status codes (413/400).
- Auth: only authenticated users; profile checked via `_require_profile`; CSRF enforced by the existing before-request guard.

Out of scope: import logic (P8-T02), background jobs (P8-T03), job persistence (P8-T04), EXIF limitation reporting (P8-T06).

## File layout
- `src/websrv/routes.py` — replace the JSON/base64 upload handler with multipart parsing.
- `src/websrv/validation.py` — extend upload validators with multipart/form parsing helpers; keep `validate_upload_filename` / `validate_upload_bytes` semantics.
- `src/websrv/app.py` — configure `MAX_CONTENT_LENGTH` / max upload bytes per deployment.

## Contract
- `POST /api/uploads` (multipart) → `{ok: true, data: {...}}` or structured error envelope with status 400/413/401/403/502.
- Success returns only after the importer confirms registration (see P8-T02); this task only delivers the upload endpoint contract.

## Security rules
- No path traversal in filenames; basename only; extension allowlist checked case-insensitively.
- Size limits enforced before reading the body fully into memory (stream to staging with a byte cap).
- No arbitrary filesystem paths accepted from the client.

## Acceptance criteria
- Oversized uploads rejected with 413 and no file written.
- Non-image/disallowed extensions rejected with 400.
- Authenticated unauthorized users rejected with 401/403.
- Existing JSON API surface unchanged.

## Verification
- `.photo_tool_env/bin/python -m pytest test/test_uploads.py -q` (new)
- `./test/run.sh --skip-install`

## Implementation result

**Status:** Done

**Result:** `/api/uploads` now accepts `multipart/form-data` with a `file` part, `profile_id`, and optional `tags`. Request size is enforced before buffering (413); per-request cap via `max_upload_bytes` config (default 10 MiB). Filename allowlist is read from the profile config (`image_extensions`) with the static default fallback; path-like/empty names rejected (400); non-image magic bytes rejected (400). `test/test_routes.py` upload tests migrated to multipart.
