# P2-T06 Implementation Plan — Profile Workflow Integration Tests

**Work-plan status:** Done

**Requirements:** FR-004, FR-005, FR-006, NFR-002, NFR-004, NFR-007

**Dependencies:** P2-T01 through P2-T05 are done. Exercise the registry, profile tool, setup service, and config guard together without adding Flask routes or changing their service boundaries.

## Goal and scope

Verify the user-visible profile workflows across the Phase 2 service boundaries: creating a new database, registering an existing database, handling missing/invalid config and storage permission errors, and ensuring failures never publish a partially usable profile.

Most individual contracts already have focused tests. P2-T06 closed the integration gaps rather than duplicating those tests by adding a focused workflow test module using the real `ProfileSetupService`, `ProfileTool`, `ProfileRegistry`, and `ProfileConfigGuard`, with temporary profile/mount roots and SQLite databases. All filesystem and database state remains under the pytest temporary workspace.

Do not add product behavior, Flask integration, authentication, migrations, or automatic repair. If a workflow exposes a bug, fix only the directly related behavior and add a regression assertion.

## Implementation result

Added `test/test_profile_workflows.py` with six integration cases using the real setup service, profile tool, registry, and config guard. Successful new-database and existing-database flows reach `READY`; registration preserves database bytes and access remains limited to the explicit allowlist. Injected read, target-write, and registry-publication permission failures return safe errors and leave no partial profile. Late publication failures preserve the prior registry snapshot, roll back attempt-owned configs/new databases, and leave existing databases unchanged.

The tests use pytest temporary roots and deterministic fault injection rather than host mode bits. No production behavior changes were needed.

## Existing coverage and P2-T06 additions

| Concern | Existing coverage | P2-T06 addition |
|---|---|---|
| Missing, malformed, symlink, and non-regular configs; default fallback prevention | `test/test_profile_config_guard.py` | Kept detailed guard state coverage there; verified complete setup results resolve to ready profiles through the guard. |
| Existing database registration and read-only behavior | `test/test_profile_setup.py`, `test/test_profile_tool.py` | Verified the registered profile is ready through the guard and the database remains byte-for-byte unchanged across setup. |
| New database creation and setup authorization/access selection | `test/test_profile_setup.py`, `test/test_profile_tool.py` | Verified a successful setup request produces a ready profile with the explicit allowlist and no implicit owner/admin access. |
| Permission and storage failures | Registry atomic-write failure had simulated `PermissionError`; profile layers had operational-error handling | Added deterministic injected permission failures at database inspection, database target validation, and registry publication; verified safe errors and no partial profile. |
| Rollback and absence of partial registration | `test/test_profile_tool.py` had lower-level failure/rollback cases | Exercised late provisioning and registration failures through the setup service; verified registry visibility, artifact rollback, and preservation of existing state. |

## Test design

Added `test/test_profile_workflows.py` with temporary `profile_root`, catalog and photo mounts, and a helper to create a valid schema-versioned database. It uses the real services and dependency adapters, never production storage locations or the developer's real workspace as test data.

1. **Create-new workflow reaches ready:** submit a confirmed administrator request through `ProfileSetupService`; assert the resulting profile is accessible only to the explicitly selected UID, its config and database exist and validate, and `ProfileConfigGuard.resolve_profile(...)` returns `READY`.
2. **Register-existing workflow remains read-only:** capture the existing database bytes, review and submit registration, then assert the bytes are unchanged, the registry profile is accessible only to its allowlist, and the guard resolves it as `READY`.
3. **Inspection permission failure:** inject a read-permission failure for an existing database. Assert a stable safe setup error, unchanged database bytes, no generated config, and no published profile.
4. **New-target permission failure:** inject a write/execute permission failure for the selected catalog parent. Assert provisioning stops before artifacts or registry publication and exposes no absolute mount path.
5. **Late registry-publication failure:** inject a permission failure in the registry snapshot write after setup artifacts have been prepared. Assert the service does not report success, the previous registry snapshot and records are preserved, attempt-owned config/new database artifacts are rolled back, and the attempted profile is not accessible.
6. **No partial state after a failed request:** on failure cases, check both `list_for_management()`/`get_accessible(...)` outcomes and the relevant artifact paths. For existing-database registration, confirm the selected source database is never removed or modified.

Use fault injection (for example, monkeypatching the narrow filesystem boundary) instead of relying on `chmod` alone: tests may run with elevated privileges, where mode-bit permission checks are not reliable. Assert safe public messages/codes, not operating-system diagnostics or host paths.

## Acceptance criteria

- New-database setup completes through the real setup and provisioning layers, validates through the guard, and grants access only to explicitly allowed UIDs.
- Existing-database setup completes through review and registration without changing the selected database and validates through the guard.
- Injected read/write/registry permission failures surface as safe failures, not success-shaped results or first-run states.
- A failed operation cannot create an accessible registry record or leave an attempt-owned config/database presented as a completed profile.
- A late failure preserves pre-existing registry contents and existing database bytes; rollback affects only artifacts owned by the failed attempt.
- Tests use only temporary paths and deterministic fault injection; no test depends on host permissions or mutates a real user/database workspace.
- Existing P2-T05 default-fallback protections remain covered; no `Config.ensure_file()` fallback, default config, or default database is introduced.
- Flask request handling, routes, login, CSRF, deployment permissions, database repair/migration, and operator mount configuration remain out of scope.

## Verification

Verified:

- Workflow tests: 6 passed.
- Guard, setup, profile-tool, registry, and workflow tests: 69 passed.
- `./test/run.sh --skip-install`: 10 system tests and 156 unit/regression tests passed.
- `compileall` for the new test module and `git diff --check` passed.

## Out of scope

- Duplicating already-covered low-level registry, profile-tool, guard, or setup-service unit tests without exercising a missing integration boundary.
- Changing the P2-T01 through P2-T05 APIs except for a narrowly scoped correction required by a failing integration case.
- Flask routes/templates, authentication, administrator middleware, user sessions, CSRF, and web request end-to-end tests (P6).
- Real host filesystem permission changes, database migration/repair, and automatic recovery.
