# P8-T08 Implementation Plan — Browser Photo Upload

**Work-plan status:** Done

**Requirements:** FR-016, NFR-005, NFR-007

**Dependencies:** P7-T02, P7-T03, P8-T01, P8-T02, P8-T06.

## Goal and scope

Add a minimal, user-visible upload flow to the photo workspace:

- Provide a native browser file picker for one supported image at a time.
- Submit the selected profile, CSRF token, and image to the existing
  authenticated `POST /api/uploads` endpoint.
- Display upload progress, success, and safe endpoint errors in the page.
- Refresh the tree after success so newly imported photos are visible.
- Preserve the API's size, file-type, authorization, and EXIF validation.

## File layout

- `src/websrv/templates/photo_toolbar.html` — shared upload form and
  accessible status region on tree and collection views.
- `src/websrv/static/js/photo-upload.js` — submit with `fetch` and render the
  response.
- `test/test_ui.py` — verify the file picker and required request fields render.
- `docs/webserver-manual.md` — document the browser upload workflow.

## Security and compatibility

- The form sends the server-issued CSRF token and selected profile ID.
- The server remains authoritative for profile access, file type, and size.
- No host path or staging location is accepted from the browser.
- Upload errors are rendered as text, not interpreted as HTML.

## Acceptance criteria

- An authenticated user can open a browser file picker from the photo toolbar.
- The picker submits one image and reports API success or failure visibly.
- Success refreshes the tree; invalid image and EXIF errors remain visible.
- Existing API behavior and upload limits are unchanged.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_ui.py test/test_uploads.py -q`
- `.photo_tool_env/bin/python -m pytest test/test_websrv_workflow.py -q`
- `git diff --check`

## Implementation result

**Status:** Done

Added the upload form and browser-side request handling. The form carries the
selected profile and CSRF token to the existing upload route. The page shows
the server's safe error message or an added-photo count, then refreshes after
success. A UI regression test checks that the file picker, endpoint, profile,
and CSRF fields render. The shared toolbar is available in both the photo tree
and collection views, above the main photo area. The photo tree/collection
navigation remains in the left pane. Focused UI and upload tests passed.
Focused UI, collection, upload, and end-to-end workflow tests: 47 passed.
Full verification: 10 system tests and 545 unit/regression tests passed
(45 warnings).
