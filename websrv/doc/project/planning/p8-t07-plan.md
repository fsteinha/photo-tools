# P8-T07 Implementation Plan — Phase 8 Regression Suite

**Work-plan status:** Done

**Requirements:** FR-016, NFR-002, NFR-004, NFR-005, NFR-007, NFR-009

**Dependencies:** P8-T01..T06.

## Goal and scope
Add black-box regression tests over the public Flask interface:

- Invalid files: wrong extension, empty file, malformed content, binary garbage.
- Oversized files: file larger than configured limit → 413; cleanup not leaked.
- EXIF-less images: explicit limitation message, no fabricated success.
- Importer failures: runner error → structured error; no success envelope.
- Timeouts: tool times out → bounded error, cleanup runs.
- Cleanup: staging dir removed on success and failure; test asserts absence.
- Job access control: owner-only reads; other UID gets 403/404; unauthenticated gets 401/redirect.
- Background job behavior: unrelated requests stay responsive while a job runs (bounded concurrency test).

## File layout
- `test/test_uploads.py` — upload tests.
- `test/test_jobs.py` — job persistence/access tests.
- `test/test_jobs_background.py` — background job tests.

## Security rules
- All tests use throwaway tmp workspaces, never the real photo library.
- Tests assert against production behavior; no bypass or weakened checks.

## Acceptance criteria
- All new tests pass via `pytest`; full suite green.

## Verification
- `.photo_tool_env/bin/python -m pytest test/test_uploads.py test/test_jobs.py test/test_jobs_background.py -q`
- `./test/run.sh --skip-install`
- Update this doc and master plan rows when done.

## Implementation result

**Status:** Done

**Evidence:** 8 new regression tests (6 in test/test_uploads.py: wrong extension, empty file, malformed PNG, binary garbage, oversized 413 with no staging leak, unauthenticated upload; 2 in test/test_jobs.py: unauthenticated job status, unauthenticated background upload). Existing T05/T06 tests cover EXIF-less reporting, tool timeout/failure cleanup, importer failure envelopes, and bounded concurrency/responsiveness. Full suite: 478 passed. Details: [P8-T07 plan](./p8-t07-plan.md).
