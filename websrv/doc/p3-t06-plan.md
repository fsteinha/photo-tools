# P3-T06 Implementation Plan — Tree and Pagination Boundary Coverage

**Work-plan status:** Done

**Requirements:** FR-009, FR-010, NFR-009

**Dependencies:** P3-T01 (paginated metadata), P3-T02 (date tree), P3-T03 (generic tree contract), P3-T04 (selector-combined queries), P3-T05 (stable IDs). This task is test-only: it adds the missing regression coverage for the tree/listing behavior built in Phase 3 and does not change library or CLI behavior.

## Implementation result

Added 15 tests in `test/test_list_images.py` (plus a `make_boundary_workspace` fixture spanning 2023-2024 with NULL, empty-string, whitespace-only, impossible, noncanonical, and blob dates): parametrized year/month/day/Undated descendant-ID selection, exact-fit page-size, last-page and overshoot pagination flags, dated-only and undated-only empty-node cases, missing-date classification and nullable `creation_date` reporting, tree-node `image_count` vs. listing-total consistency, and selector-query read-only checks. No library or CLI code was changed. Full verification: `./test/run.sh --skip-install` passed 10 system and 207 unit/regression tests.

## Goal and scope

Close the Phase 3 test gap: year/month/day selection, descendant queries, pagination boundaries, empty nodes, and images with missing dates. Use temporary databases and configs in `tmp_path`; never touch the real photo workspace.

Reuse the existing `test/test_date_tree.py`, `test/test_tree_strategy.py`, and `test/test_list_images.py` harnesses (`create_database`, `write_config`, `run_json`, the `tree_query_workspace` fixture) rather than inventing a new framework. Do not modify library or CLI code unless a test reveals a real defect.

## Existing coverage (do not duplicate)

- `test_date_tree.py`: chronological grouping, invalid/impossible/non-text date values, empty database, schema-validation reuse.
- `test_tree_strategy.py`: generic node normalization, empty tree, registry validation, duplicate selectors, CLI generic contract, unknown strategy error envelope.
- `test_list_images.py`: stable ordering, pagination across pages, out-of-range pages, empty database, invalid pagination args, date-selector descendant selection, combined selector+tag+pagination, exact-token AND tags, no-match/out-of-range filtered pages, invalid selector errors.

## Gaps to cover

1. **Year/month/day descendant queries (CLI level):** with a dated fixture database spanning 2023–2024, assert exact ID sets for each of year, month, day selectors (including February-2024 month boundaries and a day with a single image), and confirm count totals match the date-tree node counts produced by `photo-tree`.
2. **Pagination boundaries:** page-size exactly equal to the node's total, the last-page-overshoot case, and page 1 vs. last page of a combined selector+tag query; verify `has_previous`/`has_next` flags and stable ascending-ID ordering at every boundary.
3. **Empty nodes and empty databases:** year with no images returns an empty (successful) page with `total_pages == 0`; Undated node with no undated images is empty and valid; selector for a year that exists in the tree but has only Undated members returns empty dated results (undated members must not leak into dated nodes and vice versa).
4. **Missing dates:** NULL, empty string, whitespace-only, non-text (binary/integer), malformed (`2024-2-01`), impossible (`2024-02-30`, `2023-02-29`, `2024-13-01`), and non-canonical (`2024-01-1`) values all classify as Undated; date filtering excludes them and `photo-list-images` returns their `creation_date` as `null`.
5. **Tree/list consistency:** the tree node's `image_count` equals the deduplicated count returned by `photo-list-images` for the same selector (including Undated), proving tree counts and query filters agree.
6. **Read-only behavior:** verify database bytes and sidecar files are unchanged after each selector class (already covered for one page; extend to selector queries).

## Test approach

- Add parametrized cases in `test/test_list_images.py` (descendant ID sets, pagination boundaries, empty nodes, null-date handling) and in `test/test_date_tree.py` (tree-count vs. listing-count consistency), reusing existing fixtures and helpers.
- Add one CLI-level consistency test per new scenario class; pure-SQL-level assertions stay optional and only where the CLI harness cannot reach the behavior.
- Every test asserts both the JSON payload shape (`schema_version == 1`, items sorted by ID, pagination fields) and the absence of filesystem paths in output.

## Verification

- `./test/run.sh --skip-install` must pass, including the new tests.
- Focused: `pytest test/test_date_tree.py test/test_tree_strategy.py test/test_list_images.py -q`.
- Paste test counts (passed/failed) as completion evidence in the implementation plan.

## Out of scope

- Changes to `build_date_tree`, `list_image_metadata_page`, or selector handling in `lib/` or `src/scripts/` (only if a test exposes a genuine defect, which would need a separate fix task).
- Collections, tags, uploads, downloads, UI, and web routes.

## Acceptance criteria

- Unit and CLI-level tests cover year/month/day selection, descendant queries, pagination boundaries, empty nodes, and missing-date classification.
- Tree node counts and `photo-list-images` totals agree for every selector class.
- All tests use temporary databases in `tmp_path`.
- Full suite stays green; new tests are wired into the normal `./test/run.sh` flow.
