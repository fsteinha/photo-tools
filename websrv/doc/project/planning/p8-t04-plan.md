# P8-T04 Implementation Plan — Job Persistence and Owner-Only Status Reads

**Work-plan status:** Done

**Requirements:** FR-002, FR-004, NFR-005, NFR-007, NFR-009

**Dependencies:** P8-T03, P7 (UI integration). Phase 5 (`export_jobs.py`) as reference.

## Goal and scope
Make job records first-class, atomic, owner-only records:

- Persist `owner_uid`, `profile_id`, `created_at`, `updated_at`, `status`, and bounded diagnostics (truncated stderr/stdout, error code, duration) for every job.
- Reuse or extend the `JobRegistry` pattern (atomic write, fsync, flock, 0600/0700 permissions, sortable job IDs).
- Owner-only reads: `GET /api/jobs/{id}` returns the record only when `owner_uid` matches the authenticated UID; otherwise 403/404.
- Never expose raw filesystem paths, secrets, or unbounded diagnostics.

## File layout
- `src/lib/export_jobs.py` (or a generalized `src/lib/jobs.py`) — atomic registry.
- `src/websrv/authorization.py` — `require_job_access` (already present) extended to new job fields.
- `src/websrv/routes.py` — `GET /api/jobs/{id}` unchanged surface; bounded diagnostics in the payload.

## Contract
- Job record fields: `job_id`, `owner_uid`, `profile_id`, `collection_id?`, `status`, `created_at`, `updated_at`, optional `error`, optional bounded `diagnostics` (truncated to a configurable limit).
- Diagnostics are truncated and never include secrets or session material.

## Security rules
- Job files 0600 in a 0700 directory; no following symlinks (use `lstat`).
- Status endpoint enforces owner match on every request; no cross-user reads.

## Acceptance criteria
- Only the owner can read a job record; other UIDs get 403/404.
- Diagnostics are bounded (configurable cap, default e.g. 4 KiB).
- Job record is atomic and survives crashes.

## Verification
- `.photo_tool_env/bin/python -m pytest test/test_jobs.py -q` (new)
- `./test/run.sh --skip-install`

## Implementation result

**Status:** Done

**Evidence:** 7 new tests in test/test_jobs.py; JobRunner records owner_uid/profile_id/created_at/updated_at/status/duration_ms/error/bounded diagnostics (≤4 KiB); records written atomically via the shared JobRegistry (0600 record, 0700 dir, fsync, flock, lstat/symlink rejection); GET /api/jobs/<id> enforces owner match and returns bounded diagnostics/error. Full suite: 470 passed. Details: [P8-T04 plan](./p8-t04-plan.md).
