# P9-T05 Implementation Plan — Least-Privilege Runtime and Account Boundary

**Work-plan status:** Done

**Requirements:** FR-001, FR-003, NFR-001, NFR-002, NFR-003, NFR-004

**Dependencies:** P0-T03/P0-T04 decisions; P9-T04 runtime configuration; P9-T11 Docker validation environment.

## Goal and scope

Verify and complete the privilege separation required for container-local Linux accounts while keeping the web process unprivileged. The runtime must support PAM-backed authentication and administrator-only account provisioning without granting Flask broad root capability.

## Work items

- Define and implement the narrow account/authentication helper boundary required by the selected container base image.
- Keep first-admin creation and account maintenance as in-container operator commands, not unauthenticated web endpoints.
- Restore persisted account identities before dropping privileges where the chosen account-state design requires it.
- Restrict account state to its protected volume and collection/profile/home access to the intended service/user identities.
- Confirm stable UID/GID assignment and avoid reusing UIDs while associated persistent data remains.
- Document any narrowly scoped elevated helper and its exact allowed operations; reject a design that runs Gunicorn/Flask as root.

## File layout

- `websrv/Dockerfile`, `websrv/pam/photo_auth.c`, and `websrv/photo-tools.pam` — restricted PAM helper build/configuration and privilege drop.
- `websrv/docker-compose.yml` — explicit persistent volumes, service identity, and health-check user.
- `src/websrv/account_admin.py`, `src/websrv/container_runtime.py`, `src/websrv/pam_auth.py`, and `src/websrv/wsgi.py` — account persistence, startup, authentication, and app wiring.
- `test/` — isolated account bootstrap/auth boundary tests.

## Security rules

- Never mount host account databases or the Docker socket.
- Never pass passwords in command arguments, environment variables, logs, or persistent application state.
- No default administrator or password; web requests cannot create the first administrator.
- Health checks and ordinary requests must run under the unprivileged service identity.
- The setuid helper accepts one username, reads the password only from stdin, permits only managed-range UIDs, and returns a generic failure message.
- A locked account does not count as an active administrator; the final active administrator cannot be disabled or removed.

## Acceptance criteria

- The running web process has a non-root UID and only required filesystem capabilities.
- Authentication verifies container-local accounts through the isolated helper; failures are generic and do not enumerate users.
- First-admin creation is operator-only, interactive/secure, and fails closed if it cannot complete.
- Tests cover privilege-boundary configuration and account/auth failure paths without modifying host users.

## Verification

- Focused runtime/account/PAM/deployment tests: 18 passed.
- `./.photo_tool_env/bin/python -m compileall -q src/websrv/account_admin.py src/websrv/container_runtime.py src/websrv/pam_auth.py src/websrv/wsgi.py` — passed.
- The PAM helper compiled with `gcc -O2 -Wall -Wextra -Werror -fstack-protector-strong`; a system UID was rejected without invoking PAM authentication.
- `photo-account --help` — passed after editable installation of the updated package entry point.
- `./test/run.sh --skip-install` — 10 system tests and 501 unit/regression tests passed; the latter reported 44 warnings.
- Built and started the application using a unique temporary Compose project, four project-owned named volumes, and two disposable bind roots; the service became healthy after interactive first-admin bootstrap.
- Inspected PID 1 in the running container: effective UID/GID 10001, no supplementary groups, and zero effective capabilities. Confirmed the container is not privileged and has only the expected persistent state volumes and explicit catalog/photo bind mounts; no Docker socket or host account files are mounted.
- Confirmed `/usr/local/bin/photo-auth` is root-owned, group-restricted (`0:10001`, mode `4750`), accepts the bootstrapped managed account through PAM, rejects an incorrect password, and rejects a system UID.
- Started a separate empty-volume deployment; it exited before serving HTTP with the expected missing-administrator error.
- Fixed a container-only startup failure discovered by runtime validation: `lib.notification` tried to create `photo-tools.log` in root-owned `/app`. `PHOTO_TOOLS_LOG_FILE` now supports `stderr`, selected by Compose; the existing CLI file-log default remains unchanged. Added a subprocess regression test.
- Focused account/PAM/runtime/deployment/setup/logger tests: 29 passed.
- `./test/run.sh --skip-install` — 10 system tests and 510 unit/regression tests passed; the latter reported 44 warnings.
- After the wheel asset and child logging changes, rebuilt the image and used
  the isolated P9-T06 lifecycle acceptance to revalidate secure administrator
  bootstrap/login, profile setup, packaged child-tool invocation, restart, and
  account restoration after container recreation. Final review also constrained
  Gunicorn to one threaded process so process-local sessions remain usable.

## Implementation result

**Status:** Done.

Added protected persistent account-state storage with strict schema/permission checks, stable managed UID/GID allocation, operator-only interactive bootstrap/create/reset/disable/remove/list commands, and account restoration before privilege drop. Startup fails closed without an active administrator and launches Gunicorn through `setpriv` as UID/GID 10001. Authentication uses a small root-owned, `photo`-group-restricted setuid C helper that reads passwords from stdin and authenticates through the `photo-tools` PAM policy; Flask uses it without exposing account-management endpoints. Added unit/configuration coverage for account-state validation, locked-admin behavior, startup refusal, privilege drop, helper failure paths, and deployment wiring.

The focused and complete suites pass, and real container/PAM acceptance succeeded using only disposable test state. The restricted authentication helper is exercised by the unprivileged application UID; no host accounts, production roots, Docker socket, or persistent operator resources were used.
