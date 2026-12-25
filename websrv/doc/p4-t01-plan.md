# P4-T01 Implementation Plan — Per-User Collections Storage Tool

**Work-plan status:** Done

**Requirements:** FR-003, FR-011, FR-012, NFR-003, NFR-007, NFR-008

**Dependencies:** P0-T06 (collection storage and ownership decision), P1-T04 (JSON CLI contract), P2-T01/P3-T01 (stable image IDs in paginated results), Phase 1 profile infrastructure (`profile_registry.py`, `profile_tool.py`) for authorized profile resolution. Atomic writes, concurrency protection, and malformed-file rejection are P4-T03; list/create/rename/delete/add/remove commands are P4-T02; stale-reference reporting is P4-T04. This task delivers the storage model and the tool skeleton only.

## Goal and scope

Implement a collections tool (`src/websrv/collections.py` plus a `photo-collections` CLI) that stores per-user, per-profile collection metadata and stable image IDs outside SQLite in the dedicated persistent collections volume, partitioned by container-local UID and profile ID and owned by the unprivileged web-service account.

Scope for this task:

- Resolve the collection file path from the authenticated container-local UID and an authorized profile ID: `<collections-root>/<uid>/<profile-id>.json`. Never accept a UID or filesystem path from the caller.
- Define the versioned collection-file format: collection identifiers, names, and stable integer image IDs only — no photo bytes, arbitrary host paths, or database configuration.
- Implement a read-only listing path so the tool is demonstrably wired end-to-end before mutations land in P4-T02.
- Enforce restrictive filesystem permissions (`0700` directories, `0600` files), UID/ownership and profile-authorization checks on every operation, and the P0-T06 ownership model.
- Return machine-readable results in the shared JSON CLI envelope (version 1), with text mode for compatibility.

Out of scope for this task (explicitly assigned to later phases): atomic writes and file locking (P4-T03), malformed-file rejection semantics (P4-T03), the create/rename/delete/add-member/remove-member CLI operations (P4-T02), stale image-reference reporting (P4-T04), batch tags (P4-T05).

## File format

```json
{
  "schema_version": 1,
  "uid": 1000,
  "profile_id": "home-library",
  "collections": [
    {"id": "collection-uuid-or-slug", "name": "Favorites", "image_ids": [12, 19]}
  ]
}
```

- Top-level `schema_version` is required and must equal 1.
- `uid` and `profile_id` must match the resolved identity on read; mismatch is a hard error, not a silent rewrite.
- `collections` is a list; each entry has a unique non-empty `id`, a non-empty trimmed `name`, and a list of positive integer `image_ids` (deduplicated, ascending). No other fields may be persisted.
- Files are validated on load; unknown/malformed content raises a domain error rather than being repaired or silently replaced.

## Path and ownership resolution

- `--collections-root` (default `/var/lib/photo-tools/collections`) is the only operator-configured location.
- The UID is resolved from the authenticated container-local account (never from a browser request or CLI flag); the profile ID is resolved from the profile registry and must be authorized for that UID (reuse the profile authorization check from Phase 1/2).
- On every read, verify the resolved file's parent path is within the collections root, the file is a regular (non-symlink) file, and directory/file permissions are restrictive; otherwise fail closed.
- No default creation of empty collections on read; absence of a file yields an empty result, not a file-creation side effect.

## Read-only CLI contract (this task)

`photo-collections --config <profile-config> --output json|text` reads the resolved collection file and returns:

```json
{"schema_version": 1, "ok": true, "data": {"collection_count": 1, "collections": [{"id": "...", "name": "Favorites", "image_count": 2}]}}
```

- Exit codes follow the shared CLI contract (`0` success; handled errors in the stable JSON envelope with `--output json`).
- Errors: unauthorized profile (`COLLECTIONS_UNAUTHORIZED`, 2), missing/malformed file (`COLLECTIONS_FILE_INVALID`, 4), resolution failures (`COLLECTIONS_UNAVAILABLE`, 4).

