# P9-T07 Implementation Plan — Operator Deployment and Data Lifecycle Documentation

**Work-plan status:** Done

**Requirements:** FR-003, FR-012, NFR-001, NFR-002, NFR-003, NFR-008

**Dependencies:** P9-T04 deployment contract, P9-T05 account lifecycle, P9-T06 persistence verification, and P9-T10 setup-script interface.

## Goal and scope

Provide complete operator-facing instructions for preparing, deploying, operating, upgrading, backing up, restoring, and safely removing the service.

## Documentation requirements

- Prerequisites and supported Docker/Compose versions.
- Configurable catalog/photo host roots, bind-mount behavior, permissions, and storage requirements.
- First run, secure first-admin bootstrap, normal start/stop, health checks, and safe reruns.
- Persistent volume inventory and separation from external catalog/photo data.
- Backup/restore steps covering account state, homes, profiles/configs, collections, and external data with consistent ownership and permissions.
- Upgrade/recreate behavior, session invalidation, and data-retention/purge warnings.
- Logging, troubleshooting, limits, and recovery from incomplete setup or failed health checks.
- Explicit warnings against default passwords, public unauthenticated startup, deleting persistent volumes, or putting photos/databases in the image.

## File layout

- `websrv/README.md` — short entry point to the manual.
- `docs/webserver-manual.md` — complete operator instructions.

## Acceptance criteria

- Every documented command and option matches the actual Compose/setup-script interface.
- Backup and restore instructions are testable on throwaway volumes and external roots.
- The guide distinguishes container-local user data from externally mounted photo/catalog data.
- No documentation suggests storing passwords in shell history, command arguments, environment variables, or logs.

## Verification

- Cross-checked documented setup options and account subcommands against
  `websrv/docker-setup.sh`, `src/websrv/account_admin.py`, and the Compose
  configuration.
- Followed the documented first-run/profile/collection workflow and verified
  that the guide's restart and recreation statements match isolated P9-T06
  acceptance.
- Exercised the documented tar backup/restore commands on four throwaway named
  volumes and separate temporary catalog/photo roots; verified all six
  restored fixtures and removed only the test resources.
- Confirmed the guide distinguishes container-local state from external
  bind-mounted data, requires secure password prompts, preserves volume
  ownership metadata, warns against routine volume deletion, and avoids
  insecure public HTTP exposure.
- Checked the README link and manual command examples against the actual
  scripts and Compose options; `git diff --check` passed.

## Implementation result

**Status:** Done.

Created `docs/webserver-manual.md` as the complete operator guide for
prerequisites, host permissions, first deployment, profile setup, everyday
browser use, account administration, lifecycle/upgrade, health/logging,
consistent backup, isolated restore, troubleshooting, and safe removal.
Reduced `websrv/README.md` to a short introduction and link to the manual. The
instructions use the actual setup/Compose interfaces and explicitly protect
passwords, persistent volumes, and external photo/catalog data.
