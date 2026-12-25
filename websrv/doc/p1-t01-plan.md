# P1-T01 Implementation Plan — Photo Root Configuration

**Work-plan status:** Done

**Requirements:** FR-006, FR-007, FR-016, NFR-004, NFR-006

**Scope:** Extend `Config` to describe a separately configurable photo root while preserving existing configs and CLI behavior. This task does not change where `CPigDb` stores photos; that behavior belongs to P1-T02.

**Historical note:** P1-T05 later superseded this task's relative-config-path semantics. Current CLI configs require absolute `db_path` values and absolute `images_path` values when non-null; a missing or null `images_path` remains legacy mode. See the [P1-T05 plan](./p1-t05-plan.md).

## Configuration contract

Add the JSON setting `images_path`:

```json
{
  "db_path": "./cpig_database.db",
  "images_path": null,
  "image_extensions": [".jpg", ".jpeg", ".png", ".bmp", ".gif"]
}
```

| Config value | Meaning |
|---|---|
| Key missing | Valid legacy config. Treat as legacy mode; do not move files or rewrite the config just because it was loaded. |
| `null` | Explicit legacy mode. P1-T02 will continue using the database's parent directory for photo storage. |
| Non-empty string | Configured photo root. Absolute paths are used as supplied; relative paths resolve against the current working directory, matching the existing `db_path` convention. |
| Empty/whitespace-only string or non-string value | Invalid configuration. Report validation failure; never reinterpret an invalid explicit value as legacy `null`. |

Web-generated profile configs must use absolute paths within the approved in-container mounts from P0-T05. `Config` validates the setting's type and value but does not decide whether a path is authorized, exists, or is writable. Mount authorization belongs to the profile layer; directory creation and filesystem checks belong to setup/import behavior.

## Implementation steps

1. Add `KEY_IMAGES_PATH` and a `None` legacy default. Include it in `make_default_config()` and `_apply_defaults()`.
2. Load legacy configs without `images_path` as valid and expose `None` through a new `get_images_path()` method. Preserve the existing values and behavior of `db_path` and `image_extensions`.
3. Validate an explicit `images_path` as a non-empty string. Preserve the existing `load_config()` boolean result, expose it as `load_successful`, and make `ensure_file()` refuse to continue from fallback defaults when an existing config is invalid.
4. Include `images_path` in config save/update and display methods. Saving a config may write `"images_path": null`; this must preserve legacy behavior. Do not rewrite an old config during load.
5. Add `--images-path` to the config creation CLI so an operator can set the root when creating a config. Omission retains legacy mode.
6. Add focused tests in `test/test_config.py`. Keep `CPigDb` and photo placement unchanged in this task.

## Acceptance criteria

- An old config with no `images_path` loads successfully and reports legacy mode.
- A default config writes `images_path: null`; saving and reloading preserves both null and an explicit path.
- Absolute and relative path values are preserved; relative-path semantics are documented as current-working-directory-relative.
- Empty, whitespace-only, and non-string explicit values fail validation and are not treated as legacy mode.
- Callers can distinguish invalid config from a valid legacy config through `load_config()` and `load_successful`; `ensure_file()` and current script callers do not proceed with defaults after an invalid existing config.
- Config loading does not create photo directories, move photos, or change existing CLI/database path behavior.

## Verification

Verified with `./.photo_tool_env/bin/python -m pytest test/test_config.py test/test_scripts.py test/test_system.py -q` (29 passed). Tests use temporary workspaces and verify legacy compatibility, invalid-config fail-closed behavior, and that config loading/creation does not create the photo root. Configured-photo-root integration with `CPigDb` remains in P1-T02.
