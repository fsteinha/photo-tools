# P5-T01 Implementation Plan — Export Job Resolution and Archive Preparation

**Work-plan status:** Done

**Requirements:** FR-015, NFR-005, NFR-007, NFR-009

**Dependencies:** Phase 4 (collections storage via `src/websrv/collections.py`, stable image IDs), Phase 2/3 (`CPigDb` read paths, `--config` convention, JSON CLI envelope, profile registry). This task adds the `photo-export` CLI skeleton: resolve an authorized collection or explicit image selection, resolve each image to a path under the configured photo root, and prepare a zip archive in a controlled export directory. Duplicate-name handling, size limits, symlink/traversal hardening, and the async job model are later tasks.

## Goal and scope

Add `src/scripts/export_tool.py` (`photo-export`) plus `src/lib/export_archive.py` (archive building, kept inside the tool's import path, free of filesystem-root logic beyond the configured photo root) so that a resolved collection or explicit image subset produces an archive:

- `--collection-id` resolves the collection's member IDs read-only via `CollectionsStore` (never modifies the collection file).
- `--id` (repeatable) supplies an explicit subset; when combined with `--collection-id`, every `--id` must be a member of the collection (non-member → `INVALID_ARGUMENTS`).
- Either `--collection-id` or `--id` must be supplied.
- Each resolved image id is read from the database (`CPigDb`) and resolved against the configured `images_path` (the same legacy root fallback as the existing tools).
- Per-image failures (missing DB row, missing file) are captured per-image and never abort the batch — every image is attempted.
- A zip archive is created **atomically** in the controlled `--export-dir` (temp file in the same directory, fsync, `os.replace`); the archive is never left partially written at a final name.
- Text mode and the version-1 JSON envelope are preserved.

Out of scope (later tasks): traversal/symlink hardening beyond basic resolution (P5-T02), duplicate-name handling, size limits, archive naming, and cleanup policy (P5-T03), the asynchronous job model (P5-T04), and the dedicated regression test suite (P5-T05).

## File layout

- `src/lib/export_archive.py` — `build_archive(export_dir, entry_paths, entry_names, dest_name) -> Path` and path-resolution helpers; shared with P5-T02/T03.
- `src/scripts/export_tool.py` — `photo-export` CLI: argument parsing, UID/profile authorization, collection resolution, DB resolution, archive build, result envelope.
- `test/test_export_tool.py` — focused tests (throwaway `tmp_path` workspaces only).

## CLI contract

| Arg | Meaning |
|---|---|
| `--config` | Absolute path to the tool config (required, required) |
| `--export-dir` | Absolute path to the controlled export directory (required; must exist or be creatable; permissions 0700 enforced on creation) |
| `--collection-id` | Read-only collection resolution (requires `--uid` and `--profile-id`) |
| `--id` (repeatable) | Explicit stable image ID list; with `--collection-id`, must be collection members |
| `--collections-root`, `--profile-root`, `--uid`, `--profile-id` | Same per-UID/per-profile resolution as Phase 4 (required when `--collection-id` is used) |
| `--max-size-bytes` | Reserved for P5-T03 (accepted, not enforced yet) |
| `--output` | `text` (default) or `json` |

Success data:

```json
{"archive_path": "...", "entries_count": 2, "size_bytes": 1234, "failed_count": 1,
 "failed": [{"id": 5, "error": "IMAGE_NOT_FOUND", "message": "..."}], "status": "completed"}
```

Text mode prints `Archive created: <path> (<entries_count> files, <size_bytes> bytes)` and one `Failed <id>: <message>` line per per-image failure.

Error codes: `INVALID_ARGUMENTS` (2), `COLLECTIONS_UNAUTHORIZED` (2), `COLLECTIONS_NOT_FOUND` (4), `CONFIG_NOT_FOUND`/`CONFIG_INVALID` (2), `DATABASE_OPERATION_FAILED` (4), `IMAGE_NOT_FOUND` (3, per-image), `IMAGE_MISSING` (3, per-image, file absent on disk). Exit codes: `0` fully resolved; `3` partial success; `2`/`4` for contract errors. (New code `IMAGE_MISSING` — 3, per-image.)

## Storage and file behavior

- The collection file is read-only for this task; never modified.
- The database is only read (via the existing `CPigDb` path); no schema or table changes.
- The photo file is never modified or moved.
- The archive lives in `--export-dir`; no file outside it is written except the journal/log.
- If zero entries resolve, no archive is left behind (a partial temp file is removed) and the operation fails with `EXPORT_EMPTY` (4).

## Security and compatibility rules

- Authorize UID/profile on every operation; no implicit caching.
- Only stable integer image IDs are accepted; never accept arbitrary host paths or photo bytes from the caller.
- The archive never embeds absolute paths — entry names are always normalized relative posix paths within the photo root (P5-T02 hardens this).
- Envelope stays version 1.

## Acceptance criteria

- `photo-export` resolves a collection or explicit subset to paths, builds a zip archive in the controlled export directory, and reports per-image failures in the envelope.
- The collection file is never modified; the photo files are never modified.
- Per-image failures never abort the remaining images; partial success is reported and exit 3 is returned.
- An archive that would contain zero entries is not left at a final name.
- Tests run in throwaway workspaces only.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_export_tool.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented in `src/lib/export_archive.py` (`build_archive`: atomic temp-file + fsync + `os.replace`, never leaves partial archives) and `src/scripts/export_tool.py` (`photo-export`).

- `--collection-id` resolves members via `CollectionsStore` (read-only, never modifies the collection file); `--id` repeatable; combined, every `--id` must be a collection member (non-member -> `INVALID_ARGUMENTS`, exit 2).
- Either `--collection-id` or `--id` is required; unique `--id` values enforced.
- Per-image resolution via new `CPigDb.get_image_stored_path()` and `resolve_image_path()`; missing rows -> `IMAGE_NOT_FOUND` (3), missing files -> `IMAGE_MISSING` (3), both per-image and never aborting the batch.
- `--max-size-bytes` is accepted but intentionally not enforced (reserved for P5-T03).
- Empty selection or zero resolvable entries -> `EXPORT_EMPTY` (4), no archive left behind.
- Text mode prints `Archive created: <path> (<entries_count> files, <size_bytes> bytes)` and one `Failed <id>: <message>` line per failure.

Tests: `test/test_export_tool.py` — 11 tests (explicit ids, collection expansion, subset, non-member rejection, partial failure exit 3, missing file, empty collection, auth flags, unauthorized UID, relative posix entries, text mode). Full suite: 270 passed via `./test/run.sh --skip-install`.

Deviations from plan: `--max-size-bytes` is not wired up yet (still reserved for P5-T03); `resolve_image_path` returns the first existing candidate path (images_path first, then legacy root) rather than symlink-hardened resolution (P5-T02).
