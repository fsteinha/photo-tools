# P2-T02 Implementation Plan — Profile and Config Tool

**Work-plan status:** Done

**Requirements:** FR-005, FR-006, FR-007, NFR-002, NFR-004, NFR-008

**Dependencies:** P1 is complete and P2-T01 is done. Follow the profile, mount-inventory, and persistence decisions in the [P0 decision record](./p0-decisions.md) and the registry contract in the [P2-T01 plan](./p2-t01-plan.md).

## Goal and scope

Added a standalone, machine-readable profile/configuration tool in `src/scripts/profile_tool.py`, backed by reusable operations in `src/websrv/profile_tool.py`. It is the script-level interface for validating a registered profile's generated config, inspecting an existing SQLite database without modifying it, creating a profile config, explicitly creating a new database, and registering an existing database after inspection.

Keep the tool independent of Flask and browser requests. Inputs that identify storage must be mount IDs and normalized paths relative to those mounts; never accept host paths or browser-supplied config paths. Reuse the P2-T01 registry and the existing config/database CLI contracts rather than duplicating their schemas or database mutation logic.

P2-T02 supplies the individual operations. P2-T03 adds the all-or-nothing workflow coordinating database, config, and registry changes; the user-facing setup paths are P2-T04.

## Operator mount inventory

Read a versioned, operator-owned mount inventory from `mounts.json` inside the configured persistent profile root (production default: `/var/lib/photo-tools/profiles/mounts.json`). The tool reads this file but does not let web requests modify it.

Version 1 contains mount IDs mapped to a kind and an absolute in-container root:

```json
{
  "schema_version": 1,
  "mounts": {
    "catalogs": {
      "kind": "catalog",
      "root": "/mnt/photo-data/catalogs"
    },
    "photos": {
      "kind": "photos",
      "root": "/mnt/photo-data/photos"
    }
  }
}
```

Require unique valid IDs, supported mount kinds, absolute roots, and existing directory roots. Reject malformed/unsupported inventories explicitly. The production path is fixed by server configuration; tests inject a temporary inventory and temporary roots. The inventory is operator-controlled and is not a source of paths supplied by a normal user.

## Tool operations and input rules

The tool is installed as `photo-profile-tool` and also runs as `python src/scripts/profile_tool.py`. Each subcommand accepts `--profile-root` (absolute, default `/var/lib/photo-tools/profiles`), `--tool-timeout` (positive seconds, default `60`), and `--output text|json`. JSON uses the shared P0-T07 envelope. Tests use temporary roots. The implemented operations are:

| Operation | Input | Behavior |
|---|---|---|
| `inspect-existing` | Catalog mount ID and database-relative path | Resolve only within the catalog mount, require an existing regular database file, and inspect it strictly read-only. Report whether it is a supported, usable catalog and any explicit schema issue. Do not repair, create, migrate, or register it. |
| `validate-config` | Registered profile ID | Resolve the record through P2-T01, load its server-generated config path without defaults, validate the config schema, and ensure its database and photo roots resolve to the record's approved mount IDs and relative paths. |
| `register-existing` | Display name, owner/allowed UIDs, catalog and photo mount IDs, and relative paths | Use the P2-T03 transaction: inspect read-only, prepare config, and publish only after validation. Existing-database registration must not modify the database. |
| `provision-new` | Display name, owner/allowed UIDs, catalog and photo mount IDs, and relative paths | Use the P2-T03 transaction to reserve a nonexistent database target, prepare config, invoke the existing database tool with a timeout, validate the resulting schema, and publish last. |
| `create-config` | Registered profile ID | Generate the config at the config path assigned by the registry. Derive absolute in-container database/photo paths from the approved mounts; never accept a config output path or arbitrary absolute storage path from the caller. Do not overwrite an existing config. |
| `create-database` | Registered profile ID | Explicitly create a database only when its resolved target does not already exist. Use the existing database CLI in JSON mode or its shared script-level interface; do not duplicate database schema or mutation logic. Never treat this operation as implicit repair of an existing file. |

The tool's administrative operations are internal interfaces. Authorization of the user-facing administrator action remains with the authenticated service/orchestrator; ordinary users must not gain profile-management rights by invoking a web-facing route. Every actual profile-content use continues to require the P2-T01 UID allowlist check.

`register-existing` and `provision-new` publish the registry entry only after all required artifacts are ready. Provisioning uses an exclusive transaction lock and removes only attempt-owned config/database files on failure. Rollback failures are reported explicitly; hard interruption may leave unreferenced artifacts but never a usable partial profile. See the [P2-T03 implementation](./p2-t03-plan.md).

## Path and database safety

