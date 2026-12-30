# P9-T02 Implementation Plan — Complete Photo Workflow Acceptance Test

**Work-plan status:** Done

**Requirements:** FR-001, FR-005, FR-006, FR-009, FR-010, FR-011, FR-012, FR-014, FR-015, FR-016

**Dependencies:** P9-T01 test foundation; P9-T04 deployment/runtime interfaces for any container-backed acceptance variant.

## Goal and scope

Demonstrate the primary supported workflow through the authenticated application interface, using an isolated temporary database and photo root:

1. Authenticate a container-local test user.
2. Create or register a profile through the supported setup path.
3. Browse the date tree and select a node with descendant images.
4. Upload an accepted image through the public upload route and confirm registration.
5. Apply tags to selected image IDs.
6. Create a collection, add selected images, open it, and verify its members.
7. Download the whole collection and verify the resulting archive contents.
8. Delete the collection and verify that photo files and database rows remain intact.

Use the public Flask interface for user actions and assert externally observable results. Do not directly alter application state to make the workflow pass.

## File layout

- `test/test_websrv_workflow.py` — end-to-end workflow using P9-T01 fixtures.
- Existing UI/API tests — add only focused regression coverage if the integrated path reveals a concrete gap.

## Acceptance criteria

- The workflow completes from a clean temporary state without relying on an implicit profile or default database.
- Uploaded, tagged, collected, and exported records resolve to the same stable image IDs within the authorized profile.
- The exported archive contains the expected photo data and no unsafe or unrelated entries.
- Collection deletion removes only collection metadata; database rows and managed photo files remain.
- Failure responses are actionable and no failed operation is reported as successful.

## Verification

- `./.photo_tool_env/bin/python -m pytest test/test_routes.py test/test_uploads.py test/test_ui_collections.py test/test_websrv_e2e.py test/test_websrv_authorization_acceptance.py test/test_websrv_workflow.py test/test_jobs_background.py -q` — 52 passed.
- `./test/run.sh --skip-install` — 10 system tests and 502 unit/regression tests passed; the latter reported 44 warnings.
- If a Docker-backed variant is added, use an isolated Compose project and temporary bind roots; never reuse operator data or named volumes.

## Implementation result

**Status:** Done.

Added a real-tool workflow acceptance test using only `tmp_path` data and the supported profile-setup UI. It registers a seeded database, browses the date tree, uploads an EXIF photo, tags it, creates a collection, adds the photo, downloads and inspects the ZIP, then deletes only the collection and verifies that the photo/database record remains.

The test uncovered and fixed route/tool contract mismatches: tree and image routes now pass the managed config and JSON output flags; uploads preserve an allowed image extension and request JSON from both synchronous and queued imports; tag and collection routes use the CLI's actual arguments and JSON output; exports receive the managed profile config. Synchronous downloads now return a ZIP attachment only after checking that the generated regular file resolves inside the configured export directory, rather than returning a server filesystem path.

The focused route/workflow set and the complete system/unit suite pass. All test databases, photo data, staging files, collection data, and exports are isolated under pytest temporary directories.
