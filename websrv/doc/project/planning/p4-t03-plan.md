# P4-T03 Implementation Plan — Atomic Writes and Concurrency Protection

**Work-plan status:** Done

**Requirements:** FR-012, NFR-003, NFR-005, NFR-007

**Dependencies:** P4-T01 (per-user collections storage), P4-T02 (mutation commands). This task makes the storage layer safe under concurrent writers and corrupt-file conditions. Stale-reference reporting stays P4-T04; isolation/concurrency tests stay P4-T06.

## Goal and scope

Harden the P4-T02 mutation path so that:

- Every collection-file write is atomic: write to a temporary file in the same directory (`.collections-<tmp>.tmp`), fsync, `os.replace` onto the target, then chmod `0600`. No partial or torn file ever appears at the canonical path.
- Concurrent writers in the same process (and across processes) are serialized by an exclusive advisory lock (`fcntl.flock`, `.<uid>/<profile-id>.json.lock` alongside the data file, e.g. `.<profile-id>.json.lock`), held for the read-modify-write critical section. A stale/poisoned lock is cleaned up by the OS on process death.
- A malformed, unreadable, or out-of-root collection file is never silently overwritten or "repaired". Mutations fail closed with `COLLECTIONS_FILE_INVALID` (4); the error message and envelope code are surfaced to the caller, not replaced with an empty collection.
- Read-only operations (`list`) are lock-free (they only read); locking is only taken for mutation commands that write.

No changes to the file format (schema_version stays 1), the public CLI contract, or error-code assignment — only the write path internals and the lock primitive change.

Out of scope: stale-image reference detection (P4-T04), batch tag updates (P4-T05), dedicated isolation/concurrency tests (P4-T06 — this task adds the mechanism; P4-T06 tests it exhaustively).

## File behavior

- Lock file: `<collections-root>/<uid>/<profile-id>.json.lock` (confirmed approach: `fcntl.flock` LOCK_EX, chosen explicitly over other options) — created `0600` if absent; acquired via `fcntl.flock(LOCK_EX)` before reading or writing. Never committed, never user-visible.
- Temporary file: `<collections-root>/<uid>/.<profile-id>.json.tmp.<random>` — created `0600`, fsync'd, then atomically renamed to `<profile-id>.json` which is then `chmod 0600`. On failure the temp file is unlinked.
- On any OS/lock/validation failure, the command fails closed with `COLLECTIONS_UNAVAILABLE` (4) or `COLLECTIONS_FILE_INVALID` (4). The canonical file is never truncated; a failed write leaves the previous valid file untouched.

## CLI contract

Unchanged from P4-T02 — `list`, `create`, `rename`, `delete`, `add-members`, `remove-members` with the same flags and envelope. Internal error codes only; no new subcommands.

## Implementation approach

1. `src/websrv/collections.py`: add a `_write_lock()` context manager (mirrors `ProfileRegistry._write_lock`), a `_atomic_write_document(document)` helper (tempfile in the same directory + fsync + `os.replace` + chmod), and make `_write_document` use both.
2. Wrap every mutating operation in `_write_lock()` around the read-modify-write critical section. Re-validation after mutation stays (read-back of the written file).
3. No behavioral change to `list`. Keep the malformed-file fail-closed semantics from P4-T01/T02.

## Security and compatibility rules

- Lock file is created under the same UID-only directory, never outside the configured root.
- No path in the temp file ever escapes the target directory; no user-supplied paths.
- Envelope stays version 1; error codes unchanged.

## Acceptance criteria

- Mutation commands are serialized: a second concurrent writer waits rather than corrupting the file.
- No file at the canonical path is ever truncated or replaced with a partial/empty document by a failed write.
- A malformed collection file is never repaired or overwritten; the command fails closed.
- Reads remain lock-free and do not create lock or temp files.
- Tests run in throwaway workspaces.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_collections_tool.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented in `src/websrv/collections.py` plus 4 new tests in `test/test_collections_tool.py`.

- `_write_lock()` context manager: creates the UID-only directory (`0700`), opens
  `<profile-id>.json.lock` with `O_CREAT | O_RDWR | O_NOFOLLOW` (`0600`), acquires
  an exclusive `fcntl.flock` for the whole read-modify-write critical section,
  and always releases the lock and closes the descriptor in `finally`.
- `_atomic_write_document()`: writes to a temporary file in the same directory
  (`.<profile-id>.json.tmp.*`), `fchmod` `0600`, fsync, `os.replace` onto the
  canonical path, then `chmod 0600` / `chmod 0700` on the parent. On failure the
  temp file is unlinked and the caller fails closed with `COLLECTIONS_UNAVAILABLE`;
  the previous valid file is never truncated.
- Every mutating operation (`create`, `rename`, `delete`, `add-members`,
  `remove-members`) now wraps read-modify-write in `_write_lock()`; the written
  file is re-read and re-validated before success is returned.
- Read-only `list` stays lock-free and creates no files (no lock, no temp).
- Malformed files remain fail-closed: the canonical file is never repaired or
  overwritten.

Verification evidence:

- `.photo_tool_env/bin/python -m pytest test/test_collections_tool.py -q` → 28 passed
- `./test/run.sh --skip-install` → 235 passed

