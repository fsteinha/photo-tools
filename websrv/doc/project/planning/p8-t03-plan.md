# P8-T03 Implementation Plan — Background Jobs for Long Imports, Consistency Checks, Exports

**Work-plan status:** Done

**Requirements:** FR-008, FR-016, NFR-009

**Dependencies:** P8-T02, Phase 5 (export jobs), P8-T04.

## Goal and scope
Run long imports, consistency checks, and exports as bounded background jobs instead of blocking web workers:

- `POST /api/uploads` accepts `?defer=true` or a JSON `defer: true` flag to enqueue instead of running synchronously.
- Consistency-check and export operations are never executed synchronously on the request thread for large workloads.
- Background job runner spawns the tool as a subprocess with bounded lifetimes (timeouts) and bounded output.
- While a job runs, unrelated requests (browse, collections, tags) remain responsive.

## File layout
- `src/websrv/jobs.py` (or `src/websrv/background.py`) — bounded background worker (thread/process pool) that owns the job lifecycle.
- `src/websrv/routes.py` — `POST /api/downloads` / `POST /api/uploads` defer to background when asked.
- `src/websrv/runner.py` — unchanged; jobs reuse `ToolRunner`.

## Contract
- Background enqueue returns `{ok: true, data: {job_id, status: "queued"}}` immediately.
- `GET /api/jobs/{id}` reports `queued`/`running`/`completed`/`failed`.
- Bounded concurrency (configurable); jobs may be deferred but never silently lost.

## Security rules
- Background jobs never bypass auth or authorization; job records carry owner UID and profile ID.
- Job records written with 0600 permissions in a 0700 directory.
- Bounded output captured; nothing unbounded is streamed to the web layer.

## Acceptance criteria
- Long-running uploads/exports return quickly with a job ID.
- Unrelated endpoints stay responsive while a job runs (bounded concurrency, non-blocking).
- Job lifecycle transitions are observable via the status endpoint.

## Verification
- `.photo_tool_env/bin/python -m pytest test/test_jobs_background.py -q` (new)
- `./test/run.sh --skip-install`

## Implementation result

**Status:** Done

**Evidence:** 5 new tests in test/test_jobs_background.py; POST /api/uploads?defer=true and POST /api/downloads (defer) enqueue via src/websrv/jobs.py JobRunner (bounded concurrency, atomic job records, 0600/0700); GET /api/jobs/<id> reports queued/running/completed/failed; unrelated endpoints stay responsive while a job runs; busy workers return 503 JOB_BUSY. Full suite: 463 passed. Details: [P8-T03 plan](./p8-t03-plan.md).
