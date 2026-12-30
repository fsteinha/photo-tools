# P10-T02 Implementation Plan — Explicit Existing Data Roots

**Work-plan status:** Done

**Requirements:** FR-018, NFR-010, NFR-011

**Dependencies:** P9-T10 (existing deployment entry point); P10-T01
(shared directory-mode parsing)

## Goal and scope

Define and implement mutually exclusive base-directory and explicit-directory
modes for `websrv/docker-setup.sh`. In explicit-directory mode the operator
provides both catalog and photo paths, and the script verifies that each path
already exists as a directory. This mode must not create missing directories.

## Planned command-line behavior

- Explicit mode accepts `--catalog-root DIR` and `--photo-root DIR`; both are
  required together.
- The same paths may continue to be provided through the existing
  `PHOTO_TOOLS_CATALOG_ROOT` and `PHOTO_TOOLS_PHOTO_ROOT` environment
  variables.
- `--data-root` cannot be combined with either explicit root option or root
  environment variable.
- Explicit mode resolves both paths and retains the current checks that the
  roots are distinct and neither contains the other.
- Missing paths, files in place of directories, conflicting flags, or only
  one explicit root must fail before building or starting the service.
- Preserve the current `--create-data-roots` exact-path behavior as a
  backwards-compatible legacy option. Document it separately from the two
  preferred modes; do not change its behavior in this phase.
- Never infer or silently switch modes based on path existence.

## Compatibility and safety

- Existing invocations using `--catalog-root`, `--photo-root`, environment
  variables, and optionally `--create-data-roots` must remain functional.
- The preferred explicit-directory mode must not call `mkdir` or otherwise
  mutate the supplied roots.
- Input validation must complete before account bootstrap or service startup.
- Password handling, named-volume reuse, health checks, and no-volume-delete
  behavior remain unchanged.

## Acceptance criteria

- Both existing roots are accepted and canonicalized.
- Either missing root, an incomplete pair, overlapping roots, or a mode
  conflict fails with an actionable error and no service startup.
- Explicit mode leaves sentinel files and directory metadata unchanged.
- The legacy exact-root creation behavior has a regression test and clear
  migration/compatibility documentation.
- ShellCheck, Bash syntax checks, and focused setup tests pass.

## Verification

Implemented and verified the explicit-directory mode contract. The two
existing root paths are required as a pair, missing paths are not created
unless the backwards-compatible `--create-data-roots` option is present, and
base-directory inputs are rejected when combined with CLI or environment
root inputs. Existing environment-variable configuration remains supported.

- New setup-script tests: 7 passed for missing paths, incomplete pairs, mode
  conflicts, environment roots, legacy creation, and preservation of explicit
  root contents.
- Focused setup tests: 15 passed.
- `bash -n websrv/docker-setup.sh`, ShellCheck, and `git diff --check`: passed.
- Full test gate: 10 system tests and 525 unit/regression tests passed; the
  unit/regression suite reported 41 warnings.
