# P3-T01 Implementation Plan — Paginated Image Metadata Tool

**Work-plan status:** Done

**Requirements:** FR-007, FR-008, FR-010, NFR-008, NFR-009

**Dependencies:** Phase 1's explicit-config and JSON CLI contracts are complete. Phase 2 provides profile-generated configs; the caller resolves and authorizes a profile before invoking this tool. P3-T02 through P3-T05 add date-tree selection, the generic tree contract, combined search, and end-to-end stable-ID guarantees.

## Goal and scope

Add an independent command-line tool that returns one deterministic page of image metadata from the database selected by an explicit profile config. The web layer will invoke the tool with an argument array and `--output json`; the tool owns query and pagination behavior.

Keep this task limited to unfiltered listing and pagination. Do not implement tree strategies, node selection, tag/date search, web routes, thumbnails, or database mutation. Do not use default config/database paths, `Config.ensure_file()`, schema repair, or migration.

## Implementation result

Added `photo-list-images` in `src/scripts/list_images.py` and registered its package entry point. The reusable `list_image_metadata_page(...)` query in `src/lib/cpigdb.py` validates the current schema and stable integer primary key, reads through a read-only SQLite connection and snapshot, and returns metadata ordered by ID without returning file paths. Pagination validation, empty/out-of-range pages, and the P0-T07 JSON envelope are covered by temporary-database tests in `test/test_list_images.py`.

Existing search behavior was left unchanged. Date-tree filtering, thumbnails, and downstream ID-only selection remain assigned to later tasks.

## Proposed interface

Add `src/scripts/list_images.py` and the installed `photo-list-images` entry point. Follow the existing CLI contracts:

| Argument | Contract |
|---|---|
| `--config` | Required absolute path to an existing valid config, using the shared `load_required_config(...)` helper. |
| `--page` | Positive, 1-based page number; default `1`. |
| `--page-size` | Positive number of items per page; default `50`. |
| `--max-page-size` | Configurable upper bound for `--page-size`; default `200`. Reject a page size above the bound rather than silently clamping it. |
| `--output` | Existing `text|json` option; text remains the interactive default and the web caller uses JSON. |

Return rows in ascending SQLite `images.id` order. This is the deterministic order for page boundaries and the response's stable database identity; P3-T05 remains responsible for enforcing ID-only selection across downstream operations.

## JSON response contract

Use the P0-T07 version-1 success/error envelope. The `data` payload contains:

```json
{
  "items": [
    {
      "id": 42,
      "filename": "photo.jpg",
      "creation_date": "2024-05-17",
      "tags": ["family", "trip"]
    }
  ],
  "pagination": {
    "page": 1,
    "page_size": 50,
    "total_items": 81,
    "total_pages": 2,
    "has_previous": false,
    "has_next": true
  }
}
```

- `id` is the database row's stable integer primary key. `filename` is only the basename; do not return the stored relative path or an absolute filesystem path.
- `creation_date` is nullable for legacy/missing-date rows. `tags` is an array, empty when the database value is null or empty.
- Keep `items` ordered by `id ASC`. An empty database is a successful response with zero items and `total_pages: 0`. A valid page beyond the last page returns an empty `items` array with the requested page and correct totals; do not silently clamp the request.
- Count and page rows from one read-only SQLite connection/snapshot so totals and items describe the same database state. Use SQL `LIMIT`/`OFFSET`; do not load the full image table and slice in Python.
- JSON stdout contains only the shared envelope. Do not include database paths, raw SQLite diagnostics, or tool logs in the payload.

Text output should be concise and include the requested page, total count, and listed metadata without exposing absolute paths. Exact text formatting is not a web contract.

## Database and error behavior

- Load only the supplied existing config. Do not create defaults if it is missing or invalid.
- Open the configured database read-only for listing. A missing, unreadable, corrupt, or incompatible database must fail explicitly; the tool must not create a database or run schema repair/migration.
- Validate the current schema and required columns before constructing the response. Reuse existing shared database/config validation where it is read-only; avoid duplicating schema-version rules.
- Invalid page, page-size, or maximum values are argument errors using exit code `2` and the shared JSON error envelope.
- Config/input failures use the established validation exit class; database/filesystem operational failures use exit code `4`. Use stable error codes and safe messages, with diagnostics kept off JSON stdout.
- Listing does not check photo-file existence. Stale-file reporting and safe image delivery are owned by later workflow/UI tasks.

## Implementation steps

1. Add a reusable read-only image-page query in the database layer, or extract a narrow shared reader, returning `id`, basename, nullable creation date, and normalized tags plus pagination metadata. Keep the implementation read-only and deterministic.
2. Add `src/scripts/list_images.py` with explicit config loading, page validation, text/JSON output, and no implicit fallback.
3. Add `photo-list-images` to the package entry points and ensure the source script remains directly runnable like the existing tools.
4. Add focused temporary-database tests for stable ordering and metadata shape, multi-page results, empty and out-of-range pages, invalid page-size arguments, missing/invalid config, read-only behavior, and exact JSON stdout/error envelopes.
5. Document the operation contract and test evidence here. Update the Phase 3 summary when implementation is complete.

## Acceptance criteria

- The tool is independently runnable and uses only the explicit absolute config path.
- JSON output follows P0-T07 and contains stable database IDs, deterministic order, complete pagination metadata, and no absolute or stored relative file paths.
- Page and page-size validation is explicit, bounded, configurable, and does not silently rewrite caller input.
- The query is read-only, uses a single consistent snapshot for count and page rows, and does not read the entire image table into memory.
- Empty and out-of-range pages are valid, deterministic results; malformed input and database failures are explicit errors.
- Missing config/database never creates default files or invokes schema repair/migration.
- Existing `search_images.py` behavior remains unchanged; date/tag search and date-tree filtering remain assigned to P3-T02 through P3-T04.
- Tests use temporary configs and databases only. Comprehensive year/month/day, subtree, missing-date, and pagination-boundary coverage remains assigned to P3-T06.

## Verification

Verified:

- Listing tests: 10 passed.
- Listing, database, and CLI contract tests: 28 passed.
- `./test/run.sh --skip-install`: 10 system tests and 166 unit/regression tests passed.
- `compileall` and `git diff --check` passed.
- Installed editable package and verified `photo-list-images --help`.

## Out of scope

- Date-tree node generation and descendant selection (P3-T02/P3-T03).
- Combining tree selectors with tag/date filters (P3-T04).
- Enforcing stable IDs across all selection and mutation operations (P3-T05).
- Thumbnail serving, browser/API integration, web routes, or HTML rendering.
- Automatic schema migration, database repair, or default config/database behavior.
