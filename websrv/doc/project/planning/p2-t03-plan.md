# P2-T03 Implementation — Atomic Profile Provisioning

**Work-plan status:** Done

**Requirements:** FR-005, FR-006, NFR-004, NFR-007

**Dependencies:** P2-T01 and P2-T02 are done. Reuse the registry and mount/path validation contracts in the [P2-T01 plan](./p2-t01-plan.md) and [P2-T02 plan](./p2-t02-plan.md).

## Goal and scope

Implemented a provisioning coordinator that makes a new profile visible only after its config and required database are ready. It covers both workflows:

1. **Create new:** prepare a profile config, create a new database using the existing database CLI, validate the resulting database, then publish the profile.
2. **Register existing:** inspect the selected database strictly read-only, prepare the config, then publish the profile without modifying the database.

Keep the coordinator independent of Flask and browser requests. P2-T04 will call these safe operations from the user-facing setup paths. Do not silently repair or migrate an existing database.

## Commit and rollback contract

- Validate the profile fields, UIDs, mount IDs, paths, config location, mount availability, and requested database action before creating any artifacts.
- Generate the UUIDv4 profile ID inside the trusted provisioning service. Do not add a CLI or browser parameter for choosing an ID.
- Added a registry publication API for a validated server-generated profile record. It revalidates the record, serializes registry writers with the existing lock, rejects collisions, and atomically publishes the complete registry snapshot.
- For a new database, reserve the database target exclusively, write the generated config under the profile ID, invoke `create_db.py` with an argument array and bounded timeout, and read-only inspect the result. Never operate on an existing target.
- For an existing database, require successful read-only inspection before preparing a config. The database is not opened for writing and must remain byte-for-byte unchanged.
- Commit the registry entry last. Before that commit, the profile must not appear in user-facing registry lookups or be usable by any UID. After the commit, all referenced artifacts must already exist and validate.
- If a step fails before registry publication, remove only artifacts created by that attempt. Identify created files by their exclusive reservation/inode or staging token; never delete an artifact that existed before the operation.
- If the registry write fails, rely on the registry's atomic snapshot semantics to preserve the previous registry, then roll back the config and any newly created database. Remove only sidecars proven to belong to this attempt.
- If rollback itself fails, return an explicit operational `PROFILE_ROLLBACK_FAILED` error with safe, actionable guidance. Never report success or leave a newly published usable registry entry.
- Serialize provisioning attempts with a profile-root transaction lock; continue using the registry lock for each registry snapshot update. Recheck target paths and collisions after acquiring the transaction lock.

The transaction boundary is the user-visible registry publication. A hard process or host interruption before publication may leave unreferenced config/database artifacts, but it must never make a partial profile usable. Normal validation, child-tool, timeout, and storage failures must attempt cleanup and report cleanup failures explicitly. Crash-orphan discovery/purging is not automatic in this task.

## API and integration

Refactor `ProfileTool.register_existing` and the new-database path to use the coordinator instead of writing the registry before configs are complete. Provide reusable operations for the P2-T04 setup service:

- `provision_new_profile(...)` — validate, reserve, configure, create and inspect a new database, then publish.
- `register_existing_profile(...)` — inspect read-only, generate config, then publish.

The CLI exposes these flows as `provision-new` and `register-existing`. Retain `create-config` and `create-database` only for already-registered profiles; they are not substitutes for either provisioning transaction. Existing standalone commands continue to refuse overwrites and use P2-T02 path validation.

Keep P2-T02's external JSON envelope and stable exit classes. Add stable codes for profile conflicts, create/registration failures, timeout, and rollback failure; do not return absolute host paths or raw child-process diagnostics. A failed validation is exit `2`, expected existing-profile/database conflicts are exit `3`, and storage/tool/rollback failures are exit `4`.

## Implementation

1. Added `create_profile_record` and `publish_profile` to `ProfileRegistry`. Profile IDs are generated internally; publication revalidates the record, rejects ID collisions, and uses the existing locked atomic snapshot writer.
2. Added a profile-root provisioning lock. Mount inventory, mount-relative paths, config targets, and database collisions are revalidated after acquiring the lock.
3. Added `ProfileTool.provision_new_profile(...)` and `register_existing_profile(...)`. Both prepare and validate artifacts before publishing the profile as the final operation.
4. Added `provision-new` to `photo-profile-tool`. The existing `register-existing` command now uses the transaction coordinator. Existing `create-config` and `create-database` remain standalone operations for registered profiles.
5. Added inode-checked rollback for attempt-created config and database files, including SQLite sidecars. Registry write failures preserve the prior snapshot; rollback failures return `PROFILE_ROLLBACK_FAILED`.
6. Added focused temporary-workspace tests for registry visibility order, database-tool timeout, registry-write failure, rollback failure, existing sidecars and symlink targets, concurrent provisioning, existing-database read-only registration, and CLI provisioning.
7. Updated the P2-T02 contract and the phase summary to describe the completed transaction boundary and operations.

## Acceptance criteria

- Neither create-new nor register-existing can publish a usable profile before its config and required database validation are complete.
- New profile IDs remain server-generated; no untrusted caller can choose an ID or storage path.
- Existing database registration performs read-only inspection only and leaves the database unchanged on both success and failure.
- New database creation refuses every pre-existing target, including empty files and symlinks.
- Failures at validation, config writing, database-tool start/exit/timeout, post-create inspection, and registry persistence leave no usable new registry entry.
- Ordinary failures remove only files created by that attempt. Pre-existing configs, databases, registry records, and unrelated files remain unchanged.
- A failed registry snapshot write preserves the previous registry. Rollback failures are explicit and never appear as successful provisioning.
- Concurrent provisioning cannot publish conflicting partial profiles or overwrite an existing database target.
- Focused tests use only temporary profile roots, mount roots, configs, and databases; they assert both file state and user-visible registry/access state.
- P2-T04 can invoke the two provisioning operations without reimplementing config, database, or registry transaction logic.

## Verification

Verified:

- `./.photo_tool_env/bin/python -W error::ResourceWarning -m pytest test/test_profile_registry.py test/test_profile_tool.py -q` — 41 passed.
- `./test/run.sh --skip-install` — 10 system tests and 128 tests in the unit/regression invocation passed without warnings.
- `compileall` for the changed Python modules and `git diff --check` — passed.
- Fault-injection and concurrency tests confirm that a failed attempt is not published, the previous registry snapshot survives a failed atomic write, and failures during rollback are explicit.

## Out of scope

- User-facing setup forms, confirmation screens, and workflow routing (P2-T04).
- Missing-config detection before `Config.ensure_file()` or default-config behavior (P2-T05).
- Broad integrated setup, permissions, and end-to-end system coverage assigned to P2-T06.
- Flask routes, authentication, administrator checks, deployment mount updates, database migrations, and automatic cleanup of crash-orphaned files.
