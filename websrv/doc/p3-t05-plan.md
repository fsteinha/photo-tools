# P3-T05 Implementation Plan — Stable Image IDs Across Search and Actions

**Work-plan status:** Planned

**Requirements:** FR-010, FR-011, NFR-004, NFR-007

**Dependencies:** P3-T01 and P3-T04 already return stable integer database IDs in paginated image results. P1-T04 defines the existing version-1 JSON tool envelope and text-mode compatibility. P4-T01 will persist selected IDs in per-profile collections; P4-T05 will apply tags to selected IDs; P5-T01 will resolve selected IDs for export. This task makes the search and tag-operation tool boundary consistently ID-based without implementing those later features.

## Goal and scope

Use the image row's stable integer `images.id` as the identifier passed from browser-facing workflows to subsequent tool operations. Machine-readable search results must provide IDs rather than filesystem paths, and machine-readable tag mutations must require an ID rather than a name or path-like value.

An image ID is stable only within its configured database. The web layer must pair it with the authorized profile/database context on every operation; an ID is not a global identifier and must never be used to select a profile or bypass authorization.

Keep human-oriented CLI behavior compatible where practical: text-mode search may continue printing resolved paths, and text-mode `set_tags.py --name` may remain available for existing interactive callers. Do not accept client-supplied photo paths as image identifiers.

## Implementation result

Added a read-only `search_image_ids(...)` query that preserves exact-date, date-range, and AND-tag filters while returning IDs in ascending order without selecting or resolving photo paths. Search JSON now returns `{"ids": [...], "count": n}` in envelope version 2; the shared CLI output and parser helpers accept an explicit envelope version while defaulting all other tools to version 1. Text search remains path-oriented.

JSON-mode `set_tags.py` now requires `--id` and rejects `--name`. The database update for integer identifiers targets `images.id` directly with a bound parameter; text-mode name lookup remains compatible. Listing and tree response contracts are unchanged.

## Search JSON contract

`search_images.py` currently returns absolute paths in its version-1 JSON payload. Replace that machine-readable result with the matching integer IDs and count:

```json
{
  "schema_version": 2,
  "ok": true,
  "data": {
    "ids": [12, 19],
    "count": 2
  }
}
```

- Return IDs in deterministic ascending database-ID order.
- Preserve existing exact-date, inclusive date-range, and AND-tag search semantics, including successful empty results.
- The JSON response must not contain absolute paths, stored relative paths, or filename stems. Do not load or resolve photo files to produce IDs.
- Search JSON reflects matching database rows and does not test whether the referenced photo file currently exists. Stale-record reporting or resolution remains the responsibility of consistency/export workflows.
- Keep default text output and its existing path-oriented behavior unchanged for interactive use.
- Removing the version-1 `paths` field is an incompatible payload change. Use envelope version `2` for both search JSON successes and handled/argument errors; do not silently change the version-1 shape.
- Extend the shared CLI output/parser helpers only as needed to select an envelope version per tool. All other tools keep version `1` by default.

## Tag mutation identity

Make `set_tags.py`'s machine-readable operation ID-only:

- `--output json` requires `--id` and rejects `--name`; the returned `{"updated": true}` payload remains unchanged.
- Continue accepting `--name` in text mode for legacy interactive use, but do not let JSON/web-invoked operations select an image by filename stem or path.
- Update tags by the selected row ID using a bound SQL parameter. A missing ID remains an explicit `IMAGE_NOT_FOUND` domain error; database failures remain operational errors.
- Do not resolve client-provided paths, names, or filenames into database rows in the JSON operation.
- Keep tag parsing and current write behavior otherwise unchanged; batch tag updates remain P4-T05.

## Implementation approach

1. Add a library query for the existing search filters that returns matching database IDs without selecting or resolving photo paths. Keep the legacy path-returning search path for text mode so its CLI behavior does not change.
2. Update `search_images.py` JSON mode to use the ID query, return `{ids, count}`, and use envelope version `2`. Configure parser errors consistently so malformed JSON-mode invocations also use version `2`.
3. Update `set_tags.py` argument validation so JSON mode accepts only `--id`; preserve text-mode `--name` behavior. Ensure the selected ID reaches the database update as a bound integer parameter.
4. Keep `photo-list-images` and `photo-tree` output contracts unchanged; verify that paginated listing and filtered results already expose IDs and no paths.
5. Add temporary-database tests for ordered ID-only search JSON, no-match results, preserved text search behavior, version-2 success/error envelopes, JSON-mode rejection of `--name`, ID-specific tag updates when filenames share a stem, missing IDs, and path absence in machine-readable output.
6. Document the new search payload version and the text/JSON compatibility boundary here. Update the Phase 3 summary when implementation is complete.

## Security and compatibility rules

- A browser submits only an image ID and operation data; it never supplies an image path, database path, or profile config path.
- The web service authorizes the profile before invoking a tool and passes its server-selected explicit config. IDs from another database/profile do not identify the same resource.
- Search and listing responses may include a basename for display but never a filesystem path. The basename is not an identifier and must not be sent back for selection or mutation.
- Collections store stable IDs within their profile-scoped collection file, consistent with P0-T06. Do not change collection storage in this task.
- Preserve the P0-T07 version-1 envelope as the default for other tools. Only the incompatible `search_images.py` JSON contract moves to version `2`; its text mode remains unchanged.
- Future image delivery/export must resolve an authorized ID against the selected profile's database and validate the stored path against its configured photo root. Direct path delivery is outside this task.

## Acceptance criteria

- Machine-readable search returns deterministic stable integer IDs and count, with no filesystem paths or filename-based identifiers.
- Search JSON success, handled errors, and argument errors consistently use envelope version `2`; other tools remain on version `1`.
- Existing text-mode search output remains compatible.
- JSON-mode tag mutation requires a database ID and updates only that row; it cannot target an image through a supplied path or filename stem.
- Text-mode `set_tags.py --name` remains compatible unless implementation tests reveal it cannot be safely isolated from JSON mode.
- Listing and filtered listing continue returning IDs under their existing response contract.
- Tests use temporary databases/configs and verify both machine and text behavior. Profile authorization itself remains owned by the web-layer tasks.

## Verification

Focused verification: `.photo_tool_env/bin/python -m pytest test/test_cli_output.py test/test_search_tags.py test/test_scripts.py test/test_system.py -q` passed 35 tests. Full verification: `./test/run.sh --skip-install` passed 10 system tests and 192 unit/regression tests. `compileall` for changed Python files and `git diff --check` passed.

## Out of scope

- Profile authorization routes and per-request access checks (Phase 6).
- Collection persistence or membership operations (Phase 4).
- Batch tag mutation (P4-T05).
- Thumbnail/file serving and archive export/path validation (Phase 5 and Phase 6).
- Removing legacy text-mode path output or `--name` usage.
