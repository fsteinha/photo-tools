# P9-T06 Implementation Plan — Persistence Across Restart and Recreation

**Work-plan status:** Done

**Requirements:** FR-003, FR-012, NFR-002, NFR-003, NFR-006

**Dependencies:** P9-T04 deployment mounts, P9-T05 account/runtime permissions, and P9-T11 Docker validation environment.

## Goal and scope

Demonstrate that application-managed state survives both service restart and container recreation while catalog/photo data remains on external storage and is not altered by lifecycle operations.

## Required scenarios

- Create a container-local account, profile/config, collection, and representative catalog/photo fixture.
- Restart the service and verify the account, profile, collection, and external files remain usable.
- Recreate the container using the same dedicated persistent volumes and external bind mounts; verify the same state and stable UID ownership.
- Verify sessions are invalidated across container recreation and require reauthentication.
- Verify removing/recreating a container does not delete or rewrite persistent volumes or external database/photo roots.
- Exercise the documented backup/restore workflow against throwaway volumes and roots if supported by the deployment tooling.

## File layout

- `test/` — persistence integration test or an isolated deployment verification script with configurable Compose project and temporary roots.
- `websrv/README.md` — lifecycle steps and expected outcomes (P9-T07 owns final documentation).

## Safety constraints

- Use a unique temporary Compose project, named volumes, and temporary host bind roots for every test.
- Never use `docker compose down -v` against an existing/operator project; test cleanup may remove only the explicitly created temporary project resources.
- Confirm volume and bind-mount targets before any cleanup action.

## Acceptance criteria

- Account identity, home data, profile registry/config, and collections survive restart and container recreation.
- Sessions do not survive recreation.
- Catalog and photo fixtures remain outside the container and byte-for-byte unchanged except for explicit test operations.
- The persistence test can prove it is using only its generated temporary resources.

## Verification

- Rebuilt the deployment image after fixing installed-wheel tool lookup. The
  runner now resolves CLI scripts beside the installed `websrv` package and
  propagates the configured stderr logging mode to child tools. Focused runner,
  logger, and deployment tests: 20 passed.
- Used a unique temporary Compose project, four project-owned named volumes,
  and disposable catalog/photo bind roots. The acceptance created an
  administrator through the secure bootstrap prompt, created a profile and
  database, invoked the packaged collections CLI to create/list a collection,
  and wrote a marker in the user's persistent home.
- Confirmed `registry.json`, the profile config, collection, account UID/GID
  20000, and home marker survived service restart and `--force-recreate`.
  The container ID changed while the exact four named volumes remained
  unchanged.
- Confirmed old sessions returned HTTP 401 after restart and recreation;
  fresh login succeeded after each lifecycle operation.
- During the final review, corrected the runtime's process-local session model:
  Gunicorn now runs one `gthread` process with four default threads, and startup
  rejects multiple worker processes. Rebuilt the image and repeated the real
  persistence/session acceptance successfully with this final configuration.
- Hashed both external bind roots after the explicit profile/database setup
  operation; their contents remained byte-for-byte unchanged through restart
  and recreation.
- Cleaned up only the uniquely named temporary Compose project, its four
  project-owned volumes, and its temporary bind roots.
- Exercised the documented tar backup/restore procedure against four
  disposable volumes and separate catalog/photo roots; verified all six
  restored fixture contents and removed only the test volumes and roots.

## Implementation result

**Status:** Done.

Fixed the runtime packaging defect that made the collections CLI unavailable
from an installed wheel, and ensured the controlled child environment retains
the configured container stderr logging mode. Real restart/recreation
acceptance now demonstrates persistence for account identity, home data,
profile registry/config, and collections without modifying external catalog
or photo data. The backup/restore guide was also exercised using disposable
resources.
