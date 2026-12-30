# P9-T11 Implementation Plan — Docker Validation Environment

**Work-plan status:** Done

**Requirements:** FR-003, FR-017, NFR-002, NFR-003, NFR-010

**Dependencies:** None. This is an environment prerequisite for P9-T04, P9-T05, P9-T06, and P9-T10 runtime acceptance.

## Goal and scope

Provide a dedicated, isolated Linux runner on which the deployment and persistence acceptance tasks can be executed. This task prepares the environment only; it must not use production photos, catalogs, accounts, or Docker volumes.

## Required preparation

- Provide Docker Engine with a running daemon, Docker Compose v2, and Buildx on the same host/workspace that contains this repository.
- Ensure the operator can run Docker commands without interactive privilege escalation after starting a fresh login session.
- Ensure the runner can pull the Docker base image and install the Dockerfile build dependencies.
- Provide enough Docker disk space and a free loopback port for the configured web service.
- Allow creation and removal of a uniquely named temporary Compose project, its own named volumes, and temporary host bind directories.
- Provide an interactive terminal for first-admin bootstrap tests. Passwords must be entered only at the secure in-container prompt.
- Prepare two separate temporary directories for catalog and photo bind mounts. They must not be production data or contain valuable files.

## Safety constraints

- Prefer a disposable VM or isolated CI runner. Do not use a production Docker context or an existing operator Compose project.
- Do not run volume-pruning commands or remove volumes whose names/project ownership have not been verified.
- The acceptance tasks must use a unique project name and generated temporary roots; cleanup is restricted to those exact resources.
- Never send passwords, account hashes, or private host paths to logs or task reports.

## Acceptance criteria

- `docker info` succeeds and identifies the intended runner/context.
- `docker compose version` reports a supported Compose v2 installation, and Buildx can build images.
- The Docker daemon can pull the project's base image and build from a disposable context.
- Separate temporary bind roots and a uniquely named temporary Docker volume can be created and removed.
- The test operator confirms that only temporary bind roots, project-specific volumes, and the loopback test port will be used.
- An interactive terminal is available for the first-admin bootstrap test.
- Record only Docker/Compose versions, runner readiness, and any resource constraints in the work plan.

## Verification and handoff

## Runner preparation and current result

- Installed Docker Engine 29.10.2, Docker Compose 5.8.1, and Docker Buildx 0.39.1. The daemon is active; `docker info`, Compose, and Buildx succeed under a fresh process for the enrolled user.
- Pulled `python:3.12-slim` and completed a disposable Buildx image build from stdin; removed the probe image afterward.
- Verified separate temporary catalog/photo bind roots are writable and cleaned up, and created/inspected/removed a uniquely named temporary Docker volume.
- Confirmed loopback port 8000 is available. The host filesystem has 135 GB free and temporary storage has 16 GB available.
- The newly installed default Docker context had no containers or volumes before the probe. No production photo/catalog data or application Compose project was used.
- The account was added to the `docker` group. The operator confirmed that a refreshed interactive VS Code terminal can run `docker info`, `docker compose version`, and `docker buildx version` directly. Docker group membership grants root-equivalent control.
- The operator confirmed the interactive terminal is available for P9-T10 bootstrap testing. No password was entered or logged during P9-T11.

The runner prerequisite is complete. Continue with P9-T04 Compose model/build validation, P9-T05 container/PAM privilege-boundary checks, P9-T10 setup/bootstrap/health checks, and P9-T06 restart/recreation persistence tests. Then complete P9-T07 operator documentation, P9-T08 release tests, and P9-T09 final review.
