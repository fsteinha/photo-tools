# P5-T02 Implementation Plan — Path Validation and Unsafe Archive Rejection

**Work-plan status:** Done

**Requirements:** FR-015, NFR-002, NFR-004

**Dependencies:** P5-T01 (export resolution, archive building). This task hardens path handling: every resolved path is validated against the configured photo root, traversal and symlink escapes are rejected, and unsafe archive entries are rejected before any bytes are written.

## Goal and scope

Make path resolution fail closed:

- Every resolved image path is `resolve()`d (symlinks expanded) and must be a regular file **strictly within** the resolved photo root (`images_path` from the config; legacy root fallback identical to `CPigDb`).
- Traversal: stored paths containing `..`, absolute paths, or any normalized path that escapes the root are rejected (`IMAGE_PATH_TRAVERSAL`, 4).
- Symlink escapes: a stored path that resolves outside the root (e.g. symlink to `/etc/passwd`) is rejected (`IMAGE_PATH_SYMLINK`, 4).
- Absolute staged paths, `..` segments, or any entry name that would escape the archive are rejected (`EXPORT_PATH_UNSAFE`, 4).
- Archives never contain: absolute paths, `..` segments, symlinks at the canonical archive path, or non-regular entries. Archive entries are always normalized relative posix paths under the root.
- Validation happens **before** any archive byte is written; a rejected path aborts the archive build with the existing explicit error, and no partial archive is left behind.
- TOCTOU honesty: validation uses `Path.resolve()` + `is_file()` at resolve time and the file is opened immediately; atomic archive creation (P5-T01) means a mid-build swap cannot produce a final archive — a concurrent swap is treated as a new resolve, never a silent pass.

Out of scope: duplicate-name handling, size limits, archive naming, and cleanup/expiry policy (P5-T03); async job handling (P5-T04); the dedicated regression suite (P5-T05).

## File layout

- `src/lib/export_archive.py` — `_safe_resolve_image_path(root, stored_path) -> Path` (resolve + root-containment + regular-file checks), extended with the traversal/symlink rejections.
- `src/scripts/export_tool.py` — apply the hardened validation in the resolution loop; reject with a stable code, capturing the per-image failure (never a partial archive).
- `test/test_export_tool.py` — unsafe-path scenarios (extended).

## CLI contract

No new flags in this task; the existing `--config`, `--export-dir`, `--collection-id`, `--id`, `--output`, and authorization flags are unchanged.

Error codes added: `IMAGE_PATH_TRAVERSAL` (4), `IMAGE_PATH_SYMLINK` (4), `EXPORT_PATH_UNSAFE` (4). Per-image failure capture: unsafe paths are captured in the per-image `failed` list (consistent with P4-T05 and P5-T01), never fatal to the batch.

## Storage and file behavior

- Photo files are never modified, moved, or deleted.
- The archive is never left at a final name if entry validation fails; the temp archive is removed.

## Security and compatibility rules

- Container-local photo root only; never trust a stored path without resolving and re-checking containment.
- Every symlink is followed by `resolve()` and re-checked; no symlink at the canonical archive path or in the export directory.
- Error codes are stable and never leak host filesystem structure (no absolute paths in the error message).

## Acceptance criteria

- A stored path with `..`, an absolute path, a symlink escape, or a non-regular target is rejected; the rejection is explicit and per-image.
- The archive never contains absolute paths or `..` segments; no symlinks are included.
- Validation happens before archive creation; no partial archive is left on failure.
- Photo files are never modified.
- Tests run in throwaway workspaces only.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_export_tool.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented in `src/lib/export_archive.py` (`safe_resolve_image_path`, `_normalize_relative_name`, `build_archive` with entry-name and absolute-path validation, duplicate entry-name rejection) and `src/scripts/export_tool.py` (per-image resolution loop using `safe_resolve_image_path` with `[images_path, legacy_root]` roots; per-image failures carry `IMAGE_PATH_TRAVERSAL`, `IMAGE_PATH_SYMLINK`, `EXPORT_PATH_UNSAFE`, or `IMAGE_MISSING`, never aborting the batch).

- Lexical check rejects absolute or `..`-containing stored paths (`IMAGE_PATH_TRAVERSAL`).
- `Path.resolve()` + `is_relative_to` rejection of symlink escapes (`IMAGE_PATH_SYMLINK`); non-regular targets rejected (`EXPORT_PATH_UNSAFE`); missing targets fall back to `IMAGE_MISSING` (3, per-image).
- Archive entry names come from the resolved path relative to the matched root (always normalized relative posix paths); absolute entry names and `..` segments are rejected before any bytes are written.
- `build_archive` validates entries before writing: entry names normalized/deduplicated, sources must be absolute regular files; temp-file + fsync + `os.replace` atomicity unchanged.

Tests: `test/test_export_tool.py` — 7 new unsafe-path scenarios (traversal, absolute path, symlink escape, non-regular target, mixed-batch per-image capture, partial archive hygiene). Full suite: 277 passed via `./test/run.sh --skip-install`.

Deviations from plan: none.
