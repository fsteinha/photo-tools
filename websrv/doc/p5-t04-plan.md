# P5-T04 Implementation Plan — Async Job / Result Identifier

**Work-plan status:** Done

**Requirements:** FR-015, NFR-005, NFR-009

**Dependencies:** P5-T01 (export), P4-T03 (atomic writes + locking patterns). This task adds the job/result identifier and machine-readable status envelope so the web layer (Phase 6) can prepare large archives asynchronously and poll a stable job id.

## Goal and scope

Extend `photo-export` with a job lifecycle:

- **Job record** — `<jobs-dir>/<job-id>.json`, mode `0600`, dir mode `0700`, atomic write via temp file + fsync + `os.replace` + `fchmod` (the same pattern as Phase 4 collections), guarded by an advisory `flock` per job id.
- **Job id** — sortable UTC timestamp + short random suffix: `YYYYMMDDTHHMMSSZ-<8 hex chars>` (e.g. `20261226T101500Z-ab12cd34`).
- **Statuses** — `queued`, `running`, `completed`, `failed`. The CLI is synchronous by default: a normal run prepares the archive and writes a `completed` (or `failed`) record before returning.
- **`--defer`** — record the job as `queued` without doing the work and return `{job_id, status: "queued"}` with exit 0. The web layer (Phase 6) will later reap `--defer` jobs; Phase 5 delivers the enqueue + status contract only (no background worker, no sleep/poll loop).
- **Status query** — `photo-export --status-id <job-id>` reads the job record and returns `{job_id, status, archive_path, size_bytes, failed_count, error}` in the envelope. Unknown job → `JOB_NOT_FOUND` (4).
- **`--jobs-dir`** — optional absolute path (default `<export-dir>/jobs`), validated like `--export-dir`.
- Job records are never modified by other jobs or by callers.

Out of scope: background worker threads/processes, web route wiring (Phase 6), job expiry/reaping, and the dedicated regression suite (P5-T05).

## File layout

- `src/lib/export_jobs.py` — `JobRegistry`: `create(job_id, status)`, `update(job_id, ...)`, `get(job_id)`, `list_jobs()`; atomic writes, flock, restrictive permissions.
- `src/scripts/export_tool.py` — wire `--defer` / `--status-id` / `--jobs-dir`; the normal run creates a job record in `completed`/`failed` status.
- `test/test_export_jobs.py` — focused job lifecycle tests.

## CLI contract

| Arg | Meaning |
|---|---|
| `--jobs-dir` | Optional absolute path; default `<export-dir>/jobs` |
| `--defer` | Record the job as `queued` and return immediately (no archive work) |
| `--status-id` | Query an existing job; mutually exclusive with `--defer` |

Success data (normal run): `{job_id, status: "completed", archive_path, size_bytes, entries_count, failed_count, ...}` — extends the P5-T01 envelope with `job_id` and `status`.

Success data (`--status-id`): `{job_id, status, archive_path?, size_bytes?, failed_count?, error?}`.

Errors: `JOB_NOT_FOUND` (4), `JOB_INVALID` (4) for unreadable/malformed job records (fail closed, never repaired).

Exit codes: `0` success; `3` partial success (unchanged from P5-T01); `2`/`4` for contract errors.

## Storage and file behavior

- Job records are owned by the caller-selected export dir + jobs dir; permissions restrictive (`0700`/`0600`).
- No other files are written; photo files, the database, and the collection file are never modified.
- Job records never leave `<jobs-dir>`; no untracked temp files remain.

## Security and compatibility rules

- Authorization re-validated on every operation; job ids are opaque opaque handles, never used to resolve paths.
- No shell-composed commands; all file operations via direct paths.
- Never accept arbitrary host paths from the caller; only `--jobs-dir`/`--export-dir`.

## Acceptance criteria

- A normal export returns a `job_id` and `status: "completed"` (or `failed` with the explicit error) and persists the job record atomically.
- `--defer` returns `{job_id, status: "queued"}` without preparing the archive.
- `--status-id` reads the record back and reports the same status (or `JOB_NOT_FOUND` for unknown ids).
- Orphaned job records never corrupt the export directory (atomic write, no temp files left).
- Tests run in throwaway workspaces only.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_export_tool.py test/test_export_jobs.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented in `src/lib/export_jobs.py` (`JobRegistry`: atomic record writes via temp file + fsync + `fchmod` + `os.replace`, `flock` per job id, mode `0700` dir / `0600` record, `JOB_INVALID` for malformed records, `JOB_NOT_FOUND` for unknown ids) and `src/scripts/export_tool.py` (`--defer` / `--status-id` / `--jobs-dir` wiring; normal runs create a `queued` job at start and transition to `completed` on success or `failed` with the explicit error code).

- Job id format: `YYYYMMDDTHHMMSSZ-<8 hex chars>`.
- `--defer` writes a `queued` job record and returns `{job_id, status: "queued"}` with exit 0; no archive work happens and no archive is produced.
- `--status-id` reads a record back and returns `{job_id, status, archive_path?, size_bytes?, entries_count?, failed_count?, error?}`; unknown id → `JOB_NOT_FOUND` (4); malformed/permissive/symlinked record → `JOB_INVALID` (4). `--defer` and `--status-id` are mutually exclusive.
- `--jobs-dir` defaults to `<export-dir>/jobs`; validated like `--export-dir`. Job records live only inside `<jobs-dir>`; no temp files are left behind.
- Normal-run envelope gains `job_id` and `status: "completed"`; hard failure paths record `status: "failed"` with the error code before propagating.

Tests: `test/test_export_jobs.py` — 8 focused scenarios (normal-run completed record + read-back, defer without work, unknown/invalid/malformed status queries, mutual exclusion, failed export records failed job, defer tolerates `--uid`). Full suite: 288 passed via `./test/run.sh --skip-install`.

Deviations from plan: `--defer` relaxes the config/collection/id arguments to be optional-alone (no archive work, no database access) rather than requiring the full export arguments. `--status-id` accepts only the query contract and rejects other export arguments.
