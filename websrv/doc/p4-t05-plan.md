# P4-T05 Implementation Plan — Batch Tag Updates

**Work-plan status:** Planned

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

_Not yet implemented._
