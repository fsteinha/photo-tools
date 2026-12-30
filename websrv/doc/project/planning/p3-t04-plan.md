# P3-T04 Implementation Plan — Filtered, Paginated Tree Image Queries

**Work-plan status:** Done

**Requirements:** FR-008, FR-009, FR-010, NFR-009

**Dependencies:** P3-T01 provides the read-only, stable-ID image page and pagination contract. P3-T02 provides date-selector semantics. P3-T03 provides the generic tree strategy registry and opaque `query_selector` contract. P3-T05 remains responsible for enforcing stable-ID use in downstream selection and mutation operations; P3-T06 owns broad tree-boundary and descendant-query coverage.

## Goal and scope

Extend the existing `photo-list-images` operation so a caller can combine a selected tree node, zero or more tags, and bounded pagination in one deterministic read-only query. Preserve the generic tree contract: callers pass `query_selector` unchanged, and only the selected strategy interprets it.

Prefer extending `list_images.py` and its read-only query path over reusing `search_images.py` internally. The legacy search implementation returns resolved filesystem paths and reads the image table before filtering; neither behavior fits the paginated metadata contract. Leave its standalone exact-date/range/tag behavior unchanged.

Do not add Flask routes, browser logic, thumbnails, file access, collection selection, or mutations in this task.

## Implementation result

Extended `photo-list-images` with paired `--strategy`/`--selector` arguments and optional `--tags`. The date strategy converts opaque selectors into trusted, parameterized predicates for year, month, day, and Undated nodes. A SQLite date-classification function reuses P3-T02's strict canonical-date parser so malformed, impossible, and non-text values match Undated rather than dated nodes. Non-text date values are returned as `null` in metadata.

The page query applies all selector and exact-token tag filters before both count and item retrieval, using one read-only snapshot and stable ID ordering. Tag filters retain AND semantics. The existing P3-T01 response shape and unfiltered behavior remain intact; `search_images.py` was not changed.

## CLI interface

Extend `src/scripts/list_images.py`; retain the installed `photo-list-images` entry point and existing arguments:

| Argument | Contract |
|---|---|
| `--config` | Required absolute path to an existing config, unchanged. |
| `--page` | Positive, 1-based page number, default `1`, unchanged. |
| `--page-size` | Positive page size, default `50`, unchanged. |
| `--max-page-size` | Positive configurable upper bound, default `200`, unchanged. |
| `--strategy` | Registered tree strategy ID. Required together with `--selector`; initially `date`. |
| `--selector` | Opaque tree `query_selector` passed unchanged from the generic node response. Required together with `--strategy`. |
| `--tags` | Optional comma-separated tags. Trim whitespace and ignore empty entries consistently with `search_images.py`. |
| `--output` | Existing `text|json` option and P0-T07 behavior, unchanged. |

Allow an unfiltered page, a tag-filtered page, or a tree-selector page optionally combined with tags. Reject a selector without a strategy and a strategy without a selector as argument errors; do not silently select a strategy. Existing pagination validation and output remain compatible when no new filters are supplied.

## Filter semantics and strategy boundary

- Resolve the strategy through the P3-T03 registry. The strategy validates and interprets its own opaque selector; the CLI and generic query layer must not parse selector contents or infer node depth.
- Extend the strategy contract with a selector-to-query-filter operation, or an equivalent internal typed contract. It may produce only strategy-owned, fixed query predicates and bound values. Never interpolate a user-provided selector into SQL.
- For the date strategy, a year or month selector includes all descendant dates; a day selector includes that date; `date:undated` includes all rows classified as undated by P3-T02.
- Date filtering must match `build_date_tree(...)` exactly: only real canonical `YYYY-MM-DD` values belong to dated nodes. Missing, malformed, impossible, noncanonical, and non-text SQLite values belong only to `Undated`. Do not use a loose string-prefix test that could include invalid dates.
- A recognized selector with no matching rows is a valid empty result. A malformed selector or selector unsupported by the selected strategy is a stable validation failure (exit code `2`), not an empty success-shaped fallback.
- Tags use exact comma-delimited stored-token matching, not substring or wildcard matching. Multiple requested tags are combined with AND, matching the existing search behavior. Combine strategy selection and tags with AND.
- An empty tag argument, after trimming and dropping empty comma-separated entries, applies no tag filter, preserving existing CLI normalization.
- All filter values are parameters. Filtering, count calculation, and page retrieval occur in SQLite; do not fetch the full image table and filter or paginate in Python.

