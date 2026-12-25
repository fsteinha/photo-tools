# P1-T07 Implementation Plan — CLI Setup Initialization

**Work-plan status:** Done

**Requirements:** FR-006, FR-007, NFR-006, NFR-008

**Dependency:** P1-T05 is complete. Use P1-T06's documented config/path contract; update its README examples when this command is implemented.

## Goal and scope

Add a standalone, scriptable setup command at `src/scripts/init_cli.py` for preparing a new local CLI configuration. The command takes required absolute paths as CLI flags, creates only missing config/database-parent/photo-root directories, and writes a config that points to those paths.

This command does **not** create, repair, or migrate a SQLite database. After setup, the operator explicitly runs `create_db.py` when a new database is needed. Existing database and photo data must remain untouched.

## Accepted interface and behavior

| Input or state | Contract |
|---|---|
| `--config` | Required absolute path for the new config file. |
| `--db-path` | Required absolute path to the database file. The file may not exist yet; its parent directory is prepared. |
| `--images-path` | Required absolute path to the separate photo root. This setup flow creates/reuses separate-root configs; existing legacy configs with a missing or null `images_path` remain supported by the existing tools. |
| Missing parent directories | Create only the requested config parent, database parent, and photo-root directories. Reuse existing directories. Do not change ownership or permissions recursively. |
| Database path already exists | Leave it untouched; reject it if it is a directory. Do not open it to create or repair a database. |
| Config path already exists | Never overwrite it. If it is a valid config with the same effective database and photo paths, report that setup is already complete and succeed without modifying it. Otherwise fail with an actionable conflict error. |
| Repeated invocation | Reuse existing directories, recreate any required directories that are missing, and never rewrite an identical existing configuration. |
| Invalid input or filesystem failure | Return a nonzero status and explain the problem; do not report success or silently substitute defaults. |

The command is non-interactive and requires all three path flags. It must work from any current working directory and must not resolve relative paths against the config file or process directory.

## Implementation steps

1. Add `src/scripts/init_cli.py` with an `argparse` interface for the required absolute `--config`, `--db-path`, and `--images-path` arguments.
2. Reuse `Config` validation/default behavior rather than maintaining a second config schema. Generate the standard config fields; do not add an extension override because the current runtime does not consume the `image_extensions` config list.
3. Validate all paths and conflicting existing filesystem objects before creating directories. Create only missing requested directories; do not truncate or modify any existing config, database, or photo file.
4. Write the new config without clobbering a file created concurrently. On a matching existing config, return an explicit already-configured result without rewriting it; on a mismatch, fail and preserve it.
5. Keep database initialization separate. Explain that `create_db.py --config <absolute-config>` is the explicit next step for a new database.
6. Add focused CLI subprocess tests using temporary workspaces for fresh setup, creation/reuse of directories, working-directory independence, database non-creation/non-modification, matching reruns, conflicting configs, and invalid path-type collisions.
7. Integrate initialization into `test_new_database_and_photo_root_cli_flow` in `test/test_system.py`: replace its hand-written config with an `init_cli.py` invocation from an unrelated working directory; assert the config and requested directories exist while the database file does not; then continue through the explicit `create_db.py`, import, search, and consistency operations.
8. Update the README configuration section with the setup command, a complete example, rerun behavior, and the separate database-creation step.

## Acceptance criteria

- The setup command accepts the three required absolute paths and rejects relative paths.
- It creates a valid config and only the missing directories needed for the selected paths.
- It does not create a SQLite file, repair a database, move photos, or overwrite user data.
- Repeating setup with the same effective paths succeeds without rewriting the config; missing required directories are recreated. Conflicting existing configs are preserved and reported.
- The command behaves identically when launched from an unrelated current working directory.
- The system test exercises initialization as the first step of a full setup, database creation, import, search, and consistency workflow.
- Errors are explicit and nonzero; no default config, database, or photo root is silently substituted.
- Focused and system tests use only temporary paths and cover setup success, conflicts, reruns, failures, and the end-to-end workflow.
- The README distinguishes CLI path preparation from database creation and from Docker/web deployment setup.

## Verification

Implemented `src/scripts/init_cli.py` with required absolute path flags, directory preparation, no-overwrite config writing, matching-config reruns, and explicit separation from database creation. Added focused subprocess tests and integrated initialization into `test_new_database_and_photo_root_cli_flow` in `test/test_system.py`; that system flow now launches setup from an unrelated working directory, then creates the database and completes import, search, and consistency checks. Updated the README with setup and follow-up database creation instructions.

- Focused setup/config/system tests: **37 passed**.
- `./test/run.sh --skip-install`: **10 system tests and 87 unit/regression tests passed**.
- `compileall` passed for `src/lib/config.py` and `src/scripts/init_cli.py`.
- `git diff --check` passed.
- The full run emitted two existing `ResourceWarning`s from `test_ensure_file_creates_default_config`; all tests passed.

## Out of scope

- Creating or migrating SQLite databases; use the existing database CLI explicitly.
- Interactive prompts or optional path inference.
- Changing the supported image formats or wiring `image_extensions` into runtime filtering.
- Docker/web deployment initialization, container mounts, profile registration, or administrator bootstrap.
- Automatically converting existing relative-path configs.
