# P2-T04 Implementation — Profile Setup Workflows

**Work-plan status:** Done

**Requirements:** FR-005, FR-006, NFR-002, NFR-004, NFR-007

**Dependencies:** P2-T01, P2-T02, and P2-T03 are done. Reuse the P2-T03 provisioning APIs and the mount/profile contracts in the [P0 decision record](./p0-decisions.md). P2-T05 owns missing-config detection and first-run dispatch; P6-T05/P6-T06 own authentication, authorization middleware, and Flask routes.

## Goal and scope

Implemented a safe setup service for an authorized administrator to create a new database profile or register an existing database. The service coordinates presentation-ready input and status with P2-T03; it does not reimplement mount resolution, config generation, database creation, registry publication, or rollback.

The transport-neutral service is callable by the future authenticated Flask setup route. No unauthenticated setup routes or first-admin web setup were introduced. P6-T05/P6-T06 will connect the service to the authenticated web application and UI; P2-T05 will detect missing profile configuration and route first-run users to setup.

## Workflow contract

Offer two explicit modes:

| Mode | Required inputs | Behavior |
|---|---|---|
| Create new | Profile name, catalog mount ID and normalized database-relative path, photo mount ID and normalized photo-root-relative path, designated owner, and explicit allowed-user selection | Show the chosen mount IDs and relative paths, require explicit confirmation, then call `ProfileTool.provision_new_profile(...)` once. Final existence, path, and permission validation remains inside the P2-T03 transaction and occurs before artifacts are created. |
| Register existing | Profile name, existing database mount ID/path, photo mount ID/path, designated owner, and explicit allowed-user selection | Inspect the database read-only, show a safe validation result, require confirmation, then call `ProfileTool.register_existing_profile(...)`, which inspects again within its transaction. Never repair, migrate, or write to the selected database. |

The service should return a narrow result containing the operation outcome and server-generated profile ID. Do not return config paths, absolute mount roots, raw child output, SQL diagnostics, or host paths. Map expected validation/conflict/operational failures to safe, actionable setup messages without changing P2-T03's stable error codes or exit classes.

## Input, mount, and access rules

- Populate catalog and photo mount choices from the operator-owned `mounts.json`; expose only configured mount IDs and kinds to the client, not host paths or unnecessary absolute in-container roots.
- Accept only mount-relative paths. Validate them on the server using the P2-T02/P2-T03 resolver; reject absolute paths, traversal, malformed separators, and symlink escapes. Client-side checks are only convenience and never authoritative.
- Do not create missing mount directories. The selected database parent and photo root must meet P2-T03's existing availability and permission requirements.
- Display names are labels only and must never become profile IDs, config paths, or storage paths.
- Resolve owner and allowed-user selections from trusted container-local account identities supplied by the authenticated/admin layer. Never accept raw UID values as an authorization mechanism from an untrusted request. Owner metadata does not grant access; require an explicit allowed-user selection, consistent with the P0-T05 policy.
- The setup service must only be reachable through an administrator-authorized caller. Its API must accept a trusted principal/context or be composed behind an explicit admin authorization check; it must not infer authorization from submitted UIDs or profile fields.
- A profile administrator is not automatically entitled to use the resulting photo profile. On success, offer normal profile selection only if the authenticated UID is in the new profile's explicit `allowed_uids`.

## Interaction and failure behavior

1. Present a clear choice between creating a database and registering an existing one; do not silently select a database or default profile.
2. For either mode, collect the profile label and configured mount IDs. Collect relative database/photo paths under those mounts, never host paths or config paths.
3. For new-database mode, show the selected target and explain that confirmation will create a database. Refuse pre-existing database targets and SQLite sidecars; do not imply that an existing target will be repaired or replaced.
4. For existing-database mode, show read-only schema/integrity validation before confirmation. An unsupported, corrupt, or outdated database stops setup and requires a separate explicit operator migration/repair action.
5. Submit one operation and show a pending state. Disable repeated submission while it is in flight; rely on P2-T03 locking and collision checks for correctness, not on the UI.
6. On success, show the profile name and outcome. On failure, show the safe message/code and retain the form values where safe. If rollback fails, prominently instruct the administrator to inspect the affected mount/profile state before retrying; never represent the attempt as successful.
7. Do not automatically redirect to photo contents unless the current UID has explicit access. Missing-config routing, login, CSRF enforcement, and session behavior remain owned by P2-T05/P6.

