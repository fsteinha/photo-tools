# Photo Tools Web Server Implementation Plan

This plan turns the [web server concept](./webserver-concept.md) into sequenced, trackable implementation work. Complete phases in order unless a dependency is explicitly identified as independent.

## How to track work

- Every task has a stable ID, references one or more requirements from the concept, and has editable **Status** and **Completion / evidence** fields.
- Status values: `Not started`, `Planned`, `In progress`, `Done`, or `Blocked`.
- `Not started` means the task is identified but not yet scheduled. `Planned` means its scope/approach is accepted and queued, but the task itself has not started. `In progress` means active work is underway. `Done` means the task's stated deliverable is complete. For a planning/definition task, an accepted decision recorded in the decision document is sufficient; an implementation task is done only after its implementation and required verification. `Blocked` means work cannot proceed; record the blocker and next step.
- When work begins, change the status from `Not started` or `Planned` to `In progress`. When complete, set it to `Done` and record the deliverable and evidence appropriate to that task: for example, the decision record for planning work, or files and test results for implementation work.
- Mark a task `Done` when its own stated outcome and applicable requirement are satisfied. Phase exit criteria determine whether the whole phase is complete.
- Requirement references use IDs from the [concept](./webserver-concept.md#1-requirements): `FR-...` for functional requirements and `NFR-...` for non-functional requirements.
- Automated tests are maintained in this repository's `test/` directory. For every implementation task that changes behavior, update the relevant existing tests and add focused regression, unit, integration, or UI tests as appropriate; later phase-level test tasks supplement this work and do not defer it. Include the relevant test results in completion evidence.
- Use temporary databases and photo roots for tests; never run tests against a real photo library.

## Phase 0 — Resolve implementation decisions

**Dependencies:** None.

| Task ID | Task | Requirements | Status | Completion / evidence |
|---|---|---|---|---|
| P0-T01 | Use Flask for a server-rendered UI with a small JSON API. Target Python 3.12 in the web container while retaining the package's Python 3.9+ CLI compatibility; use server-side sessions and CSRF protection. | NFR-008, NFR-009 | Done | Accepted: Flask decision recorded in the [P0 decision record](./p0-decisions.md). |
| P0-T02 | Define the Docker boundary: web server and user-management/authentication components run in the container; database and photo data stay on host/external storage and are exposed only through explicit mounts. | FR-003, FR-017, NFR-002, NFR-010 | Done | Accepted: Docker boundary and setup-script flow recorded in the [P0 decision record](./p0-decisions.md). |
| P0-T03 | Use container-local Linux accounts authenticated through PAM, with administrator-only in-container provisioning, stable UID assignment, secure password reset, and narrowly scoped authentication privileges. Do not depend on host accounts or offer public self-registration in the first release. | FR-001, FR-002, FR-003, FR-017, NFR-001 | Done | Accepted: container-local PAM and first-admin bootstrap decision recorded in the [P0 decision record](./p0-decisions.md). |
| P0-T04 | Persist container-local account state, home directories, collections, and profile/configuration data in separate Docker volumes; restore accounts before dropping privileges; invalidate sessions on container recreation; define backup/restore and explicit user-data purge behavior. | FR-003, FR-012, NFR-003 | Done | Accepted: separate persistent volumes and lifecycle policies recorded in the [P0 decision record](./p0-decisions.md). |
| P0-T05 | Define the server-side profile registry, profile access policy, approved external storage mounts, and registry persistence. The browser must select configured mount/profile identifiers, not host paths. | FR-004, FR-005, FR-006, NFR-002, NFR-004, NFR-007 | Done | Accepted: versioned profile registry, mount allowlist, and UID-based access policy recorded in the [P0 decision record](./p0-decisions.md). |
| P0-T06 | Define per-user collection storage and ownership/permission rules for the unprivileged web process. | FR-012, NFR-003, NFR-007 | Done | Accepted: dedicated collections volume and UID/profile isolation recorded in the [P0 decision record](./p0-decisions.md). |
| P0-T07 | Define a versioned JSON output envelope, exit-code mapping, stderr diagnostics, explicit config arguments, and configurable subprocess timeout/output limits for web-invoked tools. Preserve human-readable CLI defaults. | FR-007, FR-008, NFR-005, NFR-008, NFR-009 | Done | Accepted: versioned JSON/exit-code and subprocess limits contract recorded in the [P0 decision record](./p0-decisions.md). |

### Phase 0 exit criteria

- Framework, Docker, container-local authentication, registry, and persistence decisions are documented.
- Container-managed users can authenticate without Photo Tools storing passwords or relying on host accounts.
- Allowed external mounts and user-to-profile authorization are explicit.
- Account/home persistence survives container replacement without putting database or photo data inside the container.
- Web-invoked tool output, exit codes, diagnostics, and timeout/output policies are defined.
- Decisions preserve the existing Python version and CLI workflows.

## Phase 1 — Establish tool contracts and separate photo storage

**Dependencies:** Phase 0.

| Task ID | Task | Requirements | Status | Completion / evidence |
|---|---|---|---|---|
| P1-T01 | Extend `Config` with a validated photo-root setting such as `images_path` and documented legacy behavior. Web configs must use stable in-container mount paths backed by external storage. | FR-006, FR-007, FR-016, NFR-004, NFR-006 | Done | Added validated `images_path`, legacy compatibility, CLI support, and fail-closed loading; 29 config/CLI/system tests passed. Details: [P1-T01 plan](./p1-t01-plan.md). |
| P1-T02 | Refactor `CPigDb` and import logic to store new photos under the configured photo root, not implicitly beside the database, while keeping existing stored paths resolvable. | FR-006, FR-008, FR-016, NFR-006 | Done | Added separate-root imports, root-first legacy resolution, and updated CLI path operations; 37 database/search/CLI/system tests passed. Details: [P1-T02 plan](./p1-t02-plan.md). |
| P1-T03 | Complete the legacy/new photo-root compatibility regression matrix across existing and fresh databases and CLI create/import/search/consistency flows. Use temporary workspaces. | FR-006, FR-016, NFR-006 | Done | Added CLI coverage for missing-key and `null` legacy configs plus a fresh separate-root create/import/search/consistency flow; 10 system and 67 unit/regression tests passed. Details: [P1-T03 plan](./p1-t03-plan.md). |
| P1-T04 | Define stable JSON output and exit statuses for scripts called by the web layer, retaining usable human-oriented CLI output. | FR-007, FR-008, NFR-005, NFR-008 | Done | Added a shared versioned JSON envelope and exit-code contract to all five web-invoked tools; text remains the default. Full verification: 10 system and 74 unit/regression tests passed. Details: [P1-T04 plan](./p1-t04-plan.md). |
| P1-T05 | Ensure new or modified scripts accept explicit command-line configuration and operation parameters and do not depend on the current working directory or silently create a default config. | FR-007, FR-008, FR-016, NFR-005, NFR-008 | Done | All five operational CLIs now require explicit absolute config paths; config data and import paths are validated, config creation is explicit, and README guidance is updated. Full verification: 10 system and 79 unit/regression tests passed. Details: [P1-T05 plan](./p1-t05-plan.md). |
| P1-T06 | Document config changes, path semantics, supported image extensions, and the compatibility/migration path. | FR-006, NFR-006, NFR-008 | Done | Expanded the README configuration guide with field/path semantics, the actual case-insensitive runtime extension list (and the unused config-list caveat), config inspection/creation examples, and a safe migration checklist. `git diff --check` passed. Details: [P1-T06 plan](./p1-t06-plan.md). |
| P1-T07 | Add a standalone CLI setup command that initializes Photo Tools for CLI use from explicit absolute config, database, and photo-root paths. Validate the requested paths, prepare only missing directories, create the config without overwriting existing files or data, and report actionable errors. Keep it separate from the planned Docker/web setup. | FR-006, FR-007, NFR-006, NFR-008 | Done | Added `src/scripts/init_cli.py`; it creates missing config/database-parent/photo-root directories and writes the config without creating the database. Matching reruns preserve the config. The system test now covers setup from an unrelated working directory followed by database creation, import, search, and consistency checks. Full verification: 10 system and 87 unit/regression tests passed. Details: [P1-T07 plan](./p1-t07-plan.md). |

### Phase 1 exit criteria

- Existing databases and stored image paths remain compatible; existing configs with relative paths require the one-time conversion documented in P1-T05/P1-T06.
- New profiles can store SQLite databases and photos in separate configured roots.
- Tool calls distinguish success, invalid input, and operational errors.
- CLI users can initialize configuration and required data directories through a dedicated setup command without manually editing config files; this remains separate from Docker/web deployment setup.
- Focused tests pass using temporary database and photo paths.

## Phase 2 — Build profile and setup tooling

**Dependencies:** Phase 1.

| Task ID | Task | Requirements | Status | Completion / evidence |
|---|---|---|---|---|
| P2-T01 | Implement a server-side registry of named profiles with stable IDs, config paths, display names, and per-container-local-user access rules. Persist it outside the image/writable layer. | FR-003, FR-004, NFR-003, NFR-007 | Done | Added a packaged, versioned JSON registry with explicit UID-filtered listing/lookups, separate management listing, strict validation, and locked atomic writes. Verification: 16 focused registry tests, 10 system tests, and 103 unit/regression tests passed. Details: [P2-T01 plan](./p2-t01-plan.md). |
| P2-T02 | Add a profile/config script tool to validate configs, inspect an existing database read-only, create profile configs, and create/register databases. Restrict paths to administrator-configured in-container mount roots. | FR-005, FR-006, FR-007, NFR-002, NFR-004, NFR-008 | Done | Added the packaged `photo-profile-tool` CLI, versioned mount inventory, safe mount-relative resolution, read-only schema inspection, protected config generation, and explicit create/register operations. Verification: 15 focused profile-tool tests; 10 system and 118 unit/regression tests passed without warnings. Details: [P2-T02 plan](./p2-t02-plan.md). |
| P2-T03 | Make profile creation atomic so failed validation or tool execution cannot leave a usable registry entry. | FR-005, FR-006, NFR-004, NFR-007 | Done | Added server-generated registry publication after artifact validation, a profile-root transaction lock, and rollback limited to attempt-owned files. `provision-new` and `register-existing` cover new and read-only existing databases. Verification: 41 focused registry/profile-tool tests, 10 system tests, and 128 tests in the unit/regression invocation passed without warnings. Details: [P2-T03 implementation](./p2-t03-plan.md). |
| P2-T04 | Implement setup paths to create a database with separate database/photo paths or register an existing database and photo root. Users choose configured external mounts, never arbitrary host paths. | FR-005, FR-006, NFR-002, NFR-004, NFR-007 | Done | Added the administrator-gated transport-neutral `ProfileSetupService` for mount choices, read-only database review, and confirmed create/register workflows delegated to P2-T03. It resolves selected local users through a trusted adapter and returns safe errors. Verification: 51 focused setup/profile tests, 10 system tests, and 138 tests in the unit/regression invocation passed without warnings. Flask routes/templates remain P6; missing-config dispatch remains P2-T05. Details: [P2-T04 implementation](./p2-t04-plan.md). |
| P2-T05 | Detect missing profile configuration before invoking `Config.ensure_file()` or any behavior that creates a default config. | FR-005, NFR-004 | Done | Added a Flask-independent registry-first `ProfileConfigGuard` with explicit first-run, no-access, unavailable, missing/invalid-config, and ready states. It checks UID access before config lookup, delegates present-config validation to `ProfileTool`, and never creates or falls back to defaults. Verification: 47 focused setup/profile tests; `./test/run.sh --skip-install` passed 10 system and 150 unit/regression tests. Flask integration remains P6. Details: [P2-T05 implementation](./p2-t05-plan.md). |
| P2-T06 | Test missing/invalid config, existing-database registration, database creation, permission errors, and absence of partial registration after failure. | FR-004, FR-005, FR-006, NFR-002, NFR-004, NFR-007 | Done | Added six cross-service workflow cases for new/existing database setup, guard readiness, explicit access, deterministic permission failures, and late publication rollback. Failures preserve existing registry/database state and leave no usable partial profile. Verification: 69 focused profile tests; `./test/run.sh --skip-install` passed 10 system and 156 unit/regression tests. Details: [P2-T06 implementation](./p2-t06-plan.md). |

### Phase 2 exit criteria

- Missing profile configuration leads to setup, not implicit default-database creation.
- Both setup paths validate schema and paths before registration.
- Existing database repair or migration is never silent.
- The registry accepts only server-approved paths and validates access on use.

## Phase 3 — Implement image listing, date tree, and search tools

**Dependencies:** Phase 1. This phase can proceed independently of Phase 2's UI work; final integration requires Phase 2.

| Task ID | Task | Requirements | Status | Completion / evidence |
|---|---|---|---|---|
| P3-T01 | Add a script tool returning stable, paginated image metadata for a profile config. | FR-007, FR-008, FR-010, NFR-008, NFR-009 | Done | Added the `photo-list-images` CLI and a read-only, snapshot-consistent metadata query with stable ID ordering, bounded configurable pagination, and the P0-T07 JSON contract. It returns basenames rather than filesystem paths and does not create defaults or migrate the database. Verification: 28 focused listing/database/CLI tests; `./test/run.sh --skip-install` passed 10 system and 166 unit/regression tests. Details: [P3-T01 implementation](./p3-t01-plan.md). |
| P3-T02 | Add a date-tree strategy returning year/month/day nodes from `creation_date` and identifying images without a usable date. | FR-009, FR-010, NFR-008 | Done | Added a read-only date-tree strategy with canonical date validation, chronological year/month/day nodes, stable selectors, descendant counts, and an `Undated` group. It shares P3-T01 schema/snapshot handling and does not repair data. Verification: 32 focused date-tree/listing/search/CLI tests; `./test/run.sh --skip-install` passed 10 system and 169 unit/regression tests. Generic node normalization remains P3-T03. Details: [P3-T02 implementation](./p3-t02-plan.md). |
| P3-T03 | Define a generic tree-node contract so the UI does not encode date hierarchy logic; make strategy selection explicit and extensible. | FR-009, FR-010, NFR-008 | Done | Added the generic recursive node contract, explicit strategy registry, and date-tree adapter; the `photo-tree` CLI requires an explicit strategy and emits the P0-T07 JSON envelope. Tree output preserves date ordering, selectors, counts, and Undated behavior without exposing date levels or paths. Verification: 22 focused tree/date/listing tests; `./test/run.sh --skip-install` passed 10 system and 178 unit/regression tests; editable install and `photo-tree --help` verified the entry point. Image queries for selected nodes remain P3-T04. Details: [P3-T03 implementation](./p3-t03-plan.md). |
| P3-T04 | Extend or wrap search so tree-node selection, tags, and pagination can be combined consistently. | FR-008, FR-009, FR-010, NFR-009 | Done | Extended `photo-list-images` with paired strategy/selector arguments and optional exact-token AND tag filters. Date selectors cover year/month/day descendants and P3-T02's strict Undated classification; all filters apply before snapshot-consistent stable-ID pagination. The P3-T01 JSON shape and legacy `search_images.py` behavior remain unchanged. Verification: 34 focused listing/strategy/date tests; `./test/run.sh --skip-install` passed 10 system and 190 unit/regression tests. Details: [P3-T04 implementation](./p3-t04-plan.md). |
| P3-T05 | Return stable database image identifiers rather than client-controlled file paths. | FR-010, FR-011, NFR-004, NFR-007 | Done | Search JSON now returns ordered database IDs without paths under envelope version 2; JSON tag updates require an ID and update only that row. Text search and name-based text tag updates remain compatible. IDs remain scoped to the authorized profile/database. Verification: 35 focused search/tag/CLI tests; `./test/run.sh --skip-install` passed 10 system and 192 unit/regression tests. Details: [P3-T05 implementation](./p3-t05-plan.md). |
| P3-T06 | Test year/month/day selection, descendant queries, pagination boundaries, empty nodes, and images with missing dates. | FR-009, FR-010, NFR-009 | Done | Added 15 boundary tests in `test/test_list_images.py`: parametrized year/month/day/Undated exact-ID selection, exact-fit pagination, last-page/overshoot flags, dated-only and undated-only empty-node cases, missing-date classification (NULL/empty/whitespace/impossible/noncanonical/blob), tree-count vs. listing-total consistency, and selector read-only checks. `./test/run.sh --skip-install` passed 10 system and 207 unit/regression tests. Details: [P3-T06 plan](./p3-t06-plan.md). |

### Phase 3 exit criteria

- A standalone script lists tree nodes and a page of images for any supported node.
- Selecting a year/month/day returns all and only images in that node's subtree.
- The output format supports another tree strategy without changing the UI contract.

## Phase 4 — Implement collections and batch tag tools

**Dependencies:** Phase 0 for storage/ownership decisions; Phase 1 for tool contracts.

| Task ID | Task | Requirements | Status | Completion / evidence |
|---|---|---|---|---|
| P4-T01 | Implement a collections tool storing collection metadata and member IDs outside SQLite in the dedicated persistent collections volume, partitioned by container-local UID and profile ID and owned by the unprivileged web-service account. | FR-003, FR-011, FR-012, NFR-003, NFR-007, NFR-008 | Done | Implementation result in [P4-T01 plan](./p4-t01-plan.md): `src/websrv/collections.py` + `photo-collections` CLI; 15 focused tests, full suite 222 passed. |
| P4-T02 | Support list, create, rename, delete, add-members, and remove-members as independent CLI operations. | FR-011, FR-012, FR-013, NFR-008 | Done | Implementation result in [P4-T02 plan](./p4-t02-plan.md): 5 new subcommands in `photo-collections`; 24 focused tests, full suite 231 passed. |
| P4-T03 | Use atomic writes and concurrency protection. Reject malformed files and report errors rather than replacing them with empty collections. | FR-012, NFR-003, NFR-005, NFR-007 | Done | Implementation result in [P4-T03 plan](./p4-t03-plan.md): atomic write via temp file + fsync + `os.replace` + `flock` serialization; 28 focused tests, full suite 235 passed. |
| P4-T04 | Report stale image references and allow their removal without affecting database records or photo files. | FR-012, NFR-005, NFR-007 | Done | Implementation result in [P4-T04 plan](./p4-t04-plan.md): `stale` and `remove-stale` subcommands via explicit `--config`; 34 focused tests, full suite 241 passed. |
| P4-T05 | Extend `set_tags.py` or add a batch tool to set tags on selected stable image IDs in one operation. | FR-008, FR-014, NFR-008 | Done | Implementation result in [P4-T05 plan](./p4-t05-plan.md): repeatable `--id` + `--collection-id` (read-only), per-image failure envelope (exit 3), 11 focused tests, full suite 252 passed. |
| P4-T06 | Test user/profile isolation, concurrent-safe updates, duplicate members, missing images, collection deletion semantics, and batch tag failures. | FR-011, FR-012, FR-014, NFR-003, NFR-007 | Done | Implementation result in [P4-T06 plan](./p4-t06-plan.md): new concurrency suite + 5 isolation/regression tests, 41 focused tests, full suite 259 passed. |

### Phase 4 exit criteria

- Collections persist outside the photo database, are isolated by user/profile, and survive container replacement.
- Deleting a collection does not delete photos or database rows.
- Collection mutations and batch tag changes are independently executable tools with explicit errors.

## Phase 5 — Implement download/export tool

**Dependencies:** Phase 1; integrates with collections from Phase 4.

| Task ID | Task | Requirements | Status | Completion / evidence |
|---|---|---|---|---|
| P5-T01 | Add a tool to resolve a collection or selected image IDs against an authorized profile and prepare an archive in a controlled temporary/export directory. | FR-015, NFR-005, NFR-007, NFR-009 | Done | 270 passed via ./test/run.sh --skip-install; websrv/doc/p5-t01-plan.md |
| P5-T02 | Validate each resolved path against the configured photo root; reject traversal, symlink escapes, and unsafe archive entries. | FR-015, NFR-002, NFR-004 | Done | 277 passed via ./test/run.sh --skip-install; websrv/doc/p5-t02-plan.md |
| P5-T03 | Define duplicate-name handling, missing-file behavior, maximum export size, archive naming, and cleanup/expiry policy. | FR-015, NFR-004, NFR-009 | Done | 280 passed via ./test/run.sh --skip-install; websrv/doc/p5-t03-plan.md |
| P5-T04 | Return a job/result identifier and machine-readable status for asynchronously prepared large archives. | FR-015, NFR-005, NFR-009 | Done | 288 passed via ./test/run.sh --skip-install; websrv/doc/p5-t04-plan.md |
| P5-T05 | Test empty collections, missing files, duplicate filenames, unsafe paths, size limits, and cleanup. | FR-015, NFR-002, NFR-004, NFR-007 | Done | 299 passed via ./test/run.sh --skip-install; websrv/doc/p5-t05-plan.md |

### Phase 5 exit criteria

- Collection and selected-subset exports produce valid downloads without exposing arbitrary filesystem paths.
- Export errors are explicit and bounded; no untracked temporary archives remain.

## Phase 6 — Implement authentication, sessions, and web orchestration

**Dependencies:** Phase 0, Phase 2, and the tool contracts from Phase 1.

| Task ID | Task | Requirements | Status | Completion / evidence |
|---|---|---|---|---|
| P6-T01 | Create the web application and deployment configuration using the framework selected in Phase 0. | FR-001, FR-003, NFR-002, NFR-008 | Not started | — |
| P6-T02 | Implement login against Linux accounts managed inside the container, plus session creation/expiry, logout, login rate limiting, and secure cookies. Do not mount or query host account databases. | FR-001, FR-002, FR-003, NFR-001, NFR-003 | Not started | — |
| P6-T03 | Add CSRF protection for state-changing requests and enforce HTTPS at the deployment boundary. | NFR-001, NFR-005, NFR-007 | Not started | — |
| P6-T04 | Build a subprocess runner using argument arrays, a controlled environment, explicit config paths, timeouts, bounded output, and structured error handling. | FR-007, NFR-004, NFR-005, NFR-008 | Not started | — |
| P6-T05 | Add authorization middleware checking container-local UID, profile access, collection ownership, and job ownership on every relevant request. | FR-002, FR-004, FR-012, NFR-007 | Not started | — |
| P6-T06 | Add web routes for profiles/setup, tree/image queries, collections, tags, upload staging, download jobs, and job status. | FR-005, FR-006, FR-010, FR-012, FR-014, FR-015, FR-016 | Not started | — |
| P6-T07 | Validate route IDs and request bodies; never accept arbitrary config paths or server file paths from clients. | FR-006, NFR-002, NFR-004, NFR-007 | Not started | — |
| P6-T08 | Test unauthenticated access, unauthorized profiles, cross-user collection/job access, CSRF failures, tool timeout/failure, and safe subprocess argument passing. | FR-001, FR-002, FR-004, FR-012, NFR-001, NFR-005, NFR-007 | Not started | — |

### Phase 6 exit criteria

- A logged-in container-local user can access only explicitly authorized profiles.
- Web operations use script tools for Photo Tools domain behavior and surface failures explicitly.
- Requests cannot execute arbitrary commands or read arbitrary server files.
- The web process is unprivileged; elevated account/authentication capability is isolated in a narrowly scoped helper.

## Phase 7 — Implement the photo and collection interface

**Dependencies:** Phases 2, 3, 4, and 6.

| Task ID | Task | Requirements | Status | Completion / evidence |
|---|---|---|---|---|
| P7-T01 | Add a profile selector and first-run setup assistant for creating or registering a database. | FR-004, FR-005, FR-006 | Not started | — |
| P7-T02 | Build the main layout with left navigation and a right-side image grid. | FR-010, FR-013 | Not started | — |
| P7-T03 | Render the date tree using the generic tree contract and support switching to the collection list. | FR-009, FR-010, FR-013 | Not started | — |
| P7-T04 | Add paginated thumbnails and multi-image selection. | FR-010, FR-011, FR-014 | Not started | — |
| P7-T05 | Add controls to create/select a collection, add/remove selected images, rename/delete collections, and apply tags. | FR-011, FR-012, FR-014 | Not started | — |
| P7-T06 | Show actionable loading, empty, missing-image, and error states. | FR-010, FR-012, NFR-005, NFR-009 | Not started | — |
| P7-T07 | Add UI tests for navigation, selection, collection actions, and tag submission. | FR-009, FR-010, FR-011, FR-012, FR-014, NFR-007 | Not started | — |

### Phase 7 exit criteria

- The interface matches the left-navigation/right-grid layout.
- A selected date node shows images in its subtree; selecting a collection shows its members.
- Users can select images, manage collections, and apply tags without direct database access from the browser.

## Phase 8 — Implement upload and asynchronous jobs

**Dependencies:** Phases 1, 2, and 6; UI integration depends on Phase 7.

| Task ID | Task | Requirements | Status | Completion / evidence |
|---|---|---|---|---|
| P8-T01 | Add authenticated multipart upload with request/file-size limits and an allowlist based on configured image extensions. | FR-016, NFR-002, NFR-004, NFR-007 | Not started | — |
| P8-T02 | Stage uploads in a non-public temporary directory and pass staged paths to `add_image.py` through the subprocess runner. | FR-007, FR-016, NFR-004, NFR-005 | Not started | — |
| P8-T03 | Run long imports, consistency checks, and exports as bounded background jobs rather than blocking web workers. | FR-008, FR-016, NFR-009 | Not started | — |
| P8-T04 | Store job owner, profile ID, timestamps, status, and bounded diagnostics; return status only to the owning user. | FR-002, FR-004, NFR-005, NFR-007, NFR-009 | Not started | — |
| P8-T05 | Clean up staged uploads on every success and failure path. | FR-016, NFR-004, NFR-005 | Not started | — |
| P8-T06 | Clearly report the existing importer limitation for images without EXIF creation time. | FR-016, NFR-005 | Not started | — |
| P8-T07 | Test invalid/oversized files, EXIF-less images, importer failures, timeouts, cleanup, and job access control. | FR-016, NFR-002, NFR-004, NFR-005, NFR-007, NFR-009 | Not started | — |

### Phase 8 exit criteria

- Upload success is reported only after `add_image.py` confirms registration on configured external mounts.
- Failed or timed-out jobs show explicit status and do not leak staged files or output to other users.
- Large imports and exports remain responsive to unrelated requests.

## Phase 9 — Integration, deployment, and acceptance

**Dependencies:** Phases 0–8.

| Task ID | Task | Requirements | Status | Completion / evidence |
|---|---|---|---|---|
| P9-T01 | Add end-to-end tests using container-local-auth test doubles where PAM integration is unsuitable, temporary configs, temporary SQLite databases, and temporary photo roots. | FR-001, FR-003, NFR-001, NFR-003, NFR-006 | Blocked | Phases 1–8 are not implemented and `websrv/` has no application source yet; resume when the auth/profile flows and web routes exist to exercise. |
| P9-T02 | Verify the full flow: authenticate, create/register a profile, browse the date tree, upload, tag, create a collection, download it, and delete the collection. | FR-001, FR-005, FR-006, FR-009, FR-010, FR-011, FR-012, FR-014, FR-015, FR-016 | Blocked | Phases 1–8 are not implemented and `websrv/` has no application source; resume after authentication, profile setup, browsing, collections, and upload flows exist. |
| P9-T03 | Verify access denial across users and profiles, including direct API calls that bypass UI controls. | FR-001, FR-002, FR-004, FR-012, NFR-001, NFR-007 | Not started | — |
| P9-T04 | Build and document the Docker image/runtime configuration. Persist account/home/profile data separately from administrator-selected host/external database and photo directories; never copy photo/database data into the image or writable layer. | FR-003, FR-012, NFR-002, NFR-003 | Not started | — |
| P9-T05 | Run the web process as a dedicated unprivileged container-local account; grant only required access to explicit data mounts and persistent home/profile storage. Do not mount the Docker socket or host account files. | FR-001, FR-003, NFR-001, NFR-002, NFR-003, NFR-004 | Not started | — |
| P9-T06 | Verify restart and container recreation: users, homes, collections, and registry/config persist; external databases/photos remain intact at stable mount points. | FR-003, FR-012, NFR-002, NFR-003, NFR-006 | Not started | — |
| P9-T07 | Add deployment/run instructions, required system dependencies, backup/restore guidance for persistent volumes and external data, and operational logging guidance. | FR-003, FR-012, NFR-001, NFR-002, NFR-003, NFR-008 | Not started | — |
| P9-T08 | Run the existing project test suite and targeted web/tool tests from `test/`; update or extend tests for uncovered regressions and resolve failures before release. | FR-007, FR-008, NFR-006, NFR-008 | Not started | — |
| P9-T09 | Review migration/legacy behavior, secrets/logging, mount/path validation, upload limits, archive safety, and error reporting before enabling the service. | FR-001, FR-006, FR-015, FR-016, NFR-001, NFR-002, NFR-004, NFR-005, NFR-006, NFR-007 | Not started | — |
| P9-T10 | Implement `websrv/docker-setup.sh` as a configurable, idempotent Bash/Docker Compose setup script. Validate Docker/Compose and explicit host data roots, build the image, reuse or initialize persistent volumes, run the secure interactive first-admin bootstrap when needed, start the service, and verify health. Never bake in a password or remove existing volumes. | FR-001, FR-003, FR-017, NFR-001, NFR-002, NFR-003, NFR-004, NFR-010 | Not started | — |

### Release acceptance criteria

- All functional requirements in the concept are demonstrated end-to-end.
- Existing CLI behavior and legacy database/config compatibility are covered by tests.
- All tests operate on throwaway workspaces, not a real photo library.
- The web process runs without root privileges, has documented container-volume/mount permissions, and has no default or unauthenticated database access.
- Container-managed users, homes, collections, and profile data survive container replacement; database and photo data remain on external mounts.
- The Docker setup script can be rerun without destroying persistent volumes, creates no default credentials, and does not start an unauthenticated service when first-admin bootstrap cannot complete.
- Setup, upload, consistency, export, and authentication failures are visible and actionable.

## Dependency overview

```text
Phase 0 -> Phase 1 -> Phase 2 -> Phase 6 -> Phase 7 -> Phase 8 -> Phase 9
                    \-> Phase 3 --------/
Phase 0 + Phase 1 -> Phase 4 -> Phase 5
Phase 1 + Phase 2 + Phase 6 + Phase 7 + Phase 4 -> Phase 8
```

Phases 3 and 4 can be developed in parallel after their stated prerequisites. Phase 5 can proceed once the tool contract and safe filesystem policy are established; collection export integration completes after Phase 4. Phase 9 is the release gate for the integrated system.
