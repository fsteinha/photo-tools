# P8-T09 Implementation Plan — Multi-File and Recursive Directory Upload

**Work-plan status:** Done

**Requirements:** FR-016, NFR-004, NFR-005, NFR-007

**Dependencies:** P8-T01, P8-T02, P8-T05, P8-T06, P8-T08.

## Goal and scope

Replace the visible file-input-plus-submit arrangement with one upload button.
Opening it presents an accessible source chooser for either multiple files or
a directory. Directory selection must include supported photos from every
descendant directory. Upload selected photos one at a time through the existing
authenticated multipart endpoint so the current per-file size limit, staging,
authorization, importer validation, and cleanup remain authoritative.

One failed or unsupported file must not prevent later photos from being
attempted. Show progress, skipped non-photo files, per-file failures, and the
number of photos confirmed added by the importer. Refresh automatically after
a fully successful batch. For a partial failure, keep every failure visible
and tell the user to refresh after reviewing the errors.

## File layout

- `src/websrv/templates/photo_toolbar.html` — single visible upload button,
  source chooser, hidden file/directory inputs, and progress/error regions.
- `src/websrv/static/js/photo-upload.js` — picker handling and sequential
  per-file requests through `POST /api/uploads`.
- `src/websrv/static/css/base.css` — source chooser and status styling.
- `pyproject.toml` — package the upload JavaScript asset in the runtime wheel.
- `test/test_ui.py` — verify the single button and both picker modes render.
- `test/test_websrv_deployment_config.py` — verify the built wheel includes
  and serves the upload JavaScript asset.
- `test/test_uploads.py` — retain endpoint validation, per-file limits,
  authorization, and staging cleanup regression coverage.
- `docs/webserver-manual.md` — explain multi-file and recursive folder uploads.
- `websrv/doc/project/webserver-concept.md` and
  `websrv/doc/project/webserver-implementation-plan.md` — record the extended
  upload requirement and task evidence.

## Security and compatibility

- Keep the server authoritative for authentication, CSRF, profile access,
  extension/content validation, per-file size limits, and EXIF requirements.
- Send each selected file separately; do not send client paths or directory
  paths to the server.
- Keep staged files private and rely on the existing per-request cleanup path.
- Display response messages as text; never interpret server messages as HTML.
- Preserve `POST /api/uploads` request/response behavior for existing clients.

## Acceptance criteria

- The photo toolbar has one visible upload button instead of an inline file
  field and separate Upload submit button.
- The source chooser allows multiple file selection or directory selection.
- Selecting a directory includes supported photos in nested directories.
- Files are attempted independently; invalid files do not stop the remaining
  selected photos from being processed.
- Progress, total imported photos, ignored non-photo files, and per-file
  failures are visible and accessible.
- Partial-failure details remain visible until the user chooses to refresh.
- The upload JavaScript is included in the distributable package and returns
  successfully from Flask's static route.
- Existing upload API limits, CSRF/auth checks, EXIF error messages, and
  staging cleanup behavior remain unchanged.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_ui.py test/test_uploads.py -q`
- `.photo_tool_env/bin/python -m pytest test/test_websrv_workflow.py -q`
- Browser smoke test using a throwaway Flask app and temporary upload tree.
- `./test/run.sh --skip-install`
- `git diff --check`

## Implementation result

**Status:** Done

The shared photo toolbar now has one visible **Upload photos** button. Its
accessible source dialog lets the user choose multiple files or a folder;
directory input enumerates nested files. The browser filters obvious
non-photo files, then sends each candidate separately through the existing
CSRF-protected upload endpoint. This preserves per-file size limits, server
validation, private staging, importer behavior, and cleanup. Progress, ignored
files, added-photo counts, and all per-file failures are reported. A partial
failure keeps details on screen and tells the user to refresh after reviewing
them; a fully successful batch refreshes automatically.

- A deployed smoke check found `/static/js/photo-upload.js` returned 404:
  `pyproject.toml` packaged CSS and templates but omitted `static/js/*.js`.
  Added the JS package-data pattern and a built-wheel Flask static-route
  regression test, preventing the visible button from losing its handler in
  installed/container deployments.
- Focused deployment-package and UI tests: 18 passed.
- Focused UI, upload API, and workflow tests: 28 passed.
- Browser smoke test with a throwaway app and nested temporary folder confirmed
  recursive selection, non-photo filtering, per-file error display, continued
  processing after rejection, and retained partial-failure details.
- Full suite: 10 system tests and 546 unit/regression tests passed (45
  warnings).
- `git diff --check` passed.
