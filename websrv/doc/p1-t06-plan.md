# P1-T06 Documentation Plan — Configuration and Migration

**Work-plan status:** Done

**Requirements:** FR-006, NFR-006, NFR-008

**Dependencies:** P1-T01, P1-T02, and P1-T05 are complete. The config documentation describes the current config utility and keeps it distinct from the separate CLI setup planned in P1-T07.

## Goal and scope

Provide an accurate, user-facing reference for creating and maintaining Photo Tools configuration, understanding database/photo path behavior, and migrating existing relative-path configs to the current explicit absolute-path contract.

Use the configuration section of `README.md` as the user-facing reference. Keep the web-specific profile registry, mount authorization, and Docker setup details in the web-server concept and later deployment documentation; do not conflate those flows with local CLI setup.

## Documentation requirements

Document the current configuration shape and semantics:

| Setting | Documented meaning |
|---|---|
| `db_path` | Required absolute path to the SQLite database file. |
| `images_path` | Missing or `null` selects legacy photo storage beside the database; otherwise it is an absolute photo-root path. Loading the config does not move photos or rewrite stored paths. |
| `image_extensions` | Explain the runtime-supported suffixes and whether this config value currently controls them. Do not describe the list as user-configurable unless the implementation actually consumes it. |
| Config file path | CLI operations require an explicit absolute path to an existing config. Config creation is explicit and must not overwrite an existing config. |

Explain that database paths, photo roots, and import source paths supplied to current CLIs must be absolute. Distinguish those config/source paths from image paths stored inside SQLite, which remain relative and are not rewritten by config migration.

Provide a migration checklist for existing configs:

1. Back up the config and identify the actual database/photo locations in use.
2. Resolve each old relative path to the intended existing target. Do not assume the config file's directory is the base: prior relative-path behavior depended on the invoking working directory.
3. Replace relative `db_path` and non-null `images_path` values with absolute paths while preserving their targets. Keep `images_path` missing or `null` when retaining legacy storage.
4. Use the explicit config creation/setup command for new configs; do not overwrite an existing config or automatically move database/photo data.
5. Validate the config and run a read-only/low-risk CLI check before normal operations. Include an unrelated-working-directory example to demonstrate that absolute paths remove CWD dependence.

Clarify that directory preparation belongs to the CLI setup flow in P1-T07; config loading itself must not create photo roots or alter database contents.

## Implementation steps

1. Expand the README configuration section with a complete config example and field-by-field semantics.
2. Document supported image filename extensions based on the runtime implementation, including case handling where applicable. Check the `Config` default list against the `CPigDb` runtime list; explicitly avoid claiming that editing `image_extensions` changes runtime behavior if it is not wired through.
3. Add a safe, ordered migration procedure for relative-path configs, distinguishing config paths from database-stored relative image paths and preserving legacy `images_path: null` behavior.
4. Document the current config inspection/creation workflow and clarify that it writes a config but does not create database/photo roots or perform Docker/web setup. P1-T07 may later add a dedicated CLI setup flow.
5. Check the concept and nearby documentation for conflicting path examples or migration claims; update only directly related inconsistencies.

## Acceptance criteria

- A user can determine the valid config fields, required absolute paths, legacy mode, and the actual supported image extensions from the documentation.
- The migration steps explain how to preserve existing database/photo locations without assuming a CWD or config-directory base.
- The documentation clearly states that config migration does not rewrite stored image-relative paths or move photo/database files.
- Creation and validation examples use the current CLI contract and do not imply that config loading creates database/photo directories or data files.
- The CLI setup and Docker/web setup flows are described as separate responsibilities.
- Documentation does not claim unsupported configurability for `image_extensions`.

## Verification

Updated the README configuration reference with current schema/path semantics, case-insensitive runtime extensions, config creation and inspection commands, and a migration checklist. Checked the examples against `src/lib/config.py` and `src/lib/cpigdb.py`; the existing `image_extensions` config list is validated and stored but is not consumed by the database runtime.

`git diff --check` passed. No test-suite run was needed for this documentation-only change.

## Out of scope

- Changing path validation, config creation behavior, photo storage, or supported image formats.
- Implementing the CLI setup command (P1-T07) or Docker/web initialization.
- Automatically converting legacy configs or moving databases/photos.
