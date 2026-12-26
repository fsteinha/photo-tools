# P4-T06 Implementation Plan — Isolation, Concurrency, and Regression Tests

**Work-plan status:** Done

**Requirements:** FR-011, FR-012, FR-014, NFR-003, NFR-007

**Dependencies:** P4-T01/T02/T03/T04/T05. This task is test-only: it proves the storage, concurrency, stale-reference, and batch-tag behavior is correct across UID/profile boundaries.

## Goal and scope

Add a dedicated test suite for the collections and batch-tag tooling that covers:

- **User/profile isolation** — a UID cannot read or mutate another UID's collection file; a profile cannot be used by a UID not in its `allowed_uids`; cross-profile reads/writes are refused.
- **Concurrent-safe updates** — two processes/threads interleaved on the same collection file both succeed and leave a consistent file; a stale lock or temp file never corrupts the canonical path.
- **Duplicate members** — `add-members` with duplicate IDs never produces duplicate entries (deduped/sorted).
- **Missing images** — `stale` and `remove-stale` correctly identify IDs absent from the database; `remove-stale` removes exactly those IDs.
- **Collection deletion semantics** — deleting a collection leaves the file with the remaining entries, never touches the database or photo files, and never re-creates the collection.
- **Batch tag failures** — per-image failures are reported; the batch completes; partial success is visible; the collection file is never modified.

No production-code changes in this task; this is a test-only task with no new behavior.

## File layout

- `test/test_collections_tool.py` — extend with isolation, duplicate-member, delete-semantics, stale-image, and batch-failure scenarios (CLI behavior).
- `test/test_collections_concurrency.py` — dedicated concurrency scenarios: two threads/processes interleaved on the same collection file, both succeeding with a consistent, deduplicated, ascending result; no torn or partial write at the canonical path.

## Scenarios (concrete)

1. Two different UIDs (`1000`, `1001`) and two authorized profiles: each UID only sees its own file; the other is refused with `COLLECTIONS_UNAUTHORIZED`.
2. Same UID, different profiles: each profile's file is independent and not shared across profiles.
3. Concurrent `add-members` on the same collection from two threads (lives in `test/test_collections_concurrency.py`): the final file has the union of both sets, deduplicated and ascending, and never a torn/partial write at the canonical path.
4. `add-members` with duplicated IDs: deduplicates.
5. `stale`/`remove-stale` against a database with some missing IDs: reports/removes exactly the missing IDs, leaves the database untouched.
6. `delete` removes the collection and leaves the file with the remaining entries (empty list valid); the deleted entry is echoed in the response.
7. Batch tag failures: one image missing, one present: success for the present one, failure captured for the missing one, batch completes.

## Security and compatibility rules

- Tests run in throwaway `tmp_path` workspaces; never against the real volume.
- All assertions are black-box (CLI invocation via subprocess) as in the existing suite; no in-process shortcuts.

## Acceptance criteria

- The full P4 test matrix is green in a throwaway workspace.
- No behavior is under-tested; every new public command from P4-T03/T04/T05 has an explicit isolation/failure test.
- Full suite stays green.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_collections_tool.py test/test_collections_concurrency.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Test-only task; no production-code changes. New coverage:

- `test/test_collections_concurrency.py` (2 tests): two threads interleaved on the same collection file leave the union of both sets, deduplicated and ascending, with no torn/partial write; a stale/garbage lock file plus stray temp files never corrupt the canonical path.
- `test/test_collections_tool.py` (+5 tests): cross-UID and cross-profile isolation (COLLECTIONS_UNAUTHORIZED); same-UID different-profile independence; duplicate-member dedup in add-members; delete leaves remaining entries (then empty list) and never touches the file elsewhere; batch tag failures capture the missing image, report the present one, complete, and leave the collection file byte-identical.

Verification evidence:

- `.photo_tool_env/bin/python -m pytest test/test_collections_tool.py test/test_collections_concurrency.py -q` → 41 passed
- `./test/run.sh --skip-install` → 259 passed

