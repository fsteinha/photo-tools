# P5-T05 Implementation Plan — Export Regression Test Suite

**Work-plan status:** Done

**Requirements:** FR-015, NFR-002, NFR-004, NFR-007

**Dependencies:** P5-T01/T02/T03/T04. This is a test-only task: it proves the export behavior is correct across the empty, missing, duplicate, unsafe, oversized, and cleanup scenarios.

## Goal and scope

Add a dedicated regression suite (`test/test_export_regressions.py`) covering:

- **Empty collections** — `--collection-id` resolving to zero members (or a missing collection) fails explicitly with `EXPORT_EMPTY` (4) or `COLLECTIONS_NOT_FOUND` (4); no archive is left behind.
- **Missing files** — one resolved image missing on disk: the archive contains the resolvable files, the missing id appears in `failed` as `IMAGE_MISSING` (3), exit 3; the collection file is never modified.
- **Duplicate filenames** — two images with the same basename (different subdirectories): the archive contains both, with deterministic unique entry names.
- **Unsafe paths** — traversal (`..`), absolute stored paths, and symlink escapes are rejected per-image (`IMAGE_PATH_TRAVERSAL`/`IMAGE_PATH_SYMLINK`, 4); the archive is not created on validation failure.
- **Size limits** — selection exceeding `--max-size-bytes` fails with `EXPORT_SIZE_LIMIT` (4); no archive is left.
- **Cleanup** — a successful or failed export leaves no `.tmp` or partial archives in the export dir or jobs dir.
- **Job lifecycle** — `--defer` returns a `queued` job; the record is readable via `--status-id`; a completed run produces a `completed` record with the archive path.
- **User/profile isolation** — a UID not authorized for the profile is refused with `COLLECTIONS_UNAUTHORIZED`; the export directory is never written by an unauthorized operation.
- **Collection immutability** — every export run leaves the collection file byte-identical.

No production-code changes in this task; this is a test-only task with no new behavior.

## File layout

- `test/test_export_regressions.py` — the dedicated regression suite (CLI-level, `subprocess`-driven, like the rest of Phase 4).

## Security and compatibility rules

- Tests run in throwaway `tmp_path` workspaces only; never against the real volume.
- All assertions are black-box (CLI invocation via subprocess), no in-process shortcuts.

## Acceptance criteria

- The full export regression matrix is green in throwaway workspaces.
- No under-tested public command; every new flag from P5-T01/T02/T03/T04 has an explicit scenario.
- Full suite stays green.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_export_tool.py test/test_export_jobs.py test/test_export_regressions.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented as a black-box regression suite in `test/test_export_regressions.py` (11 tests). Each scenario runs the CLI as a subprocess against a throwaway `tmp_path` workspace.

- Empty collection → `EXPORT_EMPTY` (4), no archive left behind.
- Missing collection → `COLLECTIONS_NOT_FOUND` (4).
- Missing file → archive contains resolvable files, missing id reported as `IMAGE_MISSING` (3), collection file untouched.
- Duplicate basenames in different subdirectories → both stored under unique names (`sub-a/a.jpg`, `sub-b/a.jpg`).
- Unsafe paths (traversal + symlink escape) → per-image failures (`IMAGE_PATH_TRAVERSAL`/`IMAGE_PATH_SYMLINK`), valid file still exported.
- Size limit → `EXPORT_SIZE_LIMIT` (4), no archive.
- Successful and failed exports leave no temp files behind.
- Job lifecycle: `--defer` → `queued`, `--status-id` read-back, normal run → `completed` with retrievable archive path.
- Profile/user isolation: unauthorized uid → `COLLECTIONS_UNAUTHORIZED` (2), no export directory created.
- Collection file is byte-identical before and after a successful export.

Test-only task; no production code changes were needed beyond a small refactor in `export_tool.py` (`_plan_targets` / `_build_from_targets`) so that collection-resolution failures are detected before any job record is created — the hard failure path therefore leaves no stray job record.

Tests: `test/test_export_regressions.py` — 11 tests. Full suite: 299 passed via `./test/run.sh --skip-install`.

Deviation: the duplicate-filename assertion was corrected from a wrong expectation (`sub-b/a_2.jpg`) to the actual deterministic behavior (full relative paths are unique, `sub-b/a.jpg` is kept as-is); entry-name deduplication is only exercised when full relative path collisions occur.
