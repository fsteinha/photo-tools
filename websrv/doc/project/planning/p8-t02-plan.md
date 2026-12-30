# P8-T02 Implementation Plan — Staged Uploads passed to `add_image.py` via Subprocess Runner

**Work-plan status:** Done

**Requirements:** FR-007, FR-016, NFR-004, NFR-005

**Dependencies:** P8-T01, P6-T04 (runner).

## Goal and scope
Pass staged uploads to the existing `add_image.py` importer through the subprocess runner:

- Stage uploaded bytes into a non-public temporary staging directory (outside the photo library, on a configured mount or tmp).
- Invoke `add-image` with an argument array (never a shell) with explicit `--config` and `--photo` paths.
- Enforce per-operation timeout and bounded output capture via the runner.
- Do not report success until the tool reports registration (`scanned`/`added` envelope) — never fabricate success.
- Surface importer failures as structured errors (502 with tool error body).

## File layout
- `src/websrv/routes.py` — upload handler calls runner with the staged path.
- `src/websrv/runner.py` — existing runner; reuse as-is (do not duplicate domain logic).
- `src/websrv/app.py` — `staging_root` config key.

## Contract
- Staged staging path is never exposed to the browser.
- Upload response `{ok: true, data: {scanned, added, skipped, dry_run}}` only on tool success; otherwise the structured error envelope.

## Security rules
- Staging dir created with 0700 permissions; files written 0600.
- Staging dir always removed on every exit path (see P8-T05).
- Runner invoked without a shell; argument arrays only.

## Acceptance criteria
- Upload of a valid image through the endpoint results in a tool invocation, never a direct DB write.
- Tool failure yields a structured error and no fabricated success.
- Staged files never leak: removed on success and failure (see P8-T05).

## Verification
- `.photo_tool_env/bin/python -m pytest test/test_uploads.py -q` (new)
- `./test/run.sh --skip-install`

## Implementation result

**Status:** Done

**Result:** Staged uploads are written to a 0700 staging dir (0600 file) under the configured `staging_root`, and `add-image` is invoked via the subprocess runner with an argument array (`--config`, `--photo <staged>`, `--tags`). Success is reported only from the tool's envelope (`scanned`/`added`/`skipped`); tool failure surfaces a structured 502. No success is fabricated.