## Service boundary

Added `src/websrv/profile_setup.py` with explicit, testable methods for:

- returning configured mount IDs/kinds suitable for a setup form;
- inspecting an existing database read-only for the review/confirmation step;
- validating request fields and rejecting non-normalized paths without rewriting them or turning browser values into filesystem paths;
- passing validated profile fields to `ProfileTool.provision_new_profile(...)` or `register_existing_profile(...)`;
- translating stable operation errors into safe presentation results while preserving their codes for logs/diagnostics.

The service must not call the lower-level `create-config`/`create-database` operations as a multi-step substitute for P2-T03. It should not duplicate database schema checks, config creation, registry writes, or compensating cleanup. Flask request parsing, templates, CSRF, session/user lookup, and route decorators are outside this task and are implemented by P6.

## Implementation

1. Added typed request/result records for create-new and register-existing modes. Requests use account names resolved by a trusted adapter; raw UIDs, profile IDs, and config paths are not request fields.
2. Added an administrator-gated, transport-neutral `ProfileSetupService`. It validates confirmation and access selections, resolves configured mount choices without exposing roots, offers read-only existing-database inspection, and dispatches each confirmed operation to exactly one P2-T03 provisioning API.
3. Added an explicit trusted administrator check and account resolver boundary. Owner metadata does not grant photo access, and at least one allowed account must be explicitly selected.
4. Added stable, safe error mapping with HTTP status metadata for future routes. Raw tool diagnostics and absolute paths are not returned; rollback failure is unmistakable.
5. Added 10 focused tests in `test/test_profile_setup.py` for both workflows, mount choices, owner/access separation, read-only inspection, invalid paths, schema failures, authorization denial, confirmation, unknown users, and sanitized operational errors.
6. Updated the phase summary. Flask routes/templates, CSRF, session/user lookup, and missing-config dispatch remain with P6 and P2-T05 respectively.

## Acceptance criteria

- The create-new workflow calls `provision_new_profile(...)` exactly once; it does not separately create config/database or register a profile.
- The register-existing workflow calls `register_existing_profile(...)` only after the read-only validation/confirmation step; it never modifies the selected database.
- Browser-facing inputs contain only configured mount IDs and normalized mount-relative paths; no host path, config path, profile ID, or caller-selected UID becomes an authority.
- The service requires a trusted administrator context and explicit profile access selection; owner/admin status does not grant photo access implicitly.
- P2-T03 remains the authority for final path validation, transaction locking, generated profile IDs, database operations, registry publication, and rollback.
- Invalid requests, unavailable mounts, existing targets, and database schema failures do not publish a profile or leave setup-created artifacts.
- User-visible errors are safe and actionable; rollback failure is unmistakable and never reported as success.
- All tests use temporary profile roots, mount roots, databases, and photo directories.
- Flask routes/templates, login, CSRF, and automatic missing-config dispatch remain assigned to P2-T05/P6 and are not implemented as unauthenticated substitutes here.

## Verification

Verified:

- `./.photo_tool_env/bin/python -W error::ResourceWarning -m pytest test/test_profile_setup.py test/test_profile_tool.py test/test_profile_registry.py -q` — 51 passed.
- `./test/run.sh --skip-install` — 10 system tests and 138 tests in the unit/regression invocation passed without warnings.
- `compileall` for the setup and profile modules and `git diff --check` — passed.
- All setup-service tests use temporary profile roots, mount roots, databases, and photo directories.

## Out of scope

- Automatic first-run detection or redirect when a profile/config is missing (P2-T05).
- Flask app creation, setup routes/templates, login/session/CSRF, and administrator middleware (P6).
- First administrator creation, which remains an operator-only Docker bootstrap flow.
- Database migration/repair, arbitrary host-path selection, operator mount editing, and Docker deployment changes.
