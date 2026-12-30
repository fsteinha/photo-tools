# Phase 0 Decision Record

This record contains accepted implementation details for P0-T01 through P0-T07 in the [implementation plan](./webserver-implementation-plan.md). Phase 0 decisions are complete; implementation remains tracked in the later phases.

## P0-T01 — Flask web framework

**Decision:** Use Flask for a server-rendered web interface with Jinja templates and a small JSON API.

- Use Python 3.12 for the web container runtime. Keep the existing package and CLI compatibility baseline at Python 3.9 or newer.
- Use server-side sessions rather than placing identity or authorization state in a client-readable session payload. Keep session state temporary and invalidate sessions on container recreation; define idle/absolute expiry values before session implementation.
- Protect state-changing requests with CSRF tokens.
- Use Flask's multipart request handling for uploads, with explicit request and file-size limits.
- Serve validated, generated collection archives using Flask file/streaming responses; never use a browser-supplied path.
- Run long-running imports, consistency checks, and exports as bounded jobs; framework selection does not make these operations synchronous request work.

**Rationale:** Flask is a small fit for a server-rendered UI plus a limited JSON API. It supports the required upload and file-response patterns, and the project's existing standalone Python scripts remain the domain-operation interface. FastAPI remains a possible future alternative if the product becomes API-first or adopts a separately deployed frontend; its asynchronous request model is not needed to run the existing scripts safely.

## P0-T02 — Docker boundary and external photo data

**Decision:** Run the Flask application, Photo Tools scripts, and container-local user-management/authentication components in Docker. Package the web application and scripts in the same image. Keep the SQLite photo databases and managed photo files on host or external storage and make them accessible through explicit, operator-configured bind mounts. The exact account-management mechanism and its privileges remain for P0-T03.

| Data or component | Placement | Access and constraints |
|---|---|---|
| Web application and Photo Tools scripts | Docker image/container | Scripts are invoked locally by the application using argument arrays and explicit config paths. |
| SQLite catalog files | Host/external storage, mounted at a fixed path such as `/mnt/photo-data/catalogs` | Read/write mount because catalog operations modify the database. Use storage with reliable SQLite locking semantics. |
| Managed photo library | Host/external storage, mounted at a fixed path such as `/mnt/photo-data/photos` | Read/write mount because imports add photos and organize them. |
| Upload staging and generated archive workspace | Separate bounded temporary container storage | Not part of either persistent photo mount; enforce size and cleanup limits. |
| Container user/home/profile data | Container-local paths with separately configured persistence | Exact volume layout and account-state persistence are deferred to P0-T04. |

The host paths that supply the catalog and photo mounts are configured by the operator at deployment time. Profile configs refer only to their stable in-container mount paths. The setup assistant may offer configured mount/profile identifiers or paths within those mounts; it must never accept arbitrary host paths from a browser request.

The image must not contain photo databases or user photo files. Do not mount the Docker socket, host account files (`/etc/passwd` or `/etc/shadow`), or host home directories into the application container. Do not run the container in privileged mode. Account-management privilege boundaries are resolved in P0-T03; persistent account storage is resolved separately in P0-T04.

**Rationale:** Keeping scripts and the web process together avoids a separate host-side execution path, while fixed external mounts keep user photo data outside the container and make database/photo access reviewable and restrictable.

### Operator-facing Docker setup script

Provide `websrv/docker-setup.sh`, run by the host operator. It uses Docker Compose to validate prerequisites and configured database/photo roots, build the image, initialize or reuse the persistent state volumes, perform first-admin bootstrap when required, start the service, and verify its health.

- Require explicit operator-supplied host database and photo roots; accept a configurable Compose file and health-check timeout. A flag may allow creation of the exact requested data-root directories, but the script must not recursively change ownership or permissions of arbitrary paths.
- On the first run, invoke the in-container admin bootstrap command interactively with a TTY. The container command, not the host script, prompts for the new administrator password. Never accept a password as a script argument, environment variable, or log output.
- If no TTY is available and no administrator exists, stop with an actionable message without starting an unauthenticated service. On subsequent runs, detect existing admin state and do not prompt again.
- Be safe to rerun: reuse existing volumes, never remove them, and never invoke volume-destructive cleanup. Report failures explicitly and do not claim readiness until the container health check passes.
- The script orchestrates Docker only; it does not create or modify host Linux accounts. All Photo Tools users and their homes remain container-local.
- Follow project shell conventions: Bash, `set -euo pipefail`, functions with `main`, CLI-configurable paths/options, English output, and a passing `shellcheck` check.

## P0-T03 — Container-local Linux accounts and PAM

**Decision:** Use Linux accounts managed inside the container and authenticate them through a dedicated container-local PAM service. Do not depend on host accounts, mount host account files, or provide public self-registration.

