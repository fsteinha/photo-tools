# P4-T02 Implementation Plan — Collections Mutation Operations

**Work-plan status:** Done

**Requirements:** FR-011, FR-012, FR-013, NFR-008

**Dependencies:** P4-T01 (per-user collections storage, path/authorization rules, read-only listing). P4-T03 (atomic writes + file locking) remains separate; stale-reference reporting is P4-T04; tests of isolation/concurrency are P4-T06. This task wires the mutation commands against the P4-T01 storage model.

## Goal and scope

Extend the `photo-collections` CLI from the read-only P4-T01 skeleton to a small set of independent, independently executable CLI operations that mutate collection metadata in the dedicated persistent collections volume, partitioned by container-local UID and profile ID and owned by the unprivileged web-service account.

Scope for this task (one subcommand per operation):

- `list` — retain P4-T01 behavior unchanged.
- `create` — create a new collection with a generated, unique identifier; returns the created collection (`id`, `name`, `image_count` = 0).
- `rename` — change a collection's name (non-empty, trimmed, within length limits).
- `delete` — remove a collection from the file; never touches photos, database rows, or image bytes.
- `add-members` — add stable positive integer image IDs to a collection (deduplicated, kept ascending).
- `remove-members` — remove stable integer image IDs from a collection (missing IDs are not an error; nothing is silently re-added).

All operations reuse the P4-T01 `CollectionsStore` path resolution, authorization check, malformed-file fail-closed handling, and version-1 JSON envelope. Every operation re-reads and re-validates the file before mutating it. Mutations are plain (non-atomic) writes — atomic swap and locking are P4-T03; malformed-file rejection remains P4-T01/P4-T03 behavior (never repaired).

Out of scope for this task (explicitly assigned to later phases): atomic writes + file locking + malformed-file rejection semantics (P4-T03), stale image-reference reporting (P4-T04), batch tags (P4-T05), isolation/concurrency tests (P4-T06), the HTTP/web layer wiring of these operations (deferred to the web-layer phases), and any change to the on-disk file format (schema_version stays 1).

## CLI contract

Shared arguments per subcommand (`--collections-root`, `--profile-root`, `--uid`, `--profile-id`, `--output json|text`) exactly as in P4-T01. Each subcommand adds operation-specific arguments:

| Subcommand | Required args | Success data |
|---|---|---|
| `list` | — | `{collection_count, collections: [{id, name, image_count}]}` (unchanged) |
| `create` | `--name` | `{collection: {id, name, image_count: 0}}` |
| `rename` | `--id`, `--name` | `{collection: {id, name, image_count}}` |
| `delete` | `--id` | `{collection: {id, name, image_count}}` (the deleted entry, echoed for confirmation) |
| `add-members` | `--id`, `--image-id` (repeatable, >= 1) | `{collection: {id, name, image_count}}` |
| `remove-members` | `--id`, `--image-id` (repeatable, >= 1) | `{collection: {id, name, image_count}}` |

Text mode prints a short human-readable summary (one line for create/rename/delete; `name (N images)` for add/remove) rather than the JSON payload.

Stable error codes (version-1 envelope, exit 2/4 as in P4-T01):

- `INVALID_ARGUMENTS` (2) — bad operation arguments (missing name/id, non-integer/non-positive image IDs, oversized/empty name, repeat of already-present IDs in `add-members` is NOT an error — deduplication is expected).
- `COLLECTIONS_UNAUTHORIZED` (2) — UID/profile not authorized (reused from P4-T01, unchanged).
- `COLLECTIONS_NOT_FOUND` (4) — named collection does not exist (new for this task; distinct from authorization so callers can distinguish "no such collection" from "cannot use profile").
- `COLLECTIONS_FILE_INVALID` (4) — malformed/missing/out-of-root/symlink file (reused, unchanged).
- `COLLECTIONS_UNAVAILABLE` (4) — storage resolution/persistence failures (reused, unchanged).

Exit codes follow the shared CLI contract (`0` success; `2` handling-level errors, `4` data/storage errors).

## Storage and file behavior