- Validate mount ID and kind before resolving a profile-relative path. Reject absolute paths, empty/dot/parent components, backslashes, NULs, and malformed separators.
- Resolve existing paths and symlinks and prove the resolved target remains beneath the resolved approved mount root. For a not-yet-created database target, resolve and validate its existing parent chain; do not create directories outside the mount.
- Revalidate paths on each operation. A path that was valid when registered is not trusted if the mount, symlink, or filesystem state has since changed.
- Existing database inspection must use SQLite read-only mode (`mode=ro`), check database integrity and the expected Photo Tools schema/version, and close the connection deterministically. It must not instantiate a mutation/repair path such as `CPigDb.repair_schema()`.
- Return a structured status for a missing, corrupt, unsupported, or outdated database. An outdated database requires a later explicit migration/repair action; registration must not perform it.
- Refuse database creation if the target exists, including an empty or small file. Creation requires the parent directory to exist and be writable within the approved catalog mount.
- Generated config JSON must use absolute resolved in-container paths, conform to `Config` validation, and be written only under the persistent profile config directory with restrictive permissions and no-overwrite behavior. Do not call `Config.ensure_file()` or use built-in default paths.
- Do not include host paths, profile config paths, SQL diagnostics, or unnecessary absolute paths in JSON response messages.

The P2-T03 coordinator hardens the combined config/database/registry workflow, including rollback and visibility ordering. Standalone P2-T02 operations continue to fail explicitly and refuse to overwrite existing configs/databases.

## Error and output contract

In JSON mode, stdout contains exactly one P0-T07 version-1 envelope; diagnostics stay on stderr. Use stable operation error codes and the shared exit mapping:

| Exit | Cases |
|---|---|
| `0` | Requested inspection, validation, config creation, database creation, or registration completed. A valid existing database inspection is successful even when no changes are requested. |
| `2` | Invalid arguments/config, malformed inventory, unknown or wrong-kind mount ID, invalid relative path, or path outside an approved mount. |
| `3` | Expected domain outcome such as missing profile/database or incompatible/outdated database schema requiring explicit operator action. |
| `4` | Storage, SQLite, permission, child-tool, or unexpected operational failure. |

Do not report success-shaped fallback data on errors. Keep stable error codes independent of human-readable messages, and avoid leaking filesystem details to the browser-facing caller.

## Implementation and completion evidence

1. Added a strict version-1 `mounts.json` loader and mount-relative resolver. It validates mount IDs/kinds and roots, rejects malformed paths and symlink escapes, and revalidates paths when used.
2. Added read-only SQLite inspection using `mode=ro`, `PRAGMA query_only`, and `quick_check`; it verifies required tables/columns and the current schema version without migrating the database.
3. Added config validation against registry mount IDs and resolved paths. Generated configs are restricted to the server-managed `configs/<profile-id>.json` location, written with mode `0600`, and never overwrite existing files.
4. Added explicit `inspect-existing`, `validate-config`, `register-existing`, `create-config`, and `create-database` commands. New database creation reserves its target exclusively, invokes the existing `create_db.py --output json` tool without a shell, applies a timeout, validates the result, and cleans up the reserved file on failure.
5. Added `photo-profile-tool = "scripts.profile_tool:main"` as an installed command.
6. Added focused temporary-workspace tests in `test/test_profile_tool.py` for inventory errors, path containment and traversal, read-only inspection, corrupt/outdated schemas, config validation/collisions, registration rollback, explicit database creation, and JSON/error envelopes.

## Acceptance criteria

- The profile tool is a standalone script and its JSON stdout follows the shared versioned CLI contract.
- Only operator-configured mount IDs and normalized relative paths can identify database/photo storage; absolute or escaping paths are rejected.
- Symlink escapes are rejected for both existing and not-yet-created targets, and path containment is revalidated at use.
- Existing database inspection is read-only, reports schema/integrity incompatibility explicitly, and never creates or modifies the database.
- Database creation is an explicit operation and refuses any existing target; registration of an existing database requires a successful read-only inspection.
- Config creation uses only generated paths under the persistent profile volume, validates the resulting config, and refuses to overwrite existing files or invoke default-config creation.
- Errors have stable codes, correct exit classes, and no success-shaped fallback or unnecessary host-path leakage.
- Focused tests verify mount validation/containment, symlink escape rejection, read-only inspection, unsupported schemas, explicit creation, config collision, and JSON/error behavior using temporary workspaces only.
- Setup UI/flows and missing-config routing remain assigned to P2-T04 and P2-T05.

## Verification

Verified:

- `./.photo_tool_env/bin/python -W error::ResourceWarning -m pytest test/test_profile_tool.py -q` — 15 passed.
- `./test/run.sh --skip-install` — 10 system tests and 118 unit/regression tests passed with no warnings.
- `./.photo_tool_env/bin/python -m compileall -q src/websrv/profile_tool.py src/scripts/profile_tool.py` and `git diff --check` — passed.
- Built and inspected a wheel; it contains both profile-tool modules and the `photo-profile-tool` entry point.
- All profile-tool tests use temporary directories and SQLite files.

## Out of scope

- P2-T03 supplies atomic visibility and ordinary-failure rollback across provisioning steps.
- User-facing setup paths for new and existing databases (P2-T04).
- Missing-config routing before default config creation (P2-T05).
- Authentication, administrator authorization, Flask routes, browser forms, and per-request profile access integration.
- Writing or editing the host Docker deployment configuration or updating the operator mount inventory from host paths.
- Automatic database repair, migration, or destructive actions.