- Provide both an operator CLI and an authenticated administrator-only web UI for managing container-local accounts. The web UI supports listing, creation, password reset, administrator-role changes, disable/re-enable, and removal. All account changes must use the same protected Linux account state and preserve stable UID/GID assignments.
- The web process remains unprivileged. It may invoke only a fixed, root-owned, group-restricted `photo-account-helper` with a strict operation/argument allowlist. The helper must execute the fixed installed `photo-account` program using an argument array, never a shell or browser-supplied executable/path. It must reject unknown operations, validate usernames and roles, sanitize the environment, and accept plaintext passwords only through a bounded stdin channel. Per-account session epochs allow the service to reject sessions after account changes made through either the UI or operator CLI. No host account files or Docker socket are mounted.
- Keep account policy and account-state updates in the `photo-account` implementation. Serialize mutations so concurrent requests cannot bypass last-active-administrator checks or allocate duplicate identities. Emit safe audit events for web-triggered actions; never log passwords or hashes.
- Use a dedicated PAM service configuration for Photo Tools and validate its local-account/PAM module behavior against the chosen container base image.
- Keep the Flask process unprivileged. PAM authentication and account management use narrowly scoped helpers rather than running the web application as root.
- Allocate stable container-local UIDs/GIDs using a documented policy. Do not reuse an identity while its home directory or collections still exist.
- Perform password resets through a secure administrative input path. Never put passwords in command arguments, environment variables, logs, or application session data.
- Rate-limit login attempts and associate authorization with the authenticated UID.
- Do not ship a built-in administrator account or default password. When account state is empty, the operator-run Docker setup script invokes a one-time in-container bootstrap command that creates the first container-local Linux user and grants the Photo Tools administrator role. Require an interactive secure password prompt; never expose first-admin creation as an unauthenticated web endpoint.
- Allow the bootstrap command to create the first administrator only when no administrator exists. If setup is non-interactive and no administrator exists, fail closed and require an operator to rerun setup interactively. The setup script must not start the web service in this state.
- Persist local account records and home directories according to the P0-T04 decision below.

**Rationale:** Container-local PAM preserves Linux-account authentication without coupling Photo Tools to host identities. A fixed operation allowlist permits administrator UI management without running Flask as root or exposing general host/container privileges. First-admin bootstrap remains outside the web interface so the service never starts in an unauthenticated setup state.

## P0-T04 — Persistent account, home, and profile state

**Decision:** Use separate persistent Docker volumes for container-local account state, user home directories, Photo Tools profile/configuration state, and collections. Do not rely on the container writable layer for state that must survive replacement.

| State | Container path | Persistence and access |
|---|---|---|
| Canonical local account state, including password hashes | `/var/lib/photo-tools/accounts` | Dedicated root-owned volume with restrictive permissions. Only the in-container account-management/bootstrap path may update it. |
| User home directories | `/home` | Dedicated persistent volume. Preserve numeric UID/GID ownership. |
| Profile registry and Photo Tools configs | `/var/lib/photo-tools/profiles` | Separate persistent volume, writable only by the authorized profile-management path and readable by the web/tools process as needed. |
| Per-user collections | `/var/lib/photo-tools/collections` | Separate persistent volume owned by the unprivileged web-service account; collection files are partitioned by container UID and profile ID. |
| Server-side sessions | Temporary runtime storage | Sessions do not survive container recreation; users must sign in again. Apply configured idle and absolute expiration limits. |

At container startup, a minimal privileged bootstrap restores the container-local Linux accounts from the protected account-state volume, validates UID/GID uniqueness, and prepares home ownership. It then drops privileges before starting Flask. Do not persist the entire `/etc` directory. Account creation, disablement, and password reset continue to use the administrator-only in-container management path from P0-T03.

Back up account state, home directories, profile/configuration, and collections volumes together as a consistent, encrypted backup. Preserve ownership and permissions, restrict backup access because account state includes password hashes, and test restoring the volumes together. Back up external database and photo mounts separately. Disabling an account must be possible without deleting its home or collections; permanently removing its home or collections requires a separate explicit purge. Do not reuse its UID until that data is purged.

**Rationale:** Separate persistent volumes preserve Linux identities and user data while keeping mutable state out of the image. Ephemeral sessions make container replacement a deliberate re-authentication boundary.

## P0-T05 — Profile registry, mount allowlist, and access policy

**Decision:** Store an operator-controlled mount inventory, a versioned profile registry, and one generated Photo Tools config per profile in the persistent profile volume at `/var/lib/photo-tools/profiles`.

### Mount inventory

- The operator defines approved host database and photo roots through Docker deployment configuration. They are mounted at fixed container paths and represented in the mount inventory by stable IDs such as `catalogs` and `photos`.
- The host setup script may update the mount inventory from explicitly supplied paths. The web UI and ordinary users cannot add mounts or change host paths.
- The setup wizard offers mount IDs and paths relative to those mounts. It never accepts a host path or config-file path from the browser.
- Resolve each path against its configured mount root and reject absolute paths, `..` traversal, and symlinks that escape the root. Revalidate on use.

