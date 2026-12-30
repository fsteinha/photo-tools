# P6-T02 Implementation Plan — Container-Local Authentication, Sessions, Rate Limiting

**Work-plan status:** Done

**Requirements:** FR-001, FR-002, FR-003, NFR-001, NFR-003

**Dependencies:** P6-T01 (Flask app). No Phase 6 task depends on a later task.

## Goal and scope

Implement server-side authentication for the web app against container-local Linux accounts:

- `src/websrv/auth.py` — credential verification via a narrowly scoped in-container helper (`photo-auth` script, PAM-backed; never root; never reads host `/etc/passwd` or `/etc/shadow`). The Flask process invokes it via argument array (P6-T04), never through a shell, and never stores the password.
- `src/websrv/sessions.py` — server-side session creation/lookup/invalidation. Flask sessions are used only as an opaque ID cookie; the session record lives server-side (ephemeral, non-persistent — P0-T04). Idle expiry (default 30 min) and absolute expiry (default 8 h), configurable.
- `POST /login` — verifies credentials, creates a session, stamps the stable UID and expiry; sets secure cookies (HttpOnly, SameSite=Lax, Secure at the HTTPS boundary enforced in T03).
- `POST /logout` — invalidates the session and clears the cookie.
- Rate limiting — sliding-window limiter per account (e.g. 5 attempts per 5 minutes) and per client address, configurable; bounds memory; failures return a generic message; no credentials or user enumeration in responses.
- Secure cookie flags and login response behavior are uniform across success/failure paths.

Out of scope (later tasks): CSRF enforcement (P6-T03), the subprocess runner (P6-T04 — this task may land a narrow `Popen`-based helper or reuse P6-T04), authorization beyond authentication (P6-T05), routes/UI (P6-T06/Phase 7). First-admin bootstrap remains the operator flow (P0-T02 / Phase 9) and is not part of this task.

## File layout

- `src/websrv/auth.py` — login logic, session creation/lookup/expiry, logout.
- `src/websrv/login_limit.py` — sliding-window limiter (in-process, bounded).
- `test/test_auth.py` — focused tests (Flask test client; throwaway `tmp_path` workspace; stubbed PAM helper).

## Contract

| Artifact | Meaning |
|---|---|
| `POST /login` | Form `username` + `password` → `302` to `/` (success) or re-render with generic error (failure). Sets session cookie; sets `session_uid`. |
| `POST /logout` | Invalidates the session; redirects to `/login`. |
| `SESSION` record | Server-side: `uid`, `created_at`, `idle_expires_at`, `absolute_expires_at`. Never contains credentials. |
| Session lookup | `get_session()` returns the validated session or `None` (expired/missing → treated as unauthenticated). |

No password is stored, logged, or returned. Login failure response is identical for unknown user vs. wrong password.

## Storage and file behavior

- Sessions are ephemeral (no disk persistence) — container replacement forces re-auth.
- The PAM helper is only invoked server-side; the Flask process never reads protected account data directly.

## Security and compatibility rules

- Credentials are verified against container-local Linux accounts via PAM; no host accounts, no password storage, no plaintext logging.
- Rate-limit bypass or enumeration resistance is tested with distinct-user and same-user-wrong-password cases.
- Secure cookie flags are set on every session-bearing response.
- Idle and absolute expiry are always enforced server-side.

## Acceptance criteria

- Successful login creates a server-side session tied to the UID; logout invalidates it; expired sessions are treated as unauthenticated.
- Rate limiting blocks repeated failures and reports a generic, non-enumerating error.
- `test/test_auth.py` passes via `pytest` in a throwaway workspace (PAM stubbed, no real accounts).

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_auth.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented: `src/websrv/auth.py` (in-memory `SessionStore` with sliding idle expiry + absolute expiry, opaque-token cookie, `verify_credentials` with swallowed errors, `create_auth_blueprint` wiring `/login`, `/logout`, `/me`), `src/websrv/login_limit.py` (sliding-window `LoginRateLimiter`, bounded memory). `create_app(..., auth={...})` registers the blueprint; the verifier is injected (PAM helper wiring is a deployment concern).

Verification: `test/test_auth.py` (11 tests) passes; full suite `317 passed`.
