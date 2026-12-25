# P1-T04 Implementation Plan — Machine-Readable CLI Contract

**Work-plan status:** Done

**Requirements:** FR-007, FR-008, NFR-005, NFR-008

**Dependency:** P0-T07 is complete; its JSON envelope and exit-code contract is recorded in the [P0 decision record](./p0-decisions.md).

## Goal and scope

Add an opt-in, stable JSON interface to the existing tools that the web service will invoke. Keep text output as the default for interactive users. Implement the contract for:

- `src/scripts/create_db.py`
- `src/scripts/add_image.py`
- `src/scripts/consistence_check.py`
- `src/scripts/search_images.py`
- `src/scripts/set_tags.py`

Use one shared output/exit-code helper rather than duplicating JSON serialization, error handling, and exit-code mapping in each script. This task does not implement the web subprocess runner, new profile/image/collection tools, or change the domain operations and storage behavior of the existing commands.

## Contract

Each tool accepts `--output text|json`; omission means `text`. In JSON mode, stdout contains exactly one JSON document, with no log lines, progress text, or additional documents. Diagnostics remain on stderr and may also be written to the existing log file, but must not contain credentials. Do not return unnecessary server filesystem paths.

Success uses the version 1 envelope:

```json
{
  "schema_version": 1,
  "ok": true,
  "data": {}
}
```

Handled failures use:

```json
{
  "schema_version": 1,
  "ok": false,
  "error": {
    "code": "STABLE_ERROR_CODE",
    "message": "Safe, actionable message."
  }
}
```

Use these process exit codes consistently:

| Exit code | Meaning | Examples |
|---|---|---|
| `0` | Operation completed successfully | Database created; search completed, including no matches; import scan completed, including per-file skips |
| `2` | Invalid arguments or configuration | Invalid option combination, malformed config |
| `3` | Expected domain result was unsuccessful | Image not found; database schema requires explicit repair; consistency check reports inconsistency |
| `4` | Operational failure | Database/filesystem access error, failed repair or mutation, unexpected tool failure |

In JSON mode, argument and validation failures must use the same error envelope. Preserve conventional `--help` behavior. Stable error codes are machine-facing; messages remain safe for display and must not include stack traces, passwords, or unnecessary absolute paths. Unexpected failures must be reported explicitly as operational errors, not converted to success-shaped output. The standard exit-code mapping applies to JSON mode; text mode retains its existing output and exit behavior.

## Operation payloads and outcomes

Document and test a version 1 payload for each operation:

| Tool | Successful `data` | Expected unsuccessful outcomes |
|---|---|---|
| `create_db.py` | `{"created": true}` | Invalid config/arguments use exit `2`; database creation/access failures use exit `4`. |
| `add_image.py` | `{"scanned": n, "added": n, "skipped": n, "dry_run": bool}`; do not include source or server paths. Skip reasons are aggregated because the current importer does not expose stable per-file reason codes. A completed scan with skipped files is still exit `0`. | Invalid invocation/config uses exit `2`; outdated schema or failed pre-import consistency check uses exit `3`; database/filesystem failure that prevents the operation uses exit `4`. |
| `consistence_check.py` | Schema and overall consistency status, plus only requested statistics, unregistered-file count, duplicate counts, or deletion count. Error details may include the consistency error code and affected counts, but not paths. | An unsuccessful consistency/schema check uses exit `3` and a stable code such as `CONSISTENCY_FAILED` or `SCHEMA_OUTDATED`; repair or deletion operational failures use exit `4`. |
| `search_images.py` | `{"count": n, "paths": [...]}` using the tool's existing path result semantics; an empty result is successful. Keep paths out of any browser response unless the web layer has a specific need and authorizes them. | Invalid date/filter/config uses exit `2`; database failures use exit `4`. |
| `set_tags.py` | `{"updated": true}` after the selected image is updated. | An unknown image is `IMAGE_NOT_FOUND`, exit `3`; invalid arguments/config use exit `2`; database write failure uses exit `4`. |

Use stable, documented error codes rather than matching human log text. The current importer does not retain per-file skip reasons as structured state, so JSON reports skip counts without inventing reason codes. Search results retain the existing absolute-path semantics for CLI callers; the web layer must not expose those paths directly without an authorized need.

## Implementation and completion evidence

1. Added the shared output/exit helper in `src/lib/cli_output.py`, including JSON-mode argument errors, safe handled-error envelopes, and explicit operational-error reporting. The logger routes console output to stderr in JSON mode.
2. Added `--output text|json` to the five in-scope scripts. Text remains the default; JSON stdout contains one version 1 envelope, while incidental output and diagnostics go to stderr.
3. Mapped config/argument errors to exit `2`, expected domain failures to `3`, and operational failures to `4` in JSON mode. Search with no results and completed imports with skipped items return success envelopes.
4. Added subprocess contract coverage in `test/test_cli_output.py` for each tool's success payload, JSON parsing/output isolation, malformed dates/config, missing images/databases, outdated schema, and consistency failures. Existing CLI/system tests cover the unchanged default text mode.
5. Documented `--output json`, envelopes, and status codes in the [README](../../README.md).

## Acceptance criteria

- All five tools accept `--output json`; the default remains human-readable text.
- JSON stdout is exactly one parseable version 1 document on success and handled failure, with no logger/progress contamination.
- Invalid arguments/configuration produce an error envelope and exit `2`; expected unsuccessful domain results use exit `3`; operational failures use exit `4`.
- Empty searches and completed imports with skipped items are represented as successful completed operations, with their outcome described in `data`.
- The web layer can make decisions from stable codes and structured payloads without scraping text output.
- Existing human-oriented commands and their tested behavior remain compatible.
- Tests use only temporary paths and cover the observable contract, not merely helper internals.

## Verification

Verified with `./test/run.sh --skip-install`: 10 system tests and 74 unit/regression tests passed. The run reported a `ResourceWarning` about an unclosed database connection from the existing database tests. Focused CLI checks passed with `./.photo_tool_env/bin/python -m pytest test/test_cli_output.py test/test_scripts.py test/test_system.py -q` (20 passed). Tests use temporary workspaces.

## Out of scope

- Implementing asynchronous jobs, web subprocess timeouts/output limits, profile authorization, or browser-facing response filtering.
- Adding new image-listing, profile, collection, or export tools.
- Replacing all legacy human-readable CLI messages or changing the default output format.
