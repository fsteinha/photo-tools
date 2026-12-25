# P2-T05 Implementation Plan — Missing Profile Config Guard

**Work-plan status:** Done

**Requirements:** FR-005, NFR-004

**Dependencies:** P2-T01 through P2-T04 are done. Reuse `ProfileRegistry`, the P2-T02 `ProfileTool.validate_config(...)` contract, and the P2-T04 setup boundary. P6-T05/P6-T06 will connect this guard to authenticated requests and setup routes.

## Goal and scope

Detect first-run and missing-profile-config states before any web code can call `Config.ensure_file()` or otherwise create/load a default config. The web path must use the server-generated config associated with an authorized registry profile; it must never fall back to the user's default config or `./cpig_database.db`.

Implement a Flask-independent guard/state resolver under `src/websrv/`. Keep `Config.ensure_file()` behavior available to existing CLI workflows; do not change unrelated CLI defaults. Do not add web routes, authentication, or automatic repair in this task.

## Implementation result

Implemented `ProfileConfigGuard` in `src/websrv/profile_config_guard.py`. It reports missing/empty registry state separately from storage/schema errors, limits profile choices to the authenticated UID's allowlist, and returns the same unavailable result for unknown and unauthorized profile IDs before inspecting config files. Missing, symlink, and non-regular configs are rejected before loading; existing configs are validated through `ProfileTool.validate_config(...)`. The guard creates no default config/database and is Flask-independent; authentication, admin authorization, and request integration remain P6 responsibilities.

Focused coverage in `test/test_profile_config_guard.py` exercises these states, malformed registry handling, safe profile choices, explicit config validation, and no-default-fallback behavior.

## State contract

Represent expected states explicitly rather than returning a default `Config` or silently choosing a profile:

| State | Condition | Behavior |
|---|---|---|
| `SETUP_REQUIRED` | The profile registry is missing or valid but empty, as observed by an administrator-authorized caller | Return a first-run state for the P2-T04 setup flow. Distinguish missing from empty in internal reason metadata if useful. Do not create a registry or config file. |
| `NO_ACCESSIBLE_PROFILE` | A signed-in user has no profiles in their explicit UID allowlist | Do not treat this as global first-run or reveal whether other users have profiles. Return a safe no-access state. |
| `PROFILE_UNAVAILABLE` | The requested profile is absent or the caller's UID is not allowed to use it | Return the same safe state for both cases to avoid profile enumeration. Do not inspect or load its config. |
| `PROFILE_CONFIG_MISSING` | An accessible registry record points to a missing generated config | Stop before config loading/default creation. Require explicit administrator recovery; do not send this populated registry into the generic first-run setup flow or silently recreate the file. |
| `PROFILE_CONFIG_INVALID` | The generated config is a symlink, non-regular file, malformed, invalid, or does not match the profile's approved locations | Fail closed with a safe configuration error. Do not substitute defaults. |
| `READY` | The caller is authorized and the registered config plus its profile paths/database pass the existing profile-tool validation | Return the selected server-side profile/config context for subsequent operations. Never return its config path to the browser. |

Registry storage or schema failures are operational/validation errors, not first-run states. Do not convert unreadable or malformed registry data into `SETUP_REQUIRED`.

## Resolution order and security

1. Read registry state before loading or persisting any config. A missing registry is a first-run condition only for an authorized setup caller; a valid empty registry has the same user-facing result.
2. For normal users, list only `ProfileRegistry.list_accessible(uid)` results. An empty accessible list is `NO_ACCESSIBLE_PROFILE`, not setup, and must not reveal global profile state.
3. When a profile is requested, call `get_accessible(profile_id, uid)` before inspecting the config path. Treat not-found and access-denied identically at the presentation boundary.
4. Use the registry's server-managed `config_path`. Check that it exists as a regular non-symlink file before invoking any config loader. A missing file is `PROFILE_CONFIG_MISSING`; do not call `Config.ensure_file()`, load the default config path, or invoke `create-config`.
5. For an existing config, reuse `ProfileTool.validate_config(profile_id)` (or an equivalent explicit-path validation API) so P2-T02 remains authoritative for config schema, mount/path matching, and database health. It loads the registered file explicitly and does not use `Config.ensure_file()` or persist in-memory defaults.
6. Return only a narrow internal readiness result. Browser-facing views receive profile labels/statuses, not config paths, absolute roots, database diagnostics, or unauthorized profile data.
7. Do not recreate a missing config or repair/migrate a database as a side effect of startup. Any future repair/setup action must be explicit, administrator-authorized, and use the P2-T03 transaction boundary where applicable.

The guard is not the authentication or administrator-authorization boundary. P6 must call global setup-state inspection only after administrator authorization and must call per-user profile resolution with the authenticated container-local UID. First-admin creation remains the operator-only Docker bootstrap.

## Service boundary

Add a small module such as `src/websrv/profile_config_guard.py` with typed state/result values and operations equivalent to:

- `registry_state(...)` — distinguish missing, empty, and populated registry states for an administrator-authorized caller without creating files;
- `profiles_for_user(uid)` — return only explicitly accessible profile records or safe labels;
- `resolve_profile(uid, profile_id)` — authorize first, detect missing/invalid config, then delegate full validation to `ProfileTool.validate_config(...)`.

Keep state inspection read-only. Do not make `Config.ensure_file()` the default path for any state. Keep the guard independent of Flask so its behavior can be tested using temporary profile roots.

## Implementation steps

1. Define typed startup/configuration states and safe errors for registry-missing, empty, no-access, profile-unavailable, missing-config, invalid-config, and ready outcomes.
2. Implement a registry-first guard that distinguishes first-run from storage/schema failures and never creates a registry, config, or default database.
3. Enforce per-UID access before config path inspection; return the same external result for unknown and unauthorized profile IDs.
4. Detect missing/non-regular/symlink configs before invoking config loading. For present files, reuse `ProfileTool.validate_config(...)` and its explicit config path behavior.
5. Add focused temporary-workspace tests for every state, including proof that `Config.ensure_file()` is not called and no default config/database is created.
6. Document the integration hook for P6 and update the phase summary with implementation and test evidence.

## Acceptance criteria

- Missing and empty registries produce an explicit setup-required state for administrators without creating any files.
- A user with no allowed profiles receives a no-access state rather than global setup state or information about other profiles.
- Access checks happen before profile-config lookup; unknown and unauthorized profile IDs are indistinguishable to callers.
- Missing, invalid, symlink, or non-regular profile configs never trigger default config creation or default-database use.
- A valid accessible profile is loaded only through its registry-managed config and existing P2-T02 validation.
- Malformed/unavailable registry storage is reported as an error, not treated as a first-run condition.
- No config repair, database migration, or implicit registration occurs.
- Tests use temporary profile roots, configs, mounts, and databases, and preserve the existing standalone CLI config behavior.
- Flask request integration, login/authorization middleware, and first-run routing remain assigned to P6; P2-T04 owns the setup operation service.

## Verification

Verified:

- Guard, setup, and profile-tool tests: 47 passed.
- `./test/run.sh --skip-install`: 10 system tests and 150 unit/regression tests passed.
- `compileall` for the guard and its tests, plus `git diff --check`, passed.
- Tests use temporary storage and explicitly verify no default config/database creation by the guard.

## Out of scope

- Flask app startup hooks, routes, templates, login, sessions, and CSRF (P6).
- Setup execution and profile creation (P2-T04).
- Automatic config recreation, database repair/migration, and default-profile selection.
- Changes to CLI users' explicit/default config behavior.
