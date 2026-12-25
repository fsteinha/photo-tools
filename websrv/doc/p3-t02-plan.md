# P3-T02 Implementation Plan — Date-Tree Strategy

**Work-plan status:** Done

**Requirements:** FR-009, FR-010, NFR-008

**Dependencies:** P3-T01 is done. Reuse its explicit-config/read-only database contract and stable database IDs. P3-T03 will define the generic tree-node contract and explicit strategy selection; P3-T04 will combine tree selectors with paginated image results.

## Goal and scope

Build a date-tree strategy from the database's `creation_date` values. The strategy groups usable dates into chronological year/month/day nodes and gathers every row with no usable date into a final `Undated` node.

Keep the strategy independent from Flask and presentation templates. This task defines date classification, hierarchy, stable date-derived selectors, and subtree counts; generic node serialization/strategy dispatch belongs to P3-T03, and image-page selection belongs to P3-T04.

## Implementation result

Added `build_date_tree(...)` to `src/lib/cpigdb.py`. It shares P3-T01's read-only connection, consistent snapshot, and schema validation. The strategy groups canonical calendar dates into sorted year/month/day nodes, assigns stable date selectors and descendant image counts, and appends one `Undated` node for missing or unusable values. It reads only grouped date counts and does not change database contents.

Focused tests in `test/test_date_tree.py` cover chronological grouping, duplicated day counts, leap days, NULL/blank/noncanonical/impossible/BLOB dates, empty databases, schema rejection, and read-only behavior. The strategy remains date-specific; P3-T03 owns generic tree serialization and strategy dispatch.

## Date classification

- A usable date is exactly a real calendar date in canonical `YYYY-MM-DD` form. Parse and round-trip the string so invalid calendar dates and noncanonical forms are not accepted.
- `NULL`, empty/whitespace strings, malformed dates, impossible dates, and values of an unexpected SQLite type are classified as undated. Do not discard these image records or mutate their stored date.
- Keep the grouping read-only and derive it only from `images.creation_date`. Do not infer dates from filenames or inspect photo files; any migration/backfill remains an explicit separate operation.

## Date-tree structure

Return a date-specific nested strategy result for later normalization by P3-T03:

- Year nodes have `YYYY` labels and contain only month nodes with rows.
- Month nodes have `YYYY-MM` labels and contain only day nodes with rows.
- Day nodes have `YYYY-MM-DD` labels and no children.
- A single `Undated` node is appended after all years when at least one row has no usable date.
- Each node has a stable date-derived selector: `date:year:YYYY`, `date:month:YYYY-MM`, `date:day:YYYY-MM-DD`, or `date:undated`. These selectors identify a whole subtree; P3-T04 will interpret them for image queries.
- Each node's `image_count` is the total number of images in that node and all descendants. Counts are positive; do not emit empty year/month/day nodes. If the database has no images, return no nodes.
- Sort years, months, and days chronologically ascending. Keep `Undated` last; do not rely on SQLite's NULL ordering or row insertion order.

The nested representation is an internal date-strategy contract, not the final UI contract. P3-T03 may normalize the fields to a generic node model but must preserve selectors, ordering, counts, and the undated behavior.

## Database behavior

- Read `creation_date` and aggregate counts from the explicit configured database using a read-only connection and one consistent snapshot.
- Reuse P3-T01's schema/version validation and read-only connection logic, extracting a shared helper if needed rather than duplicating checks or weakening the listing contract.
- Use an aggregate query grouped by `creation_date`; do not load image paths or all image rows into memory.
- Missing, unreadable, corrupt, or unsupported databases must fail explicitly using the existing safe tool/CLI error contract. Do not create a missing database, call `Config.ensure_file()`, repair schema, or backfill dates.

## Implementation steps

1. Add a reusable date-tree strategy/query in the library layer, with strict canonical-date classification and stable date-derived selectors.
2. Share the read-only database/snapshot and schema validation path with P3-T01.
3. Return chronological nested year/month/day nodes, positive descendant counts, and an optional undated leaf/group.
4. Add focused tests with temporary SQLite databases for year/month/day grouping, chronological order, count aggregation, leap dates, empty databases, NULL/blank/invalid/impossible dates, and no database mutation.
5. Document the strategy's selector semantics and handoff to P3-T03/P3-T04. Update the Phase 3 summary after implementation.

## Acceptance criteria

- Every row with a canonical real `YYYY-MM-DD` value appears exactly once under its year/month/day path.
- Every row with a missing or unusable date appears exactly once in the final `Undated` node; no row is dropped or repaired.
- Year/month/day ordering and date-derived selectors are deterministic, and each `image_count` includes all descendants.
- Empty databases produce an empty tree; empty nodes are not emitted.
- The query is read-only, uses only the explicit database config, reads no photo paths/files, and shares P3-T01 schema/version validation.
- Malformed or unavailable databases return explicit safe errors, not an empty success-shaped tree.
- Tests use temporary databases only. Combined node selection/pagination, generic UI-node serialization, and full boundary/descendant coverage remain assigned to P3-T03/P3-T04/P3-T06.

## Verification

Verified:

- Date-tree, listing, search, and CLI contract tests: 32 passed.
- `./test/run.sh --skip-install`: 10 system tests and 169 unit/regression tests passed.
- `compileall` for the changed database module and date-tree tests, plus `git diff --check`, passed.

## Out of scope

- Generic strategy registry and final tree-node response contract (P3-T03).
- Image listing for a selected node or combined date/tag filters (P3-T04).
- Stable IDs across all selection/mutation operations (P3-T05).
- Browser navigation, templates, thumbnails, path delivery, and Flask routes.
- Filename-based date inference, database repair/backfill, or implicit migrations.
