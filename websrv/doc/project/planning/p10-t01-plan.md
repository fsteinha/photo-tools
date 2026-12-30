# P10-T01 Implementation Plan — Base-Directory Provisioning

**Work-plan status:** Done

**Requirements:** FR-018, NFR-010, NFR-011

**Dependencies:** P9-T10 (existing deployment entry point)

## Goal and scope

Extend `websrv/docker-setup.sh` with a simple base-directory mode. The operator
supplies one host directory; the script creates the catalog and photo bind
directories beneath it. Keep this as an extension to the existing setup
script, not a second deployment entry point.

The base directory contains:

```text
<data-root>/
├── catalogs/
└── photos/
```

Docker Compose remains responsible for creating and managing the separate
`accounts`, `profiles`, `collections`, and `home` named volumes.

## Planned command-line behavior

- Add `--data-root DIR` as the single input for this mode.
- Create the base directory when needed, then create only its `catalogs/` and
  `photos/` children.
- Resolve the resulting paths to canonical absolute paths and pass them to
  Compose through the existing catalog/photo root configuration.
- Make reruns idempotent: existing directories and contents are reused
  without clearing, moving, recursively changing ownership, or changing
  permissions.
- Reject invalid paths, symlink escapes from the selected base directory,
  and conflicting input modes before building or starting the service.
- Keep account bootstrap, volume lifecycle, health checks, and password
  handling unchanged.

## Safety constraints

- Directory creation is limited to the requested base and its two documented
  child paths.
- Do not run recursive `chown`/`chmod`, delete files, or prune Docker volumes.
- Existing `catalogs` or `photos` entries that are symlinks or non-directories
  must fail with an actionable diagnostic; do not follow a symlink outside
  the chosen data root.
- Reject the filesystem root itself as a data root before creating child
  directories.
- Use only temporary directories in tests and isolated roots in deployment
  acceptance.

## Acceptance criteria

- `--data-root DIR` creates the base, `catalogs/`, and `photos/` when absent.
- A rerun preserves sentinel files in existing catalog/photo directories.
- Symlink and non-directory child-path cases fail without touching targets.
- Invalid input exits non-zero before service startup and reports the failing
  path without exposing secrets.
- `shellcheck websrv/docker-setup.sh`, `bash -n websrv/docker-setup.sh`, and
  focused setup tests pass.

## Verification

Implemented `--data-root DIR` in `websrv/docker-setup.sh`. The script creates
the requested base directory and only its `catalogs/` and `photos/` children,
rejects symlinked/non-directory children, and preserves existing contents on
reruns. Follow-up root-safety coverage also rejects the filesystem root as a
data-root target.

- New setup-script tests: 4 passed for creation, rerun preservation, symlink
  rejection, and non-directory rejection.
- Focused setup tests: 8 passed.
- `bash -n websrv/docker-setup.sh` and `shellcheck websrv/docker-setup.sh`:
  passed.
- Full test gate: 10 system tests and 518 unit/regression tests passed; the
  unit/regression suite reported 42 warnings.
- `git diff --check`: passed.
