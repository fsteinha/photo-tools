# P1-T05 Implementation Plan — Explicit, CWD-Independent CLI Inputs

**Work-plan status:** Done

**Requirements:** FR-007, FR-008, FR-016, NFR-005, NFR-008

**Dependency:** P1-T04 is complete; retain its text/JSON output and exit-code contract.

## Goal and scope

Make configuration and filesystem inputs explicit for the five web-invoked tools:

- `src/scripts/create_db.py`
- `src/scripts/add_image.py`
- `src/scripts/consistence_check.py`
- `src/scripts/search_images.py`
- `src/scripts/set_tags.py`

Apply the same explicit-config behavior in text and JSON modes. Also correct the `src/lib/config.py` command-line interface so it does not create a default config merely because it was run without an explicit action. Keep the tools runnable from any working directory by requiring absolute paths rather than resolving user paths against the caller's current directory.

## Accepted path and config contract

| Input | Contract |
|---|---|
| `--config` on each tool | Required, absolute path to an existing readable config file. Missing or relative values are invalid input. |
| Config `db_path` | Required absolute path. |
| Config `images_path` | `null` remains valid legacy mode; otherwise it must be an absolute non-empty path. |
| `add_image.py --photo` / `--dir` | Exactly one is required; the supplied path must be absolute. A directory must exist and be a directory. |
| Other operation parameters | Continue to be explicit CLI arguments: search filters, tag identifier/tags, consistency/repair/delete flags, and output mode. Keep existing semantic validation, including ISO dates and mutually exclusive `--id`/`--name`. |

Do not resolve relative paths against the current working directory and do not silently substitute defaults. The tools must check that the selected config exists before loading it; operational tools must not call `Config.ensure_file()` in a way that creates a config. Missing/invalid config and invalid relative paths use exit `2`; in JSON mode use the P1-T04 error envelope.

Config creation remains available only through an explicit `config.py --create` action. Require an absolute `--config` destination and an absolute `--db-path`; an omitted `--images-path` keeps the supported `null` legacy mode. Running the config utility without `--create` or an explicit existing config to inspect must not create files.

Keep `Config.default_config_path()` available for compatibility with programmatic callers, but the in-scope tool parsers must no longer use it as an implicit CLI default.

## Compatibility and migration

This deliberately changes the documented CLI behavior: callers must now pass an explicit config path, and existing configs with relative `db_path` or `images_path` values must be updated to absolute paths. Do not silently rewrite or reinterpret old config values based on whichever directory invoked the tool. Preserve the target database/photo locations by having the operator resolve each existing relative value once and save the corresponding absolute path. Database contents, stored image-relative paths, and `images_path: null` legacy behavior do not change.

Update README examples and config guidance to show explicit absolute paths. The broader configuration and migration documentation remains tracked by P1-T06.

## Implementation steps

1. Add shared CLI/path validation for required absolute config paths and existing config files; keep the versioned output handling from P1-T04.
2. Update the five tools to require `--config`, validate absolute paths and config-file existence before loading, and fail clearly rather than invoking implicit default creation.
3. Validate `db_path` as absolute and `images_path` as either `null` or absolute. Preserve relative path values in legacy database rows; no schema or photo migration is part of this task.
4. Validate import source paths as absolute and reject missing/non-directory `--dir` inputs rather than reporting an empty successful import. Keep a missing single-photo input represented according to the existing completed-import skip behavior.
5. Update `src/lib/config.py` CLI so `--create` is explicit, has an explicit absolute destination and database path, and an invocation with no action does not create the default config. Preserve programmatic default helpers unless a direct caller requires adjustment.
6. Update existing CLI/system/config tests to use absolute temporary paths. Add focused tests for required config, relative/nonexistent config, relative DB/photo/source paths, no implicit file creation in either output mode, explicit config creation, and invocation from a working directory different from the config/data locations.
7. Update README command examples and config behavior notes. Keep the P1-T06 documentation task open for the full migration guide.

## Acceptance criteria

- All five tools require an explicit absolute `--config` in both text and JSON modes.
- Missing configs fail clearly and do not create a default config file or database.
- Config DB/photo roots and import source paths are absolute, except `images_path: null` for legacy storage.
- Running a tool from an unrelated working directory still targets the configured database/photo roots and the explicitly supplied import source.
- The config utility creates a file only after an explicit `--create` with explicit absolute destination/database paths.
- Text remains the default output format; JSON envelopes and exit codes from P1-T04 remain unchanged.
- Existing database contents and relative paths stored inside SQLite are not rewritten.
- Tests use only temporary paths and verify both backward-preserved data behavior and the intentional config-path migration behavior.

## Verification

Implemented the explicit absolute-path contract across all five operational CLIs, added the explicit config-creation flow, updated README guidance, and added regression coverage for missing/relative configs and paths, no implicit creation, and working-directory independence. Existing database contents and stored image-relative paths are unchanged.

- Focused config/CLI/system tests: **42 passed**.
- `./test/run.sh --skip-install`: **10 system tests and 79 unit/regression tests passed**.
- `compileall` passed for the modified Python modules.
- `git diff --check` passed.
- The full test run reported existing `ResourceWarning`s for unclosed SQLite connections in config/database tests; all tests passed.

## Out of scope

- Profile authorization, approved mount allowlists, symlink escape protection, or profile-generated configs (Phase 2).
- Changing the database schema or rewriting image paths stored in SQLite.
- The comprehensive user-facing config/migration reference assigned to P1-T06.
