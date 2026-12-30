# P9-T08 Implementation Plan — Release Test and Regression Gate

**Work-plan status:** Done

**Requirements:** FR-007, FR-008, NFR-006, NFR-008

**Dependencies:** P9-T01 through P9-T07 and P9-T10 implementation work; run after any integration fixes.

## Goal and scope

Run the repository's focused web/tool suites and complete project test harness as a release gate. Add or update only regression tests for concrete gaps found during Phase 9; do not duplicate existing coverage or weaken assertions to obtain a green run.

## Verification matrix

- Auth/session/CSRF and profile setup.
- Listing/tree, collections, tags, export, and upload behavior using temporary workspaces.
- Job lifecycle, owner-only status, bounded diagnostics, timeouts, and cleanup.
- Docker configuration, first-admin setup, and persistent state using isolated resources when Docker is available.
- Legacy config/photo-root behavior and normal CLI workflows.
- Script checks for any added Bash files, including `shellcheck`.

## Test safety

- Follow `AGENTS.md`: run tests through `./test/run.sh` and use throwaway workspaces.
- Never run tests against the real photo workspace or operator Docker volumes.
- Do not install/restore dependencies unless a changed manifest or a missing-dependency failure requires it.

## Acceptance criteria

- Focused suites and the full `./test/run.sh --skip-install` invocation pass.
- Any Docker-dependent checks use a unique test project and temporary bind roots.
- Test totals and meaningful environment limitations are recorded in the master implementation plan; failures are fixed rather than marked as non-blocking without justification.

## Verification

- `./.photo_tool_env/bin/python -m pytest test/test_auth.py test/test_container_runtime.py test/test_runner.py test/test_logger.py test/test_websrv_deployment_config.py -q` — 37 passed.
- `./test/run.sh --skip-install` — 10 system tests and 514 unit/regression tests passed; the regression suite reported 42 warnings and no failures.
- `shellcheck websrv/docker-setup.sh`, `bash -n websrv/docker-setup.sh`, and `git diff --check` — passed.
- The Docker acceptance used a unique temporary Compose project, four project-owned volumes, and disposable external roots. It passed after the single-process session-routing correction; the documented tar backup/restore commands also passed with throwaway volumes and roots.
- All test workspaces, Docker volumes, and bind roots were temporary. No production photo/catalog workspace or operator Compose project was used.

## Implementation result

**Status:** Done.

The final release gate passes after fixing installed CLI-tool discovery,
preserving container stderr logging in child processes, and constraining
Gunicorn to one threaded worker process so in-memory sessions are not split
across workers. Focused and full test results are recorded above.
