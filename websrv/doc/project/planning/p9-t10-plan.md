# P9-T10 Implementation Plan — Safe Docker Setup Script

**Work-plan status:** Done

**Requirements:** FR-001, FR-003, FR-017, NFR-001, NFR-002, NFR-003, NFR-004, NFR-010

**Dependencies:** P0-T02/P0-T03/P0-T04 operator decisions; P9-T04 Compose contract; P9-T05 account bootstrap boundary; P9-T11 Docker validation environment.

## Goal and scope

Implement `websrv/docker-setup.sh` as the operator entry point for validating prerequisites and data roots, preparing persistent state, building and starting the Compose deployment, securely creating the first administrator when needed, and confirming health.

## CLI and behavior

- Use Bash, `set -euo pipefail`, functions, and a `main` entry point.
- Parse configurable options for catalog root, photo root, Compose file/project, optional creation of exact missing data-root directories, health-check timeout, and build behavior; provide useful defaults only where safe.
- Validate Docker and Compose availability, requested paths, filesystem permissions, and configuration before changing state.
- Be safe to rerun: reuse existing volumes and account state; never remove persistent volumes or recursively change ownership/permissions of arbitrary directories.
- When no administrator exists, require an interactive TTY and invoke the in-container bootstrap securely. Do not accept passwords as script arguments, environment values, or logged output.
- If no administrator exists and secure interactive bootstrap is unavailable or fails, stop without starting an unauthenticated service.
- Start the service only after configuration and bootstrap succeed; wait for the configured health check and report failure if it does not become healthy.
- Do not mount the Docker socket or host account files.

## File layout

- `websrv/docker-setup.sh` — configurable operator workflow.
- `websrv/docker-compose.yml` — matching variables, service mounts, and health behavior.
- `test/` — shell-level tests or safe test doubles for argument validation, rerun behavior, and fail-closed bootstrap/health paths.
- `websrv/README.md` — usage examples and supported options (P9-T07 owns final guide).

## Security and safety rules

- Never print, store, or pass administrator passwords through arguments, environment variables, or logs.
- Never run `docker compose down -v` or any volume-pruning command.
- Any directory creation is limited to the exact explicitly requested paths; no recursive chown/chmod of operator-selected roots.
- Quote all path arguments and invoke subprocesses without `eval` or shell-composed command strings.

## Acceptance criteria

- Rerunning setup preserves account/profile/home/collection volumes and existing external data.
- Missing prerequisites, invalid roots, unavailable TTY, failed bootstrap, and failed health checks produce non-zero status and actionable English diagnostics.
- No unauthenticated service is started when first-admin setup is incomplete.
- `shellcheck websrv/docker-setup.sh` passes; script tests use temporary directories and command doubles.

## Verification

- Focused setup/runtime/account/workflow tests: 16 passed.
- `shellcheck websrv/docker-setup.sh` and `bash -n websrv/docker-setup.sh` — passed.
- `git diff --check` and Python compileall for the changed runtime modules — passed.
- Real setup-script acceptance used a unique temporary Compose project, four named volumes, two separate temporary bind roots, and generated disposable administrator credentials entered only at the secure in-container prompt. Setup started a healthy service.
- A noninteractive rerun reused the same container and all four volume names; temporary catalog/photo sentinel files remained byte-for-byte unchanged.
- A separate empty-state no-TTY run exited with the expected interactive-terminal error before creating a service container.
- `shellcheck websrv/docker-setup.sh`, `bash -n websrv/docker-setup.sh`, and `git diff --check` — passed.
- Focused setup/account/runtime/logger tests: 29 passed.
- `./test/run.sh --skip-install` — 10 system tests and 510 unit/regression tests passed; the unit/regression run reported 42 warnings.

## Implementation result

**Status:** Done.

Added `websrv/docker-setup.sh` with configurable data roots, Compose file/project, optional exact root creation, health timeout, and build behavior. It validates prerequisites and disjoint roots, checks the Compose model, builds when requested, inspects active administrator state, requires an interactive in-container bootstrap when needed, starts the service only after bootstrap, and waits for health. It contains no password input/transport and no volume deletion/pruning commands.

The runtime initializes `mounts.json` atomically from the explicit catalog/photo mounts before WSGI loads, and fails closed if a persisted inventory differs from deployment configuration. Operator account listing reports whether an administrator credential is active. Mocked and real isolated-Compose checks cover healthy startup/rerun, volume reuse, no-TTY first-run refusal, overlapping roots, health timeout, and untouched external sentinel files.
