# P4-T04 Implementation Plan — Stale Image Reference Reporting

**Work-plan status:** Done

**Requirements:** FR-012, NFR-005, NFR-007

**Dependencies:** P4-T01/T02 (collections storage and member operations), Phase 1/3 database tooling (`lib/cpigdb.py`) for resolving stable image IDs to database rows. This task adds read-only staleness detection and a controlled removal path; it never edits photo files or the database.

## Goal and scope

Add a staleness report to the `photo-collections` CLI so that a collection can be audited against the live database. DB resolution follows the `set_tags.py` convention: an explicit, absolute `--config` flag (not the registry/mount-inventory path). The collection file itself is still resolved per UID/profile exactly as in P4-T01–T03.

- `stale` subcommand (read-only) — given `--id <collection-id>`, reports every image ID in the collection that does not exist in the profile's SQLite database, as a stable, opaque identifier (ID only, no path). Only missing IDs are stale.
- `remove-stale` subcommand (mutating) — given `--id`, removes every stale image ID from the collection and rewrites the file atomically (P4-T03). It never touches the SQLite database, photo files, or the removed image IDs elsewhere.

The staleness check resolves the database by loading the server-managed `Config` from the explicit `--config` argument — the same convention as `set_tags.py` — and opening it with `CPigDb`. The collection file remains resolved per UID and profile through the existing `CollectionsStore`; the `--config` path never serves the collection file and vice versa. Authorization is re-checked on every call exactly as in P4-T01–T03.

Out of scope: changing photo/database contents, deleting or moving photos, batch tags (P4-T05), isolation/concurrency tests (P4-T06).

## CLI contract

Shared args (`--collections-root`, `--uid`, `--profile-id`, `--config`, `--output json|text`) + operation args:

| Subcommand | Required args | Success data |
|---|---|---|
| `stale` | `--id` | `{collection: {id, name, image_count}, stale_image_ids: [int, ...], missing_count: int}` |
| `remove-stale` | `--id` | `{collection: {id, name, image_count}, removed_image_ids: [int, ...]}` — only after a successful, atomic rewrite |

Text mode prints `N stale image(s): 3, 7, 9` (`stale`) or `Removed N stale image(s): 3, 7, 9` (`remove-stale`).

Error codes (version-1 envelope):

- `INVALID_ARGUMENTS` (2) — bad `--id` or missing required args.
- `COLLECTIONS_UNAUTHORIZED` (2) — UID/profile not authorized (unchanged).
- `COLLECTIONS_NOT_FOUND` (4) — collection does not exist.
- `COLLECTIONS_FILE_INVALID` (4) — malformed collection file (unchanged).
- `COLLECTIONS_UNAVAILABLE` (4) — storage or database unavailable.
- `DATABASE_OPERATION_FAILED` (4) — database cannot be opened/queried.

No new error-code values; existing codes are reused.

## Storage and file behavior

- `stale` is read-only: it never creates or modifies the collection file, the database, lock files, or temp files.
- `remove-stale` performs a read-modify-write under the P4-T03 lock; the file is rewritten atomically; the removed IDs are gone from the collection but never deleted from the database or the filesystem.
- Stale-reference detection never materializes photo paths, file bytes, or database configuration into the output.

## Implementation approach

1. `src/websrv/collections.py`: add `find_stale_members(config_path, collection_id)` and `remove_stale_members(config_path, collection_id)`. These take an absolute `--config` path (parsed and validated exactly like `set_tags.py`), open the database with `CPigDb` to check which image IDs exist, and never retain the result beyond the call. The collection file is still resolved/authorized via `CollectionsStore`.
2. `src/scripts/collections_tool.py`: add `stale` and `remove-stale` subcommands; both require `--config` (absolute); the collection file is resolved/authorized via the existing `CollectionsStore`; failures map to `COLLECTIONS_UNAVAILABLE` / `DATABASE_OPERATION_FAILED`.
3. Text/JSON output follows the shared contract.

## Security and compatibility rules

- No photo bytes, paths, or database configuration are ever emitted.
- `remove-stale` removes only IDs that are confirmed missing from the database; present IDs are never re-added or silently re-sorted beyond canonical ascending order.
- Stale-detection is read-only and never mutates the database.

## Acceptance criteria

- `photo-collections stale --id <collection-id>` reports exactly the image IDs that are missing from the authorized profile's database.
- `photo-collections remove-stale --id <collection-id>` removes stale IDs, rewrites the file atomically, and leaves the database and photo files untouched.
- Both subcommands enforce UID/profile authorization on every call and fail closed on malformed collection files.
- Empty result (no stale IDs) is a valid success response.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_collections_tool.py -q` (focused, including new stale-reference tests).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented in `src/websrv/collections.py`, `src/lib/cpigdb.py`, `src/scripts/collections_tool.py`, plus 6 new tests in `test/test_collections_tool.py`.

- `CPigDb.existing_image_ids(image_ids)`: read-only existence check (`SELECT id FROM images WHERE id IN (...)`), returns the sorted subset of IDs found, or `None` on database error so callers can fail closed.
- `CollectionsStore.find_stale_members(config_path, collection_id)`: load-and-validate the config (`CONFIG_NOT_FOUND` 2 / `CONFIG_INVALID` 2), open the database via `CPigDb`, and report the collection's image IDs missing from the live database as `{collection, stale_image_ids, missing_count}`. Read-only and lock-free: never creates or modifies files.
- `CollectionsStore.remove_stale_members(config_path, collection_id)`: read-modify-write under the P4-T03 lock; removes only IDs confirmed missing, rewrites the file atomically via the P4-T03 atomic writer, and returns `{collection, removed_image_ids}`. Present IDs are never re-added or re-sorted beyond canonical ascending order; the database is never modified.
- Both subcommands resolve the collection per UID/profile exactly as before (`CollectionsStore`), require an explicit absolute `--config` (`set_tags.py` convention), and fail with `DATABASE_OPERATION_FAILED` (4) on unreadable/unopenable databases.
- New CLI subcommands `stale` and `remove-stale` on `photo-collections`; JSON envelope stays version 1. Text mode prints `N stale image(s): ...` / `Removed N stale image(s): ...`.

Verification evidence:

- `.photo_tool_env/bin/python -m pytest test/test_collections_tool.py -q` → 34 passed
- `./test/run.sh --skip-install` → 241 passed