### Profile registry

Each profile receives a server-generated stable ID. A registry record contains:

- profile ID and display name
- owner UID and an explicit list of allowed UIDs
- catalog mount ID and database-relative path
- photo mount ID and photo-root-relative path
- server-side config path associated with that profile ID

Store the registry in a versioned JSON file and store each generated Photo Tools config in a server-managed configs directory under the same persistent profile volume. Browser requests contain only the profile ID; the server resolves that ID to the registry entry and config path. Write profile/config updates atomically and leave no partial profile on failure.

### Profile permissions and setup

- Only users in the container-local `photo-admin` group may create/register profiles, change profile permissions, or remove profile registrations.
- A normal user may list and use only profiles whose explicit allowed-UID list contains that user's stable UID. New profiles are private by default; the administrator must explicitly assign the intended owner/allowed UIDs.
- Profile administration does not automatically grant an administrator access to photo contents. A UID must be allowed on the profile to browse or mutate its photos.
- Before registering an existing database, inspect it read-only and confirm its configured photo root. Creating or repairing a database requires an explicit operation and must not happen as a side effect of profile registration.
- Recheck profile authorization for every request and every tool invocation.

**Rationale:** Stable profile IDs and mount-relative paths keep browser input away from server filesystem paths. Explicit UID grants allow multiple databases to be managed without making every database visible to every container user.

## P0-T06 — Collection storage and ownership

**Decision:** Store collections in a dedicated persistent Docker volume, separate from SQLite, photos, user homes, account state, and the profile registry.

- Store each user's collections under `/var/lib/photo-tools/collections/<uid>/<profile-id>.json`. Use the authenticated container-local UID and an authorized profile ID to resolve the file; never accept a UID or filesystem path from a browser request.
- The unprivileged web-service account owns and accesses this volume. Use restrictive directory/file permissions (for example, `0700` directories and `0600` files). Keep user home directories private rather than granting the web process broad access to `/home`.
- A collection file contains collection identifiers, names, and stable image IDs only. It must not store photo bytes, arbitrary host paths, or database configuration.
- Check UID ownership and profile authorization on every read and mutation. An administrator's profile-management role does not automatically grant access to users' collection contents.
- Deleting a collection removes only its collection metadata/references, never the underlying photos or database records. Revoking a user's profile access does not silently delete their collections.
- Include the collections volume in the P0-T04 encrypted backup/restore set. Account deletion must not silently remove collections; purging a user's collection data is a separate explicit operation.

Atomic updates and concurrent-write protection are implementation details covered by P4-T03.

**Rationale:** A dedicated service-owned volume avoids granting the web process broad access to users' private home directories while keeping collections as persistent, per-user profile data outside the photo database.

## P0-T07 — CLI output, exit codes, and process limits

**Decision:** Web-invoked script tools keep their standalone CLI interface and support a shared, versioned machine-readable mode.

- Every web invocation passes an explicit `--config` path and `--output json`. Existing human-readable CLI output remains the default for interactive users.
- In JSON mode, stdout contains exactly one JSON document for success and handled errors. Use the version 1 envelope:

  ```json
  {
    "schema_version": 1,
    "ok": true,
    "data": {}
  }
  ```

  Error responses use `"ok": false` and an `"error"` object with a stable `"code"` and safe `"message"`. Argument/validation failures in JSON mode must use the same envelope. Diagnostics and logs go to stderr, never mixed with JSON stdout.
- Standard exit codes:
  - `0`: operation succeeded
  - `2`: invalid arguments or configuration
  - `3`: expected domain result was unsuccessful, such as not found or an unsuccessful consistency check
  - `4`: operational failure, such as database or filesystem errors
- Keep operation-specific payloads documented under the versioned envelope. Additive fields do not change schema version 1; incompatible changes require a version increment. Do not send passwords, raw credentials, or unnecessary filesystem paths in response data.
- Use a shared output/exit-code helper so scripts do not implement conflicting envelopes. The web service invokes each tool with an argument array and explicit config; it does not depend on implicit default config creation or shared in-process `Config` state.
- The web process applies configurable per-operation timeouts and stdout/stderr size limits. A timeout is reported by the web runner as `TOOL_TIMEOUT`; it is not treated as a successful child response. Long operations run as jobs.
- The runner must not forward raw tool diagnostics or server paths directly to browser responses. It may log bounded diagnostics with operation context, excluding credentials.
- Add contract tests for parseable stdout, stderr separation, schema/version and error envelopes, exit-code mapping, and timeout/output-limit behavior.

**Rationale:** One stable contract lets the web service compose independent tools without scraping human output, while preserving the existing CLI experience and making failures explicit.
