# P6-T08 Implementation Plan — Web-Layer Security and Failure Regression Suite

**Work-plan status:** Done

**Requirements:** FR-001, FR-002, FR-004, FR-012, NFR-001, NFR-005, NFR-007

**Dependencies:** P6-T01..T07 (the whole web layer). This is a test-only task; it must not change production behavior beyond fixing bugs found while writing the regressions.

## Goal and scope

Add a dedicated regression suite `test/test_web_security.py` proving the web layer's safety story end-to-end:

- **Unauthenticated access** — protected routes redirect to `/login`; JSON API returns 401; login page renders without leaking paths or session contents.
- **Unauthorized profiles** — a logged-in UID cannot read/use a profile outside its `allowed_uids` (403); profile listing is UID-scoped.
- **Cross-user collection/job access** — a UID cannot read/delete another user's collections or read another user's jobs (403); job status is UID-scoped.
- **CSRF failures** — state-changing requests without a token are rejected; expired/mismatched tokens are rejected; GET requests pass.
- **Tool timeout/failure** — slow or failing tools are surfaced as actionable errors; no partial output is reported as success; timeouts are bounded.
- **Safe subprocess argument passing** — a tool invoked with a client-shaped string cannot shell out (`$(...)`, `";`, pipes); the runner uses argument arrays end-to-end.
- **Admin/non-admin gating** — profile creation/deletion requires the admin group; non-admins are denied.
- **Session/expiry** — expired sessions are treated as unauthenticated; logout invalidates.
- **Unauthorized upload** — upload to an unowned profile is rejected; staging is cleaned up on failure.

## File layout

- `test/test_web_security.py` — the regression suite.
- Optional small fixture helpers in `test/conftest.py` (web app factory + client fixture).

## Security and compatibility rules

- No real accounts, real volumes, or real photo libraries in tests — all throwaway.
- PAM is stubbed; the web app is exercised through its public interface (test client), not in-process internals.
- No test weakens a security check to make an assertion pass.

## Acceptance criteria

- Every scenario above has at least one black-box test; full suite stays green.
- Any bug found during this task is fixed in production code and covered by a focused regression test.

## Verification

- `.photo_tool_env/bin/python -m pytest test/test_web_security.py -q` (focused).
- `./test/run.sh --skip-install` (full suite).
- Paste test counts as completion evidence in the implementation plan.

## Implementation result

Implemented: `test/test_web_security.py` — 19 black-box security regression tests over the public Flask interface: unauthenticated 401/redirect (no path leakage), UID-scoped profile listing, profile access denied outside allowed_uids, cross-user collections/jobs denied, CSRF missing/mismatched token rejected (GET passes), tool failure surfaced as error, bounded tool timeout, shell metacharacters cannot shell out, admin gate (non-admin 403, admin 200), expired session treated as unauthenticated, logout invalidates, cross-user upload rejected + staging cleanup on failure, staging cleaned up after tool failure.

Bug found and fixed during P6-T08: the `/api/tags` handler never applied P6-T07 validation (a stale replace silently missed it) — fixed by routing tags through `validate_profile_id`/`validate_image_id_list`/`validate_tags`.

Verification: `test/test_web_security.py` (19 tests) passes; full suite `389 passed`.
