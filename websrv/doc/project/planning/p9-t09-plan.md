# P9-T09 Implementation Plan — Final Safety, Compatibility, and Release Review

**Work-plan status:** Done

**Requirements:** FR-001, FR-006, FR-015, FR-016, NFR-001, NFR-002, NFR-004, NFR-005, NFR-006, NFR-007

**Dependencies:** P9-T01 through P9-T08 and P9-T10; perform against the release candidate after fixes and tests.

## Goal and scope

Complete a documented release-readiness review across migration compatibility, credentials, mount boundaries, request validation, subprocess handling, job isolation, archive safety, and operational failures. This is a checklist-driven project review, not a substitute for the focused implementation/tests in earlier tasks.

## Review checklist

- Legacy configs and stored photo paths retain the documented compatibility behavior.
- Database/photo paths are constrained to configured mounts; symlink and traversal cases fail closed.
- No password/session secret is stored or emitted in logs, CLI arguments, environment variables, diagnostics, or browser responses.
- Every protected profile, collection, image, and job operation enforces authorization server-side.
- Subprocesses use argument arrays, bounded timeouts/output, and explicit configs; errors remain safe and actionable.
- Upload limits, staging cleanup, EXIF-less reporting, export size limits, archive entry naming, and cleanup match documented contracts.
- Docker image and Compose configuration contain no photo/catalog data, Docker socket, or host account files.
- First-admin bootstrap and setup failures do not start an unauthenticated service or claim success.
- Setup/recovery documentation matches actual behavior and does not recommend destructive volume operations.

## File layout

- `websrv/doc/webserver-implementation-plan.md` — release evidence and any remaining blockers.
- Existing implementation, tests, and `websrv/README.md` — update only for concrete findings and their resolution.

## Acceptance criteria

- Each checklist item has evidence or a concrete follow-up blocker; no unresolved high-impact safety or compatibility gaps remain at release.
- Findings are reproducible and assigned to an implementation/test task before release.
- The final outcome and residual limitations are explicit in the master plan.

## Verification

- **Legacy compatibility:** Existing-config and legacy photo-root cases passed
  in `test/test_config.py`, `test/test_profile_tool.py`, and the complete
  suite.
- **Mount and path boundaries:** Profile setup uses configured mount IDs and
  normalized relative paths; traversal, symlink, and mount-escape rejection
  are covered by `test/test_profile_tool.py` and setup tests.
- **Credentials and sessions:** PAM/account tests, logger tests, wrong-password
  generic responses, and the real bootstrap/login lifecycle passed. Session
  state remains ephemeral; real restart and recreation invalidated old cookies.
- **Authorization:** Cross-user/profile API and collection/job denial,
  revocation, and CSRF tests passed in `test/test_websrv_authorization_acceptance.py`
  and `test/test_web_security.py`.
- **Subprocesses and errors:** `test/test_runner.py` covers bounded execution,
  output, timeouts, argument arrays, and malformed envelopes. The installed
  wheel was extracted to a temporary directory and its default runner resolved
  the packaged collections tool.
- **Uploads and archives:** Full tests cover size/filename validation, staging
  cleanup, EXIF-less results, export limits, archive names, and failure
  cleanup.
- **Deployment/bootstrap:** Compose/image boundary tests and real isolated
  Compose acceptance confirmed separate persistent and external storage,
  successful operator bootstrap, and persistent account/profile/collection/
  home data. The image contains no host data, host account files, or Docker
  socket mounts.
- **Operations/recovery:** The operator guide was checked against the actual
  setup/account/Compose interfaces; its tar backup/restore steps passed against
  four disposable volumes and separate external roots.
- **Review finding fixed:** Gunicorn used two processes while sessions and the
  login limiter were process-local. Runtime now uses one `gthread` process
  (four configurable threads by default), session/rate-limit state is
  synchronized, and startup rejects multiple workers. The restriction and
  scaling limitation are documented.
- `./test/run.sh --skip-install` — 10 system tests and 514 unit/regression
  tests passed; 42 warnings, no failures. Focused runtime/auth/runner/logger/
  deployment tests: 37 passed. ShellCheck, Bash syntax, and `git diff --check`
  passed.
- The final real Compose persistence run used only a unique test project,
  temporary volumes, and disposable catalog/photo roots, all of which were
  removed after verification.

## Review outcome

**Status:** Done. No unresolved high-impact compatibility, authorization,
mount-boundary, subprocess, archive, or deployment blockers were found. The
single-worker-process requirement is an explicit current scaling limitation;
multi-process deployment requires a shared session/rate-limit backend before
it can be enabled.
