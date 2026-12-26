# P5-T03 Implementation Plan — Export Policy: Names, Limits, Naming, Cleanup

**Work-plan status:** Done

**Requirements:** FR-015, NFR-004, NFR-009

**Dependencies:** P5-T01/P5-T02 (resolution and validated archive building). This task defines the archive and file-policy decisions that govern the export behavior, and enforces them in the tool.

## Goal and scope

Define and enforce:

- **Duplicate-name handling** — when two resolved images share a basename (different subdirectories), the entry names are made unique deterministically: first occurrence keeps the basename, later occurrences get `_2`, `_3`, … appended before the extension. Never silently overwrite an earlier entry.
- **Missing-file behavior** — a resolved image whose file is absent is captured per-image as `IMAGE_MISSING` (3) and never aborts the remaining images; it never aborts the archive. The archive contains only resolved files; missing files are reported in the envelope and text mode.
- **Maximum export size** — new `--max-size-bytes` flag with a default (`DEFAULT_MAX_EXPORT_BYTES = 2 GiB`). Total resolved bytes are checked **before** the archive is built; exceeding the limit fails with `EXPORT_SIZE_LIMIT` (4) and leaves no archive behind.
- **Archive naming** — `<profile-id>-<collection-id-or-subset>-<yyyymmddthhmmssZ>.zip` (UTC). If a file with the same name already exists in the export dir, suffix `.1`, `.2`, … (never overwrite an existing archive).
- **Cleanup / expiry policy** — partial archives and temp files are removed on failure. The canonical archive is never auto-deleted by the tool (callers own the export dir); no untracked temp archives are left behind after success. Stale non-canonical files (`.tmp`, `*.lock`) are never confused with the archive and never deleted by this task.

Out of scope: async job model (P5-T04), the dedicated regression suite (P5-T05).

## File layout

- `src/lib/export_archive.py` — duplicate-name resolution, size-limit check, archive-name generation, atomic build (shared with P5-T01/P5-T02).
- `src/scripts/export_tool.py` — wire the new `--max-size-bytes` flag and the policy enforcement; text output prints the created archive path and failure lines.
- `test/test_export_tool.py` — policy scenarios (extended).

## CLI contract

| Arg | Meaning |
|---|---|
| `--max-size-bytes` | Optional positive integer; default `2 GiB` (2_147_483_648 bytes). Over-limit → `EXPORT_SIZE_LIMIT` (4), no archive left. |

New error code: `EXPORT_SIZE_LIMIT` (4). Existing flags unchanged.

## Storage and file behavior

- The collection file is read-only; never modified.
- The database is read-only; never modified.
- Photo files are never modified.
- Export dir is created with mode `0700` (if absent); archive files are `0600`.
- On any failure that would leave a partial archive, the temp file is removed and no archive exists at the final name.

## Security and compatibility rules

- Deterministic naming and no-overwrite policy; the export dir is operator-configured, never guessed.
- Never delete or overwrite user-owned files in the export directory.
- Envelope stays version 1.

## Acceptance criteria

- Two images with the same basename produce unique, deterministic entry names in a single archive.
- Missing files are captured per-image and never abort the batch; the archive contains the resolvable files.
- The configured size limit is enforced before the archive is built; the error is explicit and leaves no archive behind.
- The archive name is deterministic, timestamped, and never collides with an existing file (suffixed as needed).
- A successful or failed run leaves no temp or partial archives at non-canonical names.
- Tests run in throwaway workspaces only.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_export_tool.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented in `src/scripts/export_tool.py` (`_deduplicate_entries`, `_archive_name`, `--max-size-bytes` flag wired in, `_plan_and_build` shared pipeline) and `src/lib/export_archive.py` (entry-name normalization + duplicate-name rejection unchanged).

- Duplicate names: deterministic `_2`, `_3`… suffixes appended before the extension, preserving the directory structure (`nested/photo_2.jpg`). Never silently overwrite.
- Missing files remain per-image `IMAGE_MISSING` (3), never abort the batch; the archive contains only resolved files.
- `--max-size-bytes` (default 2 GiB) is enforced **before** any bytes are written — over limit -> `EXPORT_SIZE_LIMIT` (4), no archive, no temp files.
- Archive naming: `<profile-id>-<collection-id-or-subset>-<yyyymmddthhmmssZ>.zip` (UTC); on collision, `.1`, `.2`, … suffixes — never overwrite an existing archive.
- Cleanup: temp files are removed on failure; the canonical archive is never auto-deleted (callers own the export dir).

Tests: `test/test_export_tool.py` — 3 new policy tests (deterministic duplicate-name suffix, size-limit pre-check, deterministic naming + no-overwrite across runs). Full suite: 280 passed via `./test/run.sh --skip-install`.

Deviations from plan: the duplicate-name suffix is applied to the full archive entry name (directory structure preserved) rather than the bare basename; this preserves the P5-T02 relative-path contract. The legacy-root fallback duplicate scenario is covered via a test that bypasses the UNIQUE constraint to exercise the logic.
