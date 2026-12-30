# P6-T01 Implementation Plan — Web Application and Deployment Configuration

**Work-plan status:** Done

**Requirements:** FR-001, FR-003, NFR-002, NFR-008

**Dependencies:** Phase 0 (Flask decision, Docker boundary, persistent volumes), Phase 2 (`ProfileRegistry`, `ProfileTool`, `ProfileConfigGuard`, `ProfileSetupService`). No Phase 6 task depends on a later task; this is the foundation.

## Goal and scope

Create the Flask web application skeleton and its deployment configuration:

- `src/websrv/app.py` — a Flask app factory `create_app(config)` returning a configured `Flask` instance. Unprivileged runtime; no database/photo mounts inside the image; no auth yet (T02).
- App configuration read from an explicit app-config object (not implicit defaults): session cookie settings (HttpOnly, SameSite=Lax, Secure enforced at the HTTPS boundary in T03), `MAX_CONTENT_LENGTH` (upload limit reserved for Phase 6/7), secret key management (per-process random secret; sessions do not survive restarts — P0-T04).
- `GET /healthz` — liveness/readiness endpoint with no data; no filesystem paths in the response.
- `websrv/Dockerfile` — Python 3.12-slim base, non-root runtime user, minimal system packages, installs the package and Flask, runs as gunicorn/waitress behind the app; no databases, photos, or user data baked in.
- `websrv/docker-compose.yml` — builds the image; mounts the P0-T04 volumes (`accounts`, `profiles`, `collections`, `home`) plus operator-configured `catalogs` and `photos` bind mounts; health check; no Docker socket, no `/etc/passwd`, no host home directories.
- `websrv/README.md` — deployment documentation: volume layout, first-run operator flow pointer (Phase 9/P0-T02), health-check usage, restart/recreate behavior.
- New dependency in `pyproject.toml`: `flask` (web runtime; keep the CLI baseline at Python 3.9+).

Out of scope (later tasks): login/sessions (P6-T02), CSRF (P6-T03), subprocess runner (P6-T04), authorization (P6-T05), routes (P6-T06), validation (P6-T07), UI templates (Phase 7), Docker setup script (operator-facing, per P0-T02; Phase 9).

## File layout

- `src/websrv/app.py` — `create_app()`, `HealthView`, app-config validation.
- `websrv/Dockerfile`, `websrv/docker-compose.yml`, `websrv/.dockerignore`, `websrv/README.md` — deployment.
- `test/test_web_app.py` — focused Flask test-client tests (throwaway `tmp_path` workspace; no real volume).

## Contract

- `GET /healthz` → `200` with a small JSON body `{"status": "ok"}` (no paths, no secrets).
- `create_app()` must not raise at import time; misconfiguration fails loudly with an actionable error.
- `MAX_CONTENT_LENGTH` default sized for Photo Tools uploads (10 MiB placeholder, tightened in P6-T06); missing/invalid config fails closed.

## Security and compatibility rules

- The Flask process runs unprivileged and never reads host account files.
- Secrets (session key, PAM helper credentials) are never in the image, templates, logs, or responses.
- Docker image contains no databases, photo files, or user data; all mutable state is via volumes.
- Existing Python 3.9+ CLI compatibility is preserved (Flask only imported lazily by the web app module).

## Acceptance criteria

- `create_app()` builds a working Flask instance pointing at explicit volumes; `/healthz` responds 200 without touching the filesystem.
- Dockerfile builds a minimal unprivileged image; compose file declares the P0-T04 volume layout and health check (no build/run required in tests).
- `test/test_web_app.py` passes via `pytest` in a throwaway workspace.
- No auth or routes exist yet; anything that would leak paths fails closed.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_web_app.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- `shellcheck`/`git diff --check` not applicable (no shell changes).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented: `src/websrv/app.py` (Flask app factory `create_app()` with explicit config, fail-closed validation, `/healthz` returning `{"status": "ok"}` with no paths or secrets), `src/websrv/wsgi.py` (WSGI entry point), `websrv/Dockerfile` (Python 3.12-slim, non-root UID 10001, gunicorn, healthcheck), `websrv/docker-compose.yml` (four persistent volumes, localhost-only port, healthcheck), `websrv/.dockerignore`, `websrv/README.md`, Flask dependency added to `pyproject.toml`.

Verification: `test/test_web_app.py` (7 tests) passes; full suite `306 passed` (`./test/run.sh --skip-install`).
