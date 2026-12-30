# P4-T05 Implementation Plan — Batch Tag Updates

**Work-plan status:** Done

**Requirements:** FR-008, FR-014, NFR-008

**Dependencies:** Phase 3 (`set_tags.py`, `CPigDb.set_tags`), P4-T02/T03 (stable image IDs, atomic writes). This task adds a single-operation batch tag update; it reuses the existing tag-setting path, not a parallel implementation.

## Goal and scope

Extend `src/scripts/set_tags.py` with a batch mode so that a set of stable image IDs can be tagged in one operation:

- `--id` becomes repeatable (`action='append'`): `--id 12 --id 19 --id 20` sets tags on each listed image in one operation.
- A collection-derived ID list is supported via `--collection-id` together with `--collections-root`, `--uid`, and `--profile-id` (the same per-UID/per-profile resolution as the P4-T01 `photo-collections` CLI). When `--collection-id` is used, the collection file is read-only and never modified. `--id` and `--collection-id` are mutually exclusive.
- Partial failure is reported per-image: each image is attempted; a per-image failure (missing row, DB error) is captured in the result, not fatal to the rest of the batch.
- Successful updates go through the existing `CPigDb.set_tags` path; the collection file is never modified by this task.

Out of scope: GUI/control-bar wiring (web layer, later phases), tag auto-completion, changing photo files, deleting or moving images, the `photo-collections` `stale`/`remove-stale` subcommands (P4-T04).

## CLI contract

Shared args (`--config`, `--output json|text`, plus `--collections-root`, `--uid`, `--profile-id` only when `--collection-id` is used) plus:

| Arg | Meaning |
|---|---|
| `--id` (repeatable) | Explicit stable image ID list (at least one required when `--collection-id` is not used) |
| `--collection-id` | Read the member IDs from an authorized collection; mutually exclusive with `--id` |
| `--tags` | Comma-separated tags (required, non-empty) |

Success data:

```json
{
  "updated": [12, 19],
  "failed": [{"id": 20, "error": "IMAGE_NOT_FOUND", "message": "..."}],
  "updated_count": 2,
  "failed_count": 1
}
```

Text mode prints `Updated N image(s): 12, 19` and then one line per failure: `Failed 20: <message>`.

Error codes:

- `INVALID_ARGUMENTS` (2) — missing `--tags`, empty tag list, both `--collection-id` and `--id` supplied, or non-positive/non-integer image IDs.
- `COLLECTIONS_UNAUTHORIZED` (2) — UID/profile not authorized when `--collection-id` is used.
- `COLLECTIONS_NOT_FOUND` (4) — `--collection-id` does not exist.
- `DATABASE_OPERATION_FAILED` (4) — database could not be opened.
- `IMAGE_NOT_FOUND` (3) — per-image failure (a missing image ID).

Exit codes: `0` when all images updated; `3` when the batch produced any per-image failures (partial success); `2`/`4` for contract errors.

## Storage and file behavior

- The collection file is read-only for `--collection-id` (never modified).
- The database is only read and written via the existing `CPigDb.set_tags` operation; no new database schema or table.

## Implementation approach

1. Extend `src/scripts/set_tags.py` with a batch mode: make `--id` repeatable (`action='append'`) and add `--collection-id`. Prefer reusing the single-image `set_tags` path (`src/lib/cpigdb.py`) rather than duplicating the tagging logic. Collection-derived IDs are read-only via `CollectionsStore`; the collection file is never modified.
2. Resolve the database by loading the explicit `--config` argument (the same convention as the existing `set_tags.py`); never resolve or guess a config path from the registry/mount inventory.
3. Per-image failures are captured in the result, not raised; the batch completes.

## Security and compatibility rules

- Every call re-authorizes UID/profile; no implicit caching.
- Only stable integer image IDs are accepted; never photo paths or file bytes.
- Envelope stays version 1.

## Acceptance criteria

- The extended `photo-set-tags` batch mode sets tags on the named images in one operation.
- `--collection-id` expands to the collection's members; `--id` supplies an explicit list; both are rejected together.
- Per-image failures are reported and never abort the remaining images; the envelope distinguishes updated vs failed.
- The collection file is never modified by this task.
- Tests run in throwaway workspaces.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_collections_tool.py test/test_collections_concurrency.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented in `src/scripts/set_tags.py`, `src/lib/cli_output.py`, plus 11 new tests in `test/test_set_tags_batch.py`.

- `--id` is now repeatable (`action='append'`); `--id 12 --id 19 --id 20` tags each listed image in one operation. A single `--id` keeps the legacy `{"updated": true}` envelope and single-image text output.
- New `--collection-id` mode: expands to the collection's member IDs read-only via `CollectionsStore` (`_read_validated_document` + `_require_collection`); the collection file is never modified. `--collection-id` is mutually exclusive with `--id` and `--name`, requires `--uid` and `--profile-id` (validated in the argument parser so the JSON error envelope is emitted before the JSON operation starts).
- Success data (batch mode): `{updated: [ids], failed: [{id, error, message}], updated_count, failed_count}`. Text mode prints `Updated N image(s): ...` and one `Failed <id>: <message>` line per failure; exit 3 on any per-image failure, exit 0 on full success.
- Partial failure is carried via a new `PartialSuccess` marker in `lib/cli_output.py` (`execute_json` writes the version-1 envelope with `ok: true` and the payload as `data`, then returns the marker's exit code, 3 by default). Per-image failures (`IMAGE_NOT_FOUND`) never abort remaining images; every image is attempted.
- Collection-side errors reuse the Phase 4 error codes: `COLLECTIONS_UNAUTHORIZED` (2) for unauthorized/missing UID-profile, `COLLECTIONS_NOT_FOUND` (4) for a missing collection, `COLLECTIONS_UNAVAILABLE` (4)/`COLLECTIONS_FILE_INVALID` (4) for storage problems, `CONFIG_NOT_FOUND`/`CONFIG_INVALID` (2) for the config, `DATABASE_OPERATION_FAILED` (4) for database open failure.
- Envelope stays version 1.

Verification evidence:

- `.photo_tool_env/bin/python -m pytest test/test_set_tags_batch.py -q` → 11 passed
- `.photo_tool_env/bin/python -m pytest test/test_cli_output.py test/test_system.py test/test_search_tags.py -q` → 31 passed (legacy behavior preserved)
- `./test/run.sh --skip-install` → 252 passed

