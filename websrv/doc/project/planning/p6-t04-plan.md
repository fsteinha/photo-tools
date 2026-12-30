# P6-T04 Implementation Plan — Subprocess Runner

**Work-plan status:** Done

**Requirements:** FR-007, NFR-004, NFR-005, NFR-008

**Dependencies:** Phase 1 (tool contracts, versioned JSON envelope, exit codes), Phase 2/3/4/5 (existing tools). No Phase 6 task depends on an earlier Phase 6 task.

## Goal and scope

Build the subprocess runner that the web layer uses to invoke the existing tools:

- `src/websrv/runner.py` — `ToolRunner`:
  - Invokes tools via **argument arrays** (never shell-composed strings, never `shell=True`). Tool names come from a fixed registry (scripts under `src/scripts/`), never from client input.
  - Controlled environment (`PATH`, `HOME`, `LANG`, `PYTHONDONTWRITEBYTECODE`, `PYTHONHASHSEED`) — no inherited secrets or unrelated variables.
  - Explicit `--config` path and `--output json`; no default configs, no implicit CWD.
  - Per-operation timeout (configurable; default 300s, per-tool override; long jobs queued via P6-T06/Phase 8).
  - Bounded stdout/stderr capture (default 1 MiB per stream; truncation marker reported).
  - Exit-code and envelope parsing into a structured result dataclass (`ok`, `exit_code`, `data`, `error`, `duration_ms`, `operation_id`); parse-and-validate schema-version-1 envelopes; never fabricate success.
  - Timeout → structured `TOOL_TIMEOUT` error (not stdout-parsed); never treated as success.
  - No raw tool paths, host paths, or credentials in browser-facing responses — log bounded diagnostics only (operation ID, user UID, profile ID, tool name, exit status, duration), never passwords or session secrets.
  - Errors raised are typed and safe (`ToolTimeoutError`, `ToolEnvironmentError`, `ToolOutputLimitError`), mapped to HTTP responses in routes.
- Out of scope: route wiring (P6-T06), authorization (P6-T05), templates (Phase 7), the async job executor (Phase 8 — the runner may offer a `defer`-style hint but does not run it as an in-process background thread).

## File layout

- `src/websrv/runner.py` — runner, result dataclass, error types, bounded log.
- `test/test_runner.py` — focused tests (throwaway `tmp_path`; stubbed tools via a tiny temp script).

## Contract

| Result field | Meaning |
|---|---|
| `ok` | `True` only on exit 0 + valid envelope. |
| `exit_code` | Raw subprocess exit code. |
| `data` | Parsed envelope `data` for exit 0 (plus exit 3 partial successes, surfaced as `partial: True`). |
| `error` | `{code, message}` for handled errors (or `{code: "TOOL_TIMEOUT"}`). |
| `duration_ms` | Elapsed wall time. |
| `operation_id` | Unique per-invocation ID (random hex) for log correlation. |

## Storage and file behavior

- No tool writes outside its documented scope (export dir, collections root, config, etc.).
- Diagnostics are logged to the container log stream, not to the database or filesystem.

## Security and compatibility rules

- Argument arrays only; no shell interpolation of client-supplied values.
- Timeout and output bounds are enforced regardless of tool behavior.
- Envelopes are validated: invalid JSON, wrong version, or missing/extra required keys → structured error, never fabricated success.
- Exit 3 (partial success / expected-domain failure) is propagated as a structured partial result, not a generic error.

## Acceptance criteria

- `ToolRunner.run(tool, args, config)` returns a typed result (never raises on expected domain failures); timeout produces `TOOL_TIMEOUT`; output is bounded; arguments never appear in shell strings; logs never contain credentials.
- `test/test_runner.py` passes via `pytest` in a throwaway workspace.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_runner.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented: `src/websrv/runner.py` — a `ToolRunner` that invokes registered tools via argument arrays (never through a shell), a fixed tool registry (`TOOL_SCRIPTS`), controlled environment (`_controlled_env`, no inherited secrets), explicit `--config` passthrough, per-tool timeouts, bounded output capture, and structured `ToolResult` with `operation_id` and truncation flags. Envelope validation is strict: bad JSON, unsupported schema versions, and error envelopes never fabricate success.

Verification: `test/test_runner.py` (11 tests) passes; full suite `336 passed`.
