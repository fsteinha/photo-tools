# P10-T04 Implementation Plan — Docker Permission Assistance

**Work-plan status:** Done

**Requirements:** FR-017, FR-019, NFR-010, NFR-012

**Dependencies:** P9-T10 (existing deployment entry point); P10-T03 (directory modes and operator manual)

## Goal and scope

Check Docker daemon access before creating host data directories or beginning
the image build. When the default rootful Docker socket returns a permission
denial, explain the cause and offer an interactive, opt-in way to add the
current account to the `docker` group.

Docker group membership grants root-equivalent control over the host. The
setup script must warn the operator, make no permission change without an
explicit affirmative response, and stop after an approved group change so the
operator can start a fresh login session before retrying deployment.

## Planned behavior

- Run a read-only Docker daemon access check after argument/prerequisite
  validation and before `prepare_data_roots`, Compose configuration, build,
  bootstrap, or service startup.
- Distinguish permission denial on `/var/run/docker.sock` or
  `/run/docker.sock` from a stopped daemon, invalid context, or other Docker
  errors. Do not offer group modification for unrelated failures.
- For the recognized socket permission error, report the socket problem and
  warn that `docker` group membership is effectively root access.
- Prompt only when stdin and stdout are terminals. Default to no.
- On affirmative response, verify that the `docker` group exists and the
  current account is not already a member. Use `sudo usermod -aG docker
  <current-user>` when running interactively without `SUDO_ASKPASS`; use
  `sudo -A` only when `SUDO_ASKPASS` is configured. Do not invoke `chmod` on
  the socket or modify groups for another account.
- If account records include `docker` but the current process groups do not,
  recommend `newgrp docker` or a fresh login. If both include the group,
  advise checking socket permissions and Docker context instead of trying to
  add the user again.
- If membership is updated, do not continue deployment or create data roots.
  Tell the operator to log out/in or restart the terminal, then rerun the
  command.
- If declined, noninteractive, already a member, or unable to run the
  privileged operation, fail with actionable instructions and no deployment
  side effects.

## Tests

- Use a Docker command double to simulate socket permission denied and other
  daemon errors.
- Cover prompt decline and noninteractive failure; verify no `sudo`, directory
  creation, image build, or service start occurs.
- Use a pseudo-terminal plus a `sudo` command double to cover approval,
  confirming terminal-based `sudo` fallback, configured `sudo -A`, and
  stop-before-deployment behavior.
- Cover missing `docker` group and already-member cases without changing the
  real host account or group database, including stale-shell and active-group
  diagnostics.
- Keep all test roots and command logs under pytest temporary directories.

## Acceptance criteria

- Docker access is checked before any data-root creation or Compose build.
- Only a recognized permission denial on the default rootful socket offers
  group setup; other Docker failures are reported without changing access.
- Group modification requires an interactive affirmative answer and an
  explicit root-equivalent access warning.
- Accepted group modification uses the configured interactive sudo path,
  never changes socket mode, and exits before deployment with fresh-login
  instructions.
- ShellCheck, Bash syntax, focused setup tests, the full test suite, and
  `git diff --check` pass.

## Verification

Implemented the preflight Docker daemon check and interactive permission
assistance. The script recognizes permission denial on `/var/run/docker.sock`
or `/run/docker.sock`, warns about root-equivalent Docker-group access, and
asks before changing group membership. It uses terminal-based
`sudo usermod -aG docker <current-user>` by default and uses `sudo -A` only
when `SUDO_ASKPASS` is configured. It stops after a successful group change
and instructs the operator to start a fresh login session. No directory
creation, build, bootstrap, or service start occurs before daemon access
succeeds.

- Nine new permission-path tests cover noninteractive denial, declined and
  approved prompts, group membership already present, missing Docker group,
  stale-shell versus active-process group diagnostics, unrelated daemon
  errors, `sudo` failure, and both terminal/askpass sudo paths.
- Focused setup tests: 27 passed.
- Full test gate: 10 system tests and 537 unit/regression tests passed; the
  unit/regression suite reported 44 warnings.
- `bash -n`, ShellCheck, `git diff --check`, and documentation whitespace
  checks passed.
- The actual noninteractive setup command was run against the current socket
  denial; account membership and active-process groups were distinguished,
  `newgrp docker` guidance was printed, and setup stopped before provisioning
  or build. No group or socket permissions were changed. PTY tests verify
  terminal behavior without invoking real sudo or modifying host groups.
