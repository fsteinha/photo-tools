# P9-T03 Implementation Plan — Cross-User and Profile Authorization Acceptance

**Work-plan status:** Done

**Requirements:** FR-001, FR-002, FR-004, FR-012, NFR-001, NFR-007

**Dependencies:** P9-T01 test foundation; P6 authorization and P8 job status routes (complete).

## Goal and scope

Verify that authorization is enforced server-side for direct API requests, not only hidden or disabled in the UI. Exercise at least two authenticated UIDs, two profiles with different allowlists, and user-owned collections/jobs.

## Required scenarios

- Unauthenticated requests to protected profile, collection, mutation, upload, download, and job routes are rejected.
- A user cannot list, inspect, or operate on a profile whose allowlist excludes that UID.
- A user cannot read, mutate, rename, delete, export, or infer another user's collections.
- A user cannot read another user's job status or diagnostics, even when the job ID is known.
- IDs, collection IDs, profile IDs, and job IDs are validated independently; changing UI form fields or calling JSON routes directly does not grant access.
- Revoked profile access prevents subsequent operations; profile administrators do not gain photo access unless explicitly allowed.

## File layout

- `test/test_websrv_authorization_acceptance.py` — route-level authorization matrix using P9-T01 fixtures.
- Existing authorization tests — extend only for untested routes or uncovered security regressions.

## Security rules

- Assert production authorization behavior without bypass decorators or relaxed fixture settings.
- Use throwaway state and explicit UIDs; never connect to real host accounts or volumes.
- Responses must not disclose inaccessible profile metadata, paths, credentials, or unbounded job diagnostics.

## Acceptance criteria

- Every in-scope protected route has a positive authorized case and a negative unauthorized case.
- Direct API requests are denied consistently regardless of whether the corresponding UI action is visible.
- No negative case succeeds because of an accidental fixture default or shared state.

## Verification

- `./.photo_tool_env/bin/python -m pytest test/test_websrv_authorization_acceptance.py test/test_web_security.py test/test_authorization.py -q` — 30 passed.
- `./test/run.sh --skip-install` — 10 system tests and 483 unit/regression tests passed; the unit/regression run reported 43 warnings.

## Implementation result

**Status:** Done

Added a black-box authorization matrix using the P9-T01 temporary application fixture and two authenticated test UIDs. It verifies unauthenticated API rejection, empty profile listing and denial for the unassigned user, direct API denial for profile/tree/images/collection/tag/upload/download/image/job operations, no staged upload on denial, no private job diagnostics or temporary paths in responses, and per-request profile access revalidation after grant revocation. Existing P6 authorization/security tests remain unchanged and continue to pass.
