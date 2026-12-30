# P10-T03 Implementation Plan — Deployment Mode Tests and Documentation

**Work-plan status:** Done

**Requirements:** FR-017, FR-018, NFR-003, NFR-010, NFR-011

**Dependencies:** P10-T01 and P10-T02

## Goal and scope

Add complete regression and isolated deployment coverage for both preferred
directory modes, then document their use in the operator manual and setup
script help text. Keep the existing deployment and storage model explicit:
the script prepares the external catalog/photo bind roots, while Compose
manages persistent account/profile/collection/home named volumes.

## Test plan

- Exercise base-directory creation, idempotent rerun, preservation of sentinel
  files, symlink rejection, and non-directory conflicts.
- Exercise explicit-directory success, missing roots, incomplete inputs,
  overlapping roots, and proof that explicit mode does not modify paths.
- Exercise conflicts between `--data-root`, command-line root options, and
  root environment variables.
- Exercise the legacy `--create-data-roots` behavior.
- Use command doubles for argument and failure-path tests; validate the real
  Compose model with a unique project name and throwaway directories. Do not
  start containers as part of this directory-mode test.
- Confirm setup still invokes the existing administrator-bootstrap and
  health-check flow through its command-double tests. Container/volume
  lifecycle acceptance remains covered by Phase 9.
- Run ShellCheck, Bash syntax validation, the focused setup tests, and the
  full test runner using its temporary-workspace setup.

## Documentation updates

- Update `websrv/docker-setup.sh --help` with both preferred modes and their
  mutually exclusive inputs.
- Update `docs/webserver-manual.md` with examples for a single base
  directory and for two pre-existing directories.
- Show the generated directory layout and explain that `catalogs/` and
  `photos/` are host bind roots; account/profile/collection/home persistence
  remains in Docker named volumes.
- Document the retained legacy option and its compatibility status.
- Keep instructions in English and ensure examples never point to a real
  photo library by default.

## Acceptance criteria

- Both preferred modes pass throwaway-directory tests, and the real Compose
  model accepts their resolved roots without touching unrelated data or
  volumes.
- Regression tests prove explicit mode does not create missing paths and
  base-directory reruns preserve existing files.
- The operator manual and command help agree with the implemented CLI.
- Focused and full test suites, ShellCheck, Bash syntax validation, and
  `git diff --check` pass.

## Verification

Implemented and verified the Phase 10 directory modes, help text, and
operator documentation.

- Setup-script help, mode-conflict, and filesystem-root safety regressions
  pass; the suite now has 18 focused Docker setup tests.
- Compose model validation: `docker compose --file websrv/docker-compose.yml
  --project-name phase10-validation config --quiet` passed with temporary
  catalog/photo roots.
- `bash -n websrv/docker-setup.sh`, ShellCheck, `git diff --check`, and
  documentation whitespace checks passed.
- Full test gate: 10 system tests and 528 unit/regression tests passed; the
  unit/regression suite reported 41 warnings.
- A live container startup was not run: the Docker daemon socket denied access
  to the current user. The deployment script's service-startup/bootstrap path
  was exercised with command doubles, and isolated runtime acceptance remains
  recorded under P9-T10.