## JSON and query behavior

Keep the P3-T01 response shape unchanged under the P0-T07 version-1 envelope:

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
    "total_items": 1,
    "total_pages": 1,
    "has_previous": false,
    "has_next": false
  }
}
```

- Return rows in ascending stable database `id` order.
- Calculate `total_items`, `total_pages`, and the selected page after applying every filter, using the same read-only connection/snapshot.
- Preserve P3-T01 semantics for empty databases, no-match filters, and pages beyond the last page.
- Return only database IDs, basenames, nullable creation dates, normalized tags, and pagination metadata. Never return stored or absolute paths, SQL predicates, or raw database diagnostics.
- JSON stdout contains exactly one success or handled-error envelope. Keep diagnostics on stderr. Text remains human-oriented and path-free.

## Implementation steps

1. Extend the P3-T03 strategy interface with safe selector interpretation and implement date year/month/day/Undated filters with exact P3-T02 classification semantics.
2. Extend the P3-T01 read-only paginated metadata query to accept optional strategy selection and normalized tag filters. Apply bound conditions before both the count and page queries in the same snapshot.
3. Extend `list_images.py` with paired `--strategy`/`--selector` validation and optional `--tags`, mapping unknown strategies/selectors and database failures to stable P0-T07 errors.
4. Keep `search_images.py` unchanged; document the distinction between its existing date/tag search and the new tree-scoped paginated listing.
5. Add temporary-database tests for each date selector level, Undated parity with P3-T02, tag-only filtering, selector-plus-tags AND behavior, stable ID ordering, filtered pagination totals and boundaries, empty/no-match results, invalid selector/strategy errors, exact JSON envelopes, and unchanged unfiltered output.
6. Update this plan with implementation and measured verification results. Update the Phase 3 row when the task is complete.

## Acceptance criteria

- A caller can combine a generic tree selector, tags, and pagination in one `photo-list-images` invocation.
- The tree strategy alone interprets the opaque selector; client-provided selector text never becomes SQL.
- Date selection returns precisely the same rows represented by the selected node and descendants in P3-T02, including the `Undated` classification.
- Tag matching is exact and multiple tags use AND semantics.
- Filtered counts and pages are deterministic, ID-ordered, bounded, and read-only; counting and page retrieval share one snapshot.
- Existing unfiltered listing and `search_images.py` behavior remain compatible.
- Success and handled errors follow P0-T07; payloads contain no filesystem paths or database diagnostics.
- Tests use temporary databases/configs only. Exhaustive tree-boundary and descendant-query coverage remains in P3-T06.

## Verification

Focused verification: `.photo_tool_env/bin/python -m pytest test/test_list_images.py test/test_tree_strategy.py test/test_date_tree.py -q` passed 34 tests. Full verification: `./test/run.sh --skip-install` passed 10 system tests and 190 unit/regression tests. `compileall` for the changed Python files and `git diff --check` passed.

## Out of scope

- Standalone `photo-tree` generation and generic node serialization (P3-T03).
- Stable-ID enforcement across mutation, collection, or export operations (P3-T05).
- Exhaustive tree descendant/pagination boundary coverage (P3-T06).
- Flask routes, browser integration, thumbnails, direct photo-file access, and authorization.
- Changes to legacy exact-date/date-range search behavior or mutation tools.
