# P6-T03 Implementation Plan — CSRF Protection and HTTPS at the Deployment Boundary

**Work-plan status:** Done

**Requirements:** NFR-001, NFR-005, NFR-007

**Dependencies:** P6-T01 (Flask app), P6-T02 (sessions — CSRF token is bound to the session). No Phase 6 task depends on a later task.

## Goal and scope

Add request-integrity protection and deployment-boundary HTTPS enforcement:

- `src/websrv/csrf.py` — synchronizer-pattern token issuance and validation:
  - Token generated per session, stored server-side (never in the client payload), bound to the session ID.
  - Hidden `csrf_token` field in every state-changing form; JSON API clients pass the token via header `X-CSRF-Token` (or `csrf` form field).
  - `before_request` validation on all `POST`/`PUT`/`DELETE`/`PATCH` (and equivalent unsafe methods); missing, mismatched, or expired token → `400`/`403` with a generic error.
  - GET requests remain unaffected (safe methods).
- HTTPS at the deployment boundary:
  - Application sets secure cookie flags and `SESSION_COOKIE_SECURE`, `SECURE_PROXY_FIX`, HSTS header, and `PREFERRED_URL_SCHEME = https`.
  - The compose deployment (P6-T01) places the service behind a TLS-terminating proxy/ingress (documented; out of scope to run certifi/certbot in this task); plain-HTTP deployments are rejected at the deployment level, logged, and visibly warned.
  - TLS termination and certificate management remain deployment concerns, not app code.
- Out of scope: template/route changes (P6-T06/Phase 7), real certificate provisioning (operator flow).

## File layout

- `src/websrv/csrf.py` — token creation, extraction (form/header), validation.
- `test/test_csrf.py` — focused tests (Flask test client; throwaway `tmp_path` workspace).

## Contract

| Artifact | Meaning |
|---|---|
| `issue_csrf_token(session)` | Returns token; stored server-side for the session. |
| `validate_csrf(request)` | Returns `True`/`False`; called by before-request hook. |
| Safe methods (`GET`, `HEAD`, `OPTIONS`, `TRACE`) | Pass through unchanged. |
| Unsafe methods | Require a valid token; else `400`/`403` with a generic response (no sensitive detail). |

## Storage and file behavior

- Tokens are ephemeral (per session); no disk persistence.

## Security and compatibility rules

- Token comparison is constant-time; tokens have no correlation to session contents beyond an opaque ID.
- Token never appears in logs, error responses, or session data.
- CSRF failures never reveal internal details (no session IDs, no paths).
- HSTS and secure cookies are set unconditionally on HTTPS-reachable responses.

## Acceptance criteria

- Every state-changing method is rejected without a token; GET requests still pass.
- Valid token + valid session succeeds; expired/mismatched token is rejected.
- `test/test_csrf.py` passes via `pytest` in a throwaway workspace.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_csrf.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented: `src/websrv/csrf.py` (HMAC-derived per-session tokens, constant-time validation, `register_csrf` before-request guard that rejects unsafe methods without a valid token — auth lifecycle endpoints `/login` and `/logout` are exempt to avoid a chicken-and-egg chicken-and-egg problem), `create_app(..., strict_https=True)` (secure cookies, `PREFERRED_URL_SCHEME=https`, HSTS header).

Verification: `test/test_csrf.py` (8 tests) passes; full suite `325 passed`.
