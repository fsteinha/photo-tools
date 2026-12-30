# P9-T04 Implementation Plan — Docker Image and Runtime Configuration

**Work-plan status:** Done

**Requirements:** FR-003, FR-012, NFR-002, NFR-003

**Dependencies:** P0-T02/P0-T04 decisions, P6-T01 Docker foundation (complete), and P9-T11 Docker validation environment.

## Goal and scope

Finish the production Docker/Compose configuration so external photo/catalog storage and persistent application state have explicit, separate boundaries. The current Compose file defines persistent state volumes but still needs operator-configured catalog/photo bind mounts and a deployment contract suitable for the setup script.

## File layout

- `websrv/Dockerfile` — adjust runtime packages, entrypoint, or health check only as required by the accepted deployment design.
- `websrv/docker-compose.yml` — explicit configurable catalog/photo bind mounts, persistent volumes, least-privilege runtime settings, bounded temporary storage, and health check.
- `websrv/Dockerfile.dockerignore` — ensure local secrets, databases, photos, virtual environments, and test data cannot enter the root build context.
- `test/` — Compose/configuration validation tests if the repository has a suitable lightweight validation pattern.

## Deployment contract

- Build the application and CLI tools into the image; never copy database/photo data or mutable account/profile/collection state into image layers.
- Keep accounts, homes, profiles/configs, and collections on their dedicated persistent volumes as defined in the P0 decision record.
- Keep the disposable container root filesystem writable only for root-startup restoration of Linux account records; the web process runs with an unprivileged UID, and no persistent photo/application state belongs in that layer.
- Bind-mount operator-supplied catalog and photo roots at stable in-container paths, with only required read/write access.
- Keep the service port bound to the configured local/reverse-proxy boundary; do not publish an unauthenticated public listener by default.
- Do not mount the Docker socket, host `/etc/passwd` or `/etc/shadow`, or host home directories.
- Make deployment paths and relevant options configurable through Compose variables or the setup script; fail clearly when required roots are absent.

## Acceptance criteria

- Compose configuration parses with the supported Docker Compose implementation.
- Image build context contains application/runtime files only, not host photo/catalog data or secrets.
- All persistent and external data mounts are explicit and distinct; no database/photo path points into the container writable layer.
- Existing `/healthz` health check remains bounded and does not expose paths or secrets.

## Verification

- `docker compose config --format json` using separate temporary catalog/photo roots — passed; verified required persistent and external mounts resolve separately and the listener remains loopback-only.
- `docker compose build web` — passed; image `photo-tools-web` built successfully from a 997.51 kB context.
- `docker image inspect photo-tools-web` — confirmed bounded health check (2-second HTTP request timeout, 3-second health-check timeout, 30-second interval, three retries).
- `./.photo_tool_env/bin/python -m pytest test/test_websrv_deployment_config.py -q` — 3 passed.
- `./test/run.sh --skip-install` — 10 system tests and 509 unit/regression tests passed; the unit/regression run reported 44 warnings.

## Implementation result

**Status:** Done.

Added required operator-provided catalog/photo bind mounts at stable in-container paths, disabled automatic host-root creation, retained separate persistent state volumes, mounted user homes at `/home`, defaulted service publishing to loopback, and bounded `/tmp` with configurable tmpfs size. Replaced the ineffective context-level `websrv/.dockerignore` with Dockerfile-specific `websrv/Dockerfile.dockerignore`, excluding test, secret, database, and supported photo/archive data files. Added three deployment-boundary regression tests.

The Compose model, effective mount boundaries, loopback publishing, project image build, health-check configuration, focused deployment tests, and full test suite have all been verified on the P9-T11 runner.
