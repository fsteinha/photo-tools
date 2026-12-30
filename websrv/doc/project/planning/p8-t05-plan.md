# P8-T05 Implementation Plan — Staged Upload Cleanup on Every Success and Failure Path

**Work-plan status:** Done

**Requirements:** FR-016, NFR-004, NFR-005

**Dependencies:** P8-T02.

## Goal and scope
Guarantee that staged upload files are removed on every path — success, failure, timeout, and exception:

- Wrap the staging/tool invocation in a `try/finally` that removes the staging directory.
- Cleanup is idempotent (missing dir tolerated) and must not hide the original error.
- No staged files leak into logs, error messages, or the browser.
- Failure cleanup also applies when the importer crashes or times out.

## File layout
- `src/websrv/routes.py` — upload handler cleanup block.

## Contract
- Upload response codes reflect the importer result, never the cleanup outcome.
- No path or filename is included in error bodies.

## Security rules
- Cleanup happens before the response is sent; no window where a staged path is observable.
- `shutil.rmtree(..., ignore_errors=True)` only; no recursive removal outside staging.

## Acceptance criteria
- Success path: staging dir gone.
- Tool failure: staging dir gone.
- Tool timeout: staging dir gone.
- Invalid request: no staging dir created or removed.

## Verification
- `.photo_tool_env/bin/python -m pytest test/test_uploads.py -q`
- `./test/run.sh --skip-install`

## Implementation result

**Status:** Done

**Result:** Staging dir (0700) and file (0600) are removed in `finally` on every upload path — success, tool failure, timeout, and exception. Cleanup is idempotent and never leaks paths. `test/test_uploads.py` covers cleanup on success, tool timeout, tool failure, and invalid-request (no staging created).