## Implementation approach

1. Add `src/websrv/collections.py` with a `CollectionsStore` class: path resolution, file loading/validation, and in-memory listing. Keep it sidecar-free and free of filesystem path resolution beyond the configured root.
2. Add `src/scripts/collections_tool.py` with a `list` subcommand (default) and the shared CLI argument/error pattern from `profile_tool.py` and other tools. Mutations are stubbed (`NotImplementedError`/`INVALID_ARGUMENTS`) so the parser shape stabilizes for P4-T02.
3. Reuse the profile registry/authorization helpers from Phase 1/2 for UID/profile checks; do not invent a parallel authorization model.
4. Add `tests/test_collections_tool.py` covering the storage layer and CLI in `tmp_path` workspaces only; do not touch the real collections volume.

## Security and compatibility rules

- Never accept a UID, filesystem path, or profile identifier beyond the explicit `--collections-root` and profile identity from the caller.
- Collections contain only stable integer image IDs; never resolve them to photo paths or bytes in this task.
- Reject malformed, symlinked, or out-of-root paths with a stable error code; never silently replace a bad file.
- Preserve the version-1 JSON envelope shape; do not introduce a new envelope version.
- Text mode remains available for interactive use and prints a simple list, not the full JSON payload.
- No writes are performed by this task's read path (atomic write and locking remain P4-T03).

## Acceptance criteria

- `photo-collections` reads the per-UID/per-profile JSON file and reports collection identifiers, names, and image IDs/counts with stable ordering, in both JSON and text mode.
- The resolved path is strictly within the configured collections root; UID/profile mismatch and unauthorized profiles fail closed with stable error codes.
- Files with unknown schema versions, missing required fields, duplicate IDs, non-integer or non-positive `image_ids`, or extra fields are rejected, not repaired.
- Permissions are `0700`/`0600`; no defaults or files are created on a read operation.
- Tests run in throwaway `tmp_path` workspaces and the full suite stays green.

## Verification

- `./test/run.sh --skip-install` must pass.
- Focused: `.photo_tool_env/bin/python -m pytest test/test_collections_tool.py -q` (and profile/registry tests).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented in `src/websrv/collections.py` (`CollectionsStore`) and
`src/scripts/collections_tool.py` (`photo-collections` CLI) plus
`test/test_collections_tool.py`.

- Read-only `list` subcommand; other operations are not wired beyond the parser
  shape (stubbed as `INVALID_ARGUMENTS`) for P4-T02.
- Path resolution: `<collections-root>/<uid>/<profile-id>.json`, validated to be
  strictly within the configured root (symlink-escape and out-of-root resolves
  are rejected).
- File validation: `schema_version` 1 only; `uid`/`profile_id` must match; unique
  non-empty collection IDs; non-empty trimmed names (<= 200 chars, IDs <= 128);
  strictly ascending positive-integer `image_ids`; exact top-level and per-entry
  field sets; regular non-symlink file; restrictive permissions (`0600` file,
  `0700` directory). Malformed files fail closed with `COLLECTIONS_FILE_INVALID`.
- Authorization: UID and profile ID come from the caller (never from browser or
  filesystem); profile must exist and be authorized for the UID via
  `ProfileRegistry.get_accessible` (Phase 1/2). Malformed profile ID ->
  `INVALID_ARGUMENTS` (2); unknown/unauthorized -> `COLLECTIONS_UNAUTHORIZED` (2);
  missing registry/directory -> `COLLECTIONS_UNAVAILABLE` (4).
- No writes or defaults are performed on read; missing file yields an empty
  result without creating anything.
- 15 focused tests in `test/test_collections_tool.py` pass; full suite stays green.

Verification evidence:

- `.photo_tool_env/bin/python -m pytest test/test_collections_tool.py -q` → 15 passed
- `./test/run.sh --skip-install` → 222 passed
