# P8-T06 Implementation Plan — EXIF-less Image Limitation Reporting

**Work-plan status:** Done

**Requirements:** FR-016, NFR-005

**Dependencies:** P8-T02.

## Goal and scope
Communicate the existing importer limitation to users when an image cannot be imported because it has no EXIF creation time:

- Detect the EXIF-less failure mode (the importer skips the image and returns a skip/error).
- Present a clear, actionable message: the image could not be imported because it has no EXIF creation time, which the importer requires.
- Do not report success when the image is skipped; surface the skip explicitly.
- The message is never a fabricated success.

## File layout
- `src/websrv/routes.py` — upload response error mapping for the EXIF-less case.
- `src/websrv/cli_errors.py` (if needed) — mapping from importer error codes to user-facing strings.

## Contract
- Upload response with partial success: `{ok: false, error: {code: "EXIF_MISSING", message: "…"}}` or `{ok: true, data: {skipped: [...]}}` when the tool reports an explicit skip — success is only reported when the tool confirms registration.

## Security rules
- User-facing message never includes internal paths or filesystem details.
- No EXIF data is logged or returned beyond the limitation message.

## Acceptance criteria
- Uploading an EXIF-less image yields an explicit, actionable message.
- No success is reported for a skipped image.
- Upload path still succeeds for images with valid EXIF.

## Verification
- `.photo_tool_env/bin/python -m pytest test/test_uploads.py -q`
- `./test/run.sh --skip-install`

## Implementation result

**Status:** Done

**Result:** Upload handler now checks the tool's `added`/`skipped` counts: an all-skipped upload (typically missing EXIF creation time) returns 422 `EXIF_MISSING` with an actionable message — success is only reported when the tool confirms registration. `test/test_uploads.py` covers the 422 case and the 200 success case.