- File layout, permissions (`0700` dirs, `0600` files), strict root containment, and the UID-per-directory partition remain exactly as in P4-T01.
- Mutations read-modify-write the single JSON file. The write is a plain `write_text` with `Path.chmod(0o600)` after creation (atomic swaps/locking deferred to P4-T03); the directory is created (`0700`) only when it does not exist — read-only operations still never create files.
- `create` generates a new collection ID as a UUIDv4 string (stable, unique, no filesystem coupling).
- `add-members` deduplicates and re-sorts `image_ids` ascending; `remove-members` drops the named IDs if present and leaves the collection otherwise byte-identical.
- `delete` removes the collection and leaves the file with the remaining entries (empty file list is valid); it never recreates the collection or touches unrelated data.
- Re-validation after mutation: the written file is re-read and validated in memory before the command returns success, so a corrupted write fails loudly instead of reporting success.
- Collections never store photo bytes, paths, or database configuration (unchanged).

## Implementation approach

1. Extend `CollectionsStore` in `src/websrv/collections.py` with mutation methods: `create_collection(name)`, `rename_collection(collection_id, name)`, `delete_collection(collection_id)`, `add_members(collection_id, image_ids)`, `remove_members(collection_id, image_ids)`. Shared internal helpers: `_read_and_validate()` (the P4-T01 read path lifted into a reusable method), `_write(document)` (plain write with restrictive mode), `_require_collection(document, collection_id)` (fail closed with `COLLECTIONS_NOT_FOUND`).
2. Extend `src/scripts/collections_tool.py` with the five new subcommands; keep the parser/error/output shape identical to P4-T01 (`_CollectionsArgumentParser`, `execute_json`/`execute_text`). Each subcommand's `_run` dispatches to the corresponding store method; unsupported operations still fail as `INVALID_ARGUMENTS`.
3. Keep the storage layer free of web/framework imports (NFR-008); all behavior stays script-invokable.
4. Add `test/test_collections_tool.py` additions covering: create (happy path + name validation errors), rename (happy path + missing collection + invalid name), delete (happy path + missing collection), add-members (happy, dedup, ascending re-sort, id-not-found), remove-members (happy, missing IDs ignored, id-not-found), re-validation after mutation (corrupt written file is not reported as success), and read-only side effects (no file created by failed/read ops).

## Security and compatibility rules

- Every operation re-authorizes UID/profile on every call (reuse the Phase 1/2 registry check); no implicit caching of authorization.
- Mutations never resolve image IDs to photo paths or bytes.
- Malformed files are never repaired or overwritten; mutation commands fail closed with `COLLECTIONS_FILE_INVALID`.
- Only `<collections-root>/<uid>/<profile-id>.json` is ever read or written; no other filesystem path is accepted or derived.
- Atomicity and locking are explicitly out of scope until P4-T03; document this so tests do not depend on them.
- Envelope stays version 1; no new envelope version.

## Acceptance criteria

- `photo-collections` performs list/create/rename/delete/add-members/remove-members as independent subcommands with stable JSON envelope and text output.
- Mutations persist to the per-UID/per-profile JSON file (existing P4-T01 format, 0600/0700) and produce a validated, re-readable file.
- UID/profile authorization is enforced on every operation; out-of-root or symlinked files fail closed; missing collections produce `COLLECTIONS_NOT_FOUND`, not silent re-creation.
- Delete/rename/add/remove never touch photo files, the SQLite database, or other collections.
- Tests run in throwaway `tmp_path` workspaces; full suite stays green.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_collections_tool.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented in `src/websrv/collections.py` (extended `CollectionsStore` with
mutation methods) and `src/scripts/collections_tool.py` (five new subcommands:
`create`, `rename`, `delete`, `add-members`, `remove-members`), plus 9 new tests
in `test/test_collections_tool.py`.

- All operations reuse the P4-T01 path resolution, authorization check, and
  fail-closed validation; every mutation re-reads and re-validates the file
  before mutating and re-reads the written file before returning success.
- `create` generates a UUIDv4 ID; `rename` validates name (1–200 chars);
  `add-members` dedupes and re-sorts strictly ascending; `remove-members`
  drops the named IDs (missing IDs are ignored); `delete` removes the entry
  and never touches photos, database rows, or other collections.
- New error code `COLLECTIONS_NOT_FOUND` (4) distinguishes a missing
  collection from authorization failures (2). Envelope stays version 1.
- Malformed files are never overwritten: mutation commands fail closed with
  `COLLECTIONS_FILE_INVALID` (4).
- Writes are plain (non-atomic) `write_text` with `0600` file / `0700`
  directory permissions — atomicity and locking remain P4-T03.

Verification evidence:

- `.photo_tool_env/bin/python -m pytest test/test_collections_tool.py -q` → 24 passed
- `./test/run.sh --skip-install` → 231 passed
