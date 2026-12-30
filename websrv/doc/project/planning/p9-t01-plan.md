# P9-T01 Implementation Plan — Web End-to-End Test Foundation

**Work-plan status:** Done

**Requirements:** FR-001, FR-003, NFR-001, NFR-003, NFR-006

**Dependencies:** Phases 1–8 (complete); use existing app, route, profile, collection, export, and job contracts.

## Goal and scope

Create reusable end-to-end test support for exercising the Flask application across authentication, profile setup, browsing, mutations, upload, export, and persistence boundaries. Tests must run against isolated temporary state and must not require production accounts, mounts, or a real photo library.

- Use the Flask test client for request-level workflows.
- Inject a deterministic container-local-auth test double; do not make real PAM/account calls from unit or integration tests.
- Use temporary profile/config roots, SQLite databases, photo roots, collections, job registries, and export/staging directories.
- Reuse production routes, authorization, services, and tool invocation interfaces. Stub only external boundaries such as the auth helper or subprocess runner where a test needs deterministic control.
- Keep this task focused on shared fixtures/helpers and basic cross-layer wiring; P9-T02 owns the complete user journey and P9-T03 owns the negative authorization matrix.

## File layout

- `test/conftest.py` or a narrowly scoped `test/websrv_fixtures.py` — reusable temporary deployment fixture and auth/tool doubles.
- `test/test_websrv_e2e.py` — smoke-level authenticated workflow setup/teardown checks.
- Existing `src/websrv/` modules — change only if integration reveals a directly related wiring defect.

## Test environment contract

- Every fixture creates isolated state under pytest's temporary directory and cleans it up at teardown.
- Create users through the same trusted test adapter used by the app; assign stable test UIDs and explicit profile access.
- Use actual temporary SQLite and collection/profile files where feasible. Stub only slow or OS-specific boundaries; do not replace authorization or validation with permissive behavior.
- No test may read or write configured real home, profile, catalog, photo, or Docker volume paths.

## Acceptance criteria

- A test can create an app with explicit temporary paths and two container-local test principals without global mutable state leaking between cases.
- Login/session behavior, CSRF, route wiring, and tool calls are exercised through the public Flask interface.
- Test helpers fail explicitly on unexpected subprocess/tool invocations rather than returning success-shaped defaults.
- All added tests pass repeatedly and remain independent of Docker availability.

## Verification

- `./.photo_tool_env/bin/python -m pytest test/test_websrv_e2e.py test/test_ui_tree.py test/test_ui.py -q` — 23 passed.
- `./test/run.sh --skip-install` — 10 system tests and 480 unit/regression tests passed; the unit/regression run reported 43 warnings.
- Confirmed generated configs, database, photos, and application state are inside pytest's temporary workspace.

## Implementation result

**Status:** Done

Added a reusable `websrv_e2e` fixture in `test/conftest.py`. It provisions a temporary profile, creates a SQLite database and EXIF photo through the real CLI tools, injects a two-user container-auth test double, and wires the Flask app with isolated state roots. Added two black-box tests for authenticated profile listing/date-tree rendering and temporary-workspace isolation in `test/test_websrv_e2e.py`.

The first integrated run exposed that the HTML date-tree route invoked `photo-tree` without `--output json`; the route now requests the machine-readable envelope expected by `ToolRunner`. No auth, validation, or authorization behavior was bypassed.
