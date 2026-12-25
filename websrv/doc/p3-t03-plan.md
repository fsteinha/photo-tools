# P3-T03 Implementation Plan — Generic Tree Contract and Strategies

**Work-plan status:** Done

**Requirements:** FR-009, FR-010, NFR-008

**Dependencies:** P3-T01 and P3-T02 are done. Normalize the date-specific structure from `build_date_tree(...)` without changing its selectors, counts, or order. P3-T04 will use the generic strategy interface to combine node selection with paginated image queries.

## Goal and scope

Define a stable, strategy-neutral tree-node response and an explicit strategy-selection interface. The UI must render and expand nodes using only generic identity, label, child-state/count, image-count, and query-selector fields; it must not branch on year/month/day or parse date values.

Add a small tree facade and standalone tool for listing generic tree nodes. Keep strategy implementations in the library layer and keep Flask, templates, image-page queries, and node-descendant database filtering out of this task.

## Generic node and response contract

The standalone tree tool returns the P0-T07 version-1 JSON envelope. The `data` payload has a selected strategy ID and a recursively nested list of generic nodes:

```json
{
  "strategy": "date",
  "nodes": [
    {
      "id": "date:year:2024",
      "label": "2024",
      "has_children": true,
      "child_count": 1,
      "image_count": 12,
      "query_selector": "date:year:2024",
      "children": [
        {
          "id": "date:month:2024-05",
          "label": "2024-05",
          "has_children": true,
          "child_count": 1,
          "image_count": 12,
          "query_selector": "date:month:2024-05",
          "children": [
            {
              "id": "date:day:2024-05-17",
              "label": "2024-05-17",
              "has_children": false,
              "child_count": 0,
              "image_count": 12,
              "query_selector": "date:day:2024-05-17",
              "children": []
            }
          ]
        }
      ]
    }
  ]
}
```

Contract rules:

- `id` is an opaque, stable node identity for UI keys. `label` is display-only text.
- `has_children` and `child_count` describe immediate children; `children` contains those child nodes recursively. A leaf has `has_children: false`, `child_count: 0`, and `children: []`.
- `image_count` is the number of images represented by the node, including all descendants.
- `query_selector` is an opaque strategy-owned token for P3-T04. The client must pass it back unchanged and must never treat it as a path, SQL fragment, or date parser input.
- The UI may display labels and counts, but it must not inspect the selector or infer hierarchy from `id`.
- The initial date strategy may use the same opaque string for `id` and `query_selector`; their meanings remain separate so future strategies can choose otherwise.
- Preserve each strategy's deterministic node ordering. Do not expose absolute or relative filesystem paths.

## Strategy interface and selection

- Define a minimal protocol/base contract equivalent to `strategy_id` and `build_tree(database_path) -> list[TreeNode]`.
- Implement explicit registration/lookup for supported strategies; register the existing date strategy as `"date"`.
- The caller must select a strategy explicitly (for example, `--strategy date`). Do not silently substitute the date strategy when selection is missing or unknown. The web layer can choose its default by explicitly passing `"date"`.
- Unknown strategy IDs fail with a stable safe validation error (exit code `2` in CLI mode). Duplicate strategy registrations fail explicitly rather than overwriting an existing strategy.
- Normalize strategy-specific nodes into the generic contract in one facade/adapter. Do not put date-specific conditions in the generic node renderer or contract.
- Keep the strategy registry internal and explicit; do not add plugin discovery, dynamic imports, or user-controlled module names.

## Tool interface

Add `src/scripts/tree_tool.py` and an installed `photo-tree` entry point:

| Argument | Contract |
|---|---|
| `--config` | Required absolute path to an existing config, using the shared CLI helper. |
| `--strategy` | Required registered strategy ID; initially `date`. |
| `--output` | Existing `text|json` contract; JSON is the web integration format. |

The tool lists tree nodes only. It does not accept a node selector or return image pages; P3-T04 adds the combined selector/query contract to the listing/search tool.

## Date-strategy normalization

Adapt P3-T02's date nodes to generic nodes without changing date semantics:

- Preserve chronological year/month/day ordering and the final `Undated` group.
- Map the strategy selector to the generic opaque `query_selector` and stable `id`.
- Set `child_count` from the number of immediate month/day nodes and `has_children` from whether that count is nonzero.
- Preserve each strategy node's inclusive descendant `image_count`.
- Do not expose the strategy-specific `level` field in the generic node response.

## Implementation steps

1. Define typed generic node and strategy contracts, plus a small explicit strategy registry/facade.
2. Adapt `build_date_tree(...)` to generic nodes while retaining selectors, order, counts, and the undated node.
3. Add the `photo-tree` standalone CLI using explicit config, required strategy selection, and the P0-T07 output/error helpers.
4. Add the package entry point and direct-script support.
5. Add temporary-database tests for generic node shape, date adaptation, recursive child counts, stable selectors/order, empty/undated trees, explicit strategy selection, unknown/duplicate strategy errors, and JSON CLI output.
6. Document the public contract and handoff to P3-T04/P3-T06; update the Phase 3 summary when implementation is complete.

## Acceptance criteria

- UI consumers can render/expand any supported tree using only the generic node contract; no UI field or logic requires a date-specific level.
- Strategy choice is explicit and unknown strategies fail safely; adding another strategy does not change the node contract.
- The date strategy is normalized without changing the P3-T02 hierarchy, date-derived selectors, counts, undated behavior, or order.
- The standalone `photo-tree` tool requires an explicit config and strategy and follows the P0-T07 JSON envelope.
- Tree generation remains read-only and returns no filesystem paths, SQL details, or raw database diagnostics.
- Tests use temporary databases/configs and verify both direct strategy normalization and CLI output.
- Image-page queries for selected nodes, tag/date combination, and descendant matching remain assigned to P3-T04; broad tree boundary and descendant-query coverage remains P3-T06.

## Verification

Focused verification: `.photo_tool_env/bin/python -m pytest test/test_tree_strategy.py test/test_date_tree.py test/test_list_images.py -q` passed 22 tests. Full verification: `./test/run.sh --skip-install` passed 10 system tests and 178 unit/regression tests. `compileall` for the changed Python files and `git diff --check` passed. The editable package install exposed `photo-tree`, and `photo-tree --help` showed the required config and strategy arguments.

## Out of scope

- Combining tree selectors with image pagination or search filters (P3-T04).
- Stable image identifiers for selection and mutation across all tools (P3-T05).
- UI rendering, thumbnails, Flask routes, and browser-facing authorization (Phases 6–7).
- Folder/tag tree strategies, plugin discovery, and image querying for a selected node.
