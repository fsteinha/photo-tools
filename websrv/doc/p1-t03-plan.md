# P1-T03 Implementation Plan — Photo-Root Compatibility Tests

**Work-plan status:** Done

**Requirements:** FR-006, FR-016, NFR-006

**Dependencies:** P1-T01 and P1-T02 are complete.

**Scope:** Complete a focused compatibility regression matrix for legacy and separate photo roots. Reuse coverage added in P1-T01 and P1-T02; add only missing end-to-end coverage rather than duplicating their unit tests.

## Test matrix

| Scenario | Expected behavior | Coverage location |
|---|---|---|
| Legacy config omits `images_path` | Existing database-parent photo placement and path resolution remain unchanged | Extend a CLI/system regression case |
| Legacy config sets `images_path: null` | Same behavior as an omitted key | Parameterize the legacy CLI/system case |
| New config points to a missing SQLite file in an existing parent directory and a missing photo root | `create_db.py` creates the database file; `add_image.py` creates the photo root during import; search and consistency checks resolve photos there | Add one combined system test in `test/test_system.py` |
| Existing database rows still point to files beside the database while a separate root is configured | Root-first lookup falls back to the legacy location without moving files | Retain and include the P1-T02 unit regression in `test/test_db.py` |

The test fixtures must use temporary workspaces and assert that input photos remain unchanged, imported copies are not placed beside the database in separate-root mode, and SQLite paths remain relative.

## Implementation steps

1. Review the P1-T01 and P1-T02 tests and map them to the scenarios above; keep focused unit coverage in `test/test_config.py` and `test/test_db.py`.
2. Update or parameterize the CLI/system tests for both legacy config representations.
3. Add a combined CLI system test covering database creation, photo import, search, and consistency checking with both the database file and photo root initially absent.
4. Run the full project test runner in its existing virtual environment and resolve any regression or test-isolation issues.

## Acceptance criteria

- Both legacy config forms preserve database-parent photo placement.
- A new database file and separate photo root are created and used successfully when their parent directories already exist.
- The integrated CLI flow finds imported photos through the configured root and the consistency check passes.
- Existing legacy files remain discoverable through the P1-T02 fallback and are not moved.
- Every test uses temporary paths; no test reads, writes, or deletes real photo-library data.
- The full test runner passes before this task is marked Done.

## Verification

Verified with `./test/run.sh --skip-install` using the project's existing test virtual environment: 10 system tests and 67 unit/regression tests passed. The run completed without warnings. The tests use throwaway `tmp_path` workspaces; the DB parent-directory behavior remains outside this task.

## Out of scope

- Creating missing parent directories for the configured database file. Tests cover a missing database file only when its parent directory already exists.
- Photo-root implementation behavior already covered by P1-T01 and P1-T02, except where needed for the combined system regression.
- Moving existing files, rewriting database paths, or changing the database schema.
