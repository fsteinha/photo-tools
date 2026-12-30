# Photo Tools Web Server — Architecture

This document describes the deployed web server as implemented in the
repository. It complements the [Photo Tools architecture](./photo-tools-architecture.md),
[feature catalog](./photo-tools-features.md), and
[operator manual](./webserver-manual.md), which cover the broader product,
requirements trace, and day-to-day operations.

## 1. Architectural goals

- Keep the web layer focused on presentation, request validation, and
  orchestration. Existing Photo Tools CLI tools retain responsibility for
  database and photo operations.
- Keep account state, profiles, collections, user homes, and photo/catalog
  data in explicitly separated storage locations.
- Authenticate against container-local Linux accounts without running the
  web application as root.
- Resolve profile access on each request and constrain database/photo paths
  to operator-configured mounts.
- Invoke a fixed set of CLI tools without a shell, with bounded execution and
  structured results.
- Fail closed when account state, mount inventory, profile configuration, or
  authorization data is invalid or unavailable.

## 2. System context and deployment

The host runs Docker Compose. Compose builds and runs one application
container, publishes its HTTP port on loopback by default, and attaches four
persistent named volumes plus two operator-selected host directories. An
HTTPS reverse proxy is external to this repository and should forward browser
traffic to the loopback-published port.

```mermaid
flowchart LR
    Browser["User browser"]
    Proxy["Operator-managed TLS reverse proxy"]
    HostPort["Host loopback port<br/>default 127.0.0.1:8000"]
    Compose["Docker Compose service"]
    Container["Photo Tools container"]
    Image["Application image<br/>Python, Flask, Gunicorn, CLI tools"]
    Init["tools/init.sh"]
    Setup["websrv/docker-setup.sh"]
    Build["websrv/docker-build.sh"]
    Start["tools/start.sh"]
    StartState["Private start.json"]
    Legacy["tools/test-start.sh"]

    Browser -->|"HTTPS"| Proxy
    Proxy -->|"HTTP on trusted local interface"| HostPort
    HostPort --> Compose
    Compose --> Container
    Image -. "build source" .-> Container

    Operator["Operator"] --> Init --> Setup --> Build --> Compose
    Init -->|"save settings after successful setup"| StartState
    Operator --> Start
    Start -->|"read deployment settings"| StartState
    Start --> Build
    Start -->|"start / health / port check"| Compose
    Legacy -. "compatibility wrapper" .-> Start
    Operator -->|"bootstrap / recovery CLI"| Compose
```

The reverse proxy is not supplied or configured by the Compose project. The
application enables secure cookies and strict HTTPS settings by default, so
browser sessions require HTTPS at the browser-facing endpoint. The health
check is a loopback HTTP request from inside the container and is independent
of the external proxy.

### Operator-script lifecycle

`tools/init.sh` is the one-time setup wrapper. It delegates to
`websrv/docker-setup.sh`, which checks Docker access before creating roots,
validates the Compose/data-root configuration, builds the image, bootstraps
the first administrator when needed, starts the service, and waits for health.
Both setup and regular start use `websrv/docker-build.sh` as the sole image
build entry point; it validates Docker/Compose and the Compose model before
building the selected service.
Only after that succeeds does `tools/init.sh` write the private deployment
settings file. The Compose YAML remains in the repository or at the explicit
path passed to init; it is not copied into the settings file.

`tools/start.sh` reads the settings file as JSON, checks Docker and Compose,
then builds/starts the stored project and waits for health. It queries the
effective Compose port mapping and prints the browser URL. It never creates
the catalog/photo roots or changes host Docker permissions.
`tools/test-start.sh` is a compatibility wrapper around `tools/start.sh`.
The lower-level `websrv/docker-setup.sh` can also be run directly for
operator workflows.

### Container startup and privilege transition

The container entrypoint is
[`websrv.container_runtime`](../src/websrv/container_runtime.py). It begins as
container root only to restore managed Linux accounts and prepare storage.
Before starting the web server it requires an active administrator, checks
the mount inventory, prepares service directories, and drops privileges:

```mermaid
flowchart TD
    Entry["Container entrypoint<br/>python -m websrv.container_runtime"]
    Root["Container root startup"]
    Restore["Restore managed users, groups,<br/>UID/GID, password hashes, homes"]
    Admin{"Active administrator exists?"}
    Mounts["Validate or initialize<br/>persistent mount inventory"]
    Dirs["Prepare service-owned directories"]
    Drop["setpriv: UID/GID 10001<br/>clear supplementary groups"]
    Gunicorn["Gunicorn gthread<br/>1 worker process, 4 threads by default"]
    Fail["Exit with an explicit error;<br/>do not serve HTTP"]

    Entry --> Root --> Restore --> Admin
    Admin -->|No| Fail
    Admin -->|Yes| Mounts --> Dirs --> Drop --> Gunicorn
```

Gunicorn is restricted to one worker process because authentication sessions
and the login rate limiter are held in process memory. The session store and
rate limiter synchronize their state for concurrent request threads.
Increasing the number of threads is configurable; multiple worker processes
are rejected until those in-memory components are replaced with shared
backends. A container restart or recreation clears all sessions.

## 3. Application component architecture

```mermaid
flowchart TB
    subgraph Container["Photo Tools container"]
        Runtime["container_runtime.py<br/>startup, account restore, privilege drop"]
        WSGI["wsgi.py<br/>deployment wiring"]
        App["app.py<br/>Flask factory, cookies, CSRF, health"]
        Auth["auth.py<br/>login, logout, in-memory sessions"]
        PAM["pam_auth.py"]
        Helper["photo-auth setuid helper"]
        PAMPolicy["PAM policy<br/>pam_unix"]
        Routes["routes.py<br/>UI and API controllers"]
        Access["authorization.py<br/>per-request access checks"]
        AccountService["account_service.py<br/>fixed helper client"]
        AccountHelper["photo-account-helper<br/>restricted setuid boundary"]
        AccountCLI["photo-account / account_admin.py<br/>policy, persistence, CLI"]
        LinuxAccounts["Container Linux accounts<br/>photo-admin group, /etc/shadow"]
        Setup["profile_setup.py<br/>admin setup orchestration"]
        ProfileTool["profile_tool.py<br/>mount-safe profile/database operations"]
        Registry["profile_registry.py<br/>profiles, access lists, configs"]
        Runner["runner.py<br/>fixed tool registry, subprocess boundary"]
        CLI["Existing CLI scripts<br/>tree, list, add, tags, collections, export"]
        Jobs["jobs.py<br/>bounded background jobs"]
        CollectionStore["collections.py<br/>UID/profile collection documents"]
    end

    Runtime --> WSGI --> App
    App --> Auth
    Auth --> PAM --> Helper --> PAMPolicy
    App --> Routes
    Routes --> Access
    Routes --> AccountService --> AccountHelper --> AccountCLI --> LinuxAccounts
    Routes --> Setup --> ProfileTool
    Routes --> Registry
    Routes --> Runner --> CLI
    Routes --> Jobs --> Runner
    Routes --> CollectionStore
    ProfileTool --> Registry
```

### Component responsibilities

| Component | Responsibility |
|---|---|
| `container_runtime.py` | Restore container-local accounts before dropping privileges; validate startup state; launch Gunicorn as UID/GID `10001`. |
| `wsgi.py` | Wire the deployment's persistent paths, profile registry, PAM verifier, mount-aware setup service, CLI runner, and job manager into the Flask app. |
| `app.py` | Build the Flask application; configure session cookies, CSRF protection, request limits, standard error handlers, and `/healthz`. |
| `auth.py` / `login_limit.py` | Verify login through an injected verifier, hold opaque sessions in memory, and rate-limit login attempts. |
| `pam_auth.py` / `photo-auth` | Validate input and invoke a small setuid helper; the helper verifies only managed local users through the `photo-tools` PAM policy. |
| `routes.py` | Handle browser pages and JSON APIs. It validates request data, checks identity/profile/collection/job access, and enforces administrator authorization on account operations. |
| `account_service.py` / `photo-account-helper` | Invoke only fixed account operations through a root-owned, `photo`-group-restricted helper. Password input travels over bounded stdin, not argv or environment. |
| `account_admin.py` / `photo-account` | Own account policy and protected state, serialize Linux mutations, protect the last active administrator, retain removed-account data, and advance per-account session epochs. It also supplies the operator CLI. |
| Container Linux account database | Remains the password and identity authority through local accounts, PAM, and the `photo-admin` group. |
| `authorization.py` | Resolve the authenticated UID from the session and fail closed on missing identity or inaccessible profiles, collections, or jobs. |
| `profile_setup.py` / `profile_tool.py` | Restrict profile setup to administrators, translate account names to trusted container UIDs, validate mount-relative paths, and create/register profiles. |
| `profile_registry.py` | Persist profile metadata and per-profile access lists, using atomic file updates and locking. |
| `runner.py` | Map fixed internal tool names to installed scripts and invoke them with argument arrays, controlled environment, timeout, bounded output, and envelope validation. |
| `jobs.py` | Run selected long-running tool operations in bounded background threads and persist owner-scoped job records. |
| `collections.py` / `collections_tool.py` | Keep collection metadata separate from photo bytes and the catalog database, partitioned by authenticated UID and profile. |

## 4. Storage and persistence model

```mermaid
flowchart LR
    subgraph Persistent["Compose-managed persistent named volumes"]
        Accounts["accounts volume<br/>managed account JSON"]
        Homes["home volume<br/>/home/&lt;username&gt;"]
        Profiles["profiles volume<br/>registry.json, mounts.json,<br/>configs/, jobs/"]
        Collections["collections volume<br/>&lt;uid&gt;/&lt;profile-id&gt;.json"]
    end

    subgraph External["Operator-managed host bind mounts"]
        Catalog["Catalog root<br/>/mnt/photo-data/catalogs"]
        Photos["Photo root<br/>/mnt/photo-data/photos"]
    end

    subgraph Temporary["Ephemeral container storage"]
        Tmpfs["/tmp tmpfs<br/>upload staging and exports"]
        RuntimeHome["Service runtime HOME<br/>container writable layer"]
        Sessions["In-memory sessions<br/>and login limiter"]
    end

    ProfileCfg["Profile config"] --> Catalog
    ProfileCfg["Profile config"] --> Photos
    Accounts --> Homes
    Routes["Authenticated routes"] --> Profiles
    Routes --> Collections
    Routes --> Catalog
    Routes --> Photos
    Routes --> Tmpfs
    Auth["Auth/session layer"] --> Sessions
```

The two labels named `Profile config` above represent one profile config
referencing a catalog database and a photo root. The database and photos stay
on their respective operator-selected external roots; only the profile
metadata/configuration is kept in the `profiles` volume.

| Data | Runtime location | Persistence |
|---|---|---|
| Managed accounts and password hashes | `/var/lib/photo-tools/accounts` | `accounts` named volume; protected root-owned account state. |
| Managed user homes | `/home/<username>` | `home` named volume; restored with stable managed UID/GID. |
| Profile registry/configs and mount inventory | `/var/lib/photo-tools/profiles` | `profiles` named volume. |
| Background job records | `/var/lib/photo-tools/profiles/jobs` by default | Within the `profiles` named volume. |
| Collections | `/var/lib/photo-tools/collections/<uid>/<profile-id>.json` | `collections` named volume. Contains IDs/names, not image bytes. |
| Catalog databases | `/mnt/photo-data/catalogs` | Operator-selected host bind mount. |
| Photographs | `/mnt/photo-data/photos` | Operator-selected host bind mount. |
| Upload staging and generated exports | `/tmp/photo-tools-staging`, `/tmp/photo-tools-exports` | `/tmp` tmpfs; ephemeral. |
| Auth sessions and login rate limiter | Process memory | Ephemeral; discarded on restart/recreation. |

The image contains application code and runtime dependencies, not operator
catalogs, photographs, or account state. The Compose service does not mount
the Docker socket or host account files. Profile mount IDs resolve to stable
in-container paths; startup fails if the persisted mount inventory does not
match the active deployment roots.

## 5. Authentication and authorization flow

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Browser
    participant Flask as Flask auth/routes
    participant Store as In-memory session store
    participant Verify as pam_auth.py
    participant Helper as photo-auth helper
    participant PAM as PAM pam_unix
    participant Guard as authorization.py
    participant Registry as ProfileRegistry

    User->>Browser: Submit username and password over HTTPS
    Browser->>Flask: POST /login
    Flask->>Verify: Verify credentials
    Verify->>Helper: username argument; password on stdin
    Helper->>PAM: Authenticate managed Linux account
    PAM-->>Helper: Authentication/account result
    Helper-->>Verify: Managed UID on success; generic failure otherwise
    Verify-->>Flask: UID or authentication failure
    Flask->>AccountService: Read current account session epoch
    AccountService->>AccountHelper: session-epoch <uid>
    AccountHelper->>AccountCLI: Fixed account-state query
    AccountCLI-->>AccountHelper: Active account epoch
    AccountHelper-->>AccountService: Epoch
    Flask->>Store: Create opaque session token for UID + epoch
    Flask-->>Browser: Set HttpOnly, SameSite=Lax, Secure cookie
    Browser->>Flask: Subsequent request with session cookie
    Flask->>Store: Resolve session token to UID
    Flask->>AccountService: Validate active account + session epoch
    AccountService-->>Flask: Valid / invalid (fail closed)
    Flask->>Guard: Require identity and requested resource access
    Guard->>Registry: Resolve profile and check allowed UID list
    Registry-->>Guard: Accessible profile or deny
    Guard-->>Flask: Authenticated UID / authorization result
    Flask-->>Browser: Page or structured response
```

The PAM helper accepts a username argument and reads the password from standard
input; passwords are not sent as helper arguments. It rejects usernames whose
local UID is below the managed-account range. Browser account operations
require an authenticated `photo-admin` member on every server-side route.
`account_service.py` sends the fixed operation and bounded input to
`photo-account-helper`; the helper uses `execve` to invoke the fixed
`photo-account` CLI with fixed account, home, and collections paths. The Flask
process stays unprivileged and receives only bounded status/metadata results.
The operator CLI remains available for bootstrap and recovery.

The session cookie carries an opaque token, not a password. The corresponding
UID, expiration, and the account's session epoch live in process memory.
Requests verify that the account is still active and the epoch has not changed;
account disable/removal/role/password changes advance the epoch so an
operator-CLI change revokes sessions on the next request. UI mutations also
invalidate all in-process sessions for the affected UID immediately. Profile
access is checked against persistent registry data per request.
Client-supplied UID or role values are not trusted. Profile setup and account
management use server-side administrator-group checks against the
container-local `photo-admin` group.

### Administrator account-management flow

```mermaid
sequenceDiagram
    actor Admin
    participant Browser
    participant Routes as Admin routes
    participant CSRF as CSRF and admin checks
    participant Service as account_service.py
    participant Helper as photo-account-helper
    participant CLI as photo-account
    participant State as Linux accounts + protected state

    Admin->>Browser: Submit account action over HTTPS
    Browser->>Routes: POST /admin/users/<operation>
    Routes->>CSRF: Validate session, photo-admin membership, CSRF token
    CSRF-->>Routes: Authorized request
    Routes->>Service: Fixed operation, validated fields
    Service->>Helper: Allowlisted argv; password only on stdin
    Helper->>CLI: Fixed executable, fixed paths, sanitized environment
    CLI->>State: Serialized Linux account/state mutation
    State-->>CLI: Outcome; advance session epoch where applicable
    CLI-->>Helper: Bounded result
    Helper-->>Service: Safe status / metadata
    Service-->>Routes: Explicit result or safe failure
    Routes->>Routes: Audit actor, target, action, outcome
    Routes-->>Browser: Redirect with operation outcome
```

The UI lists only username, UID, administrator role, and active/disabled
status. It never renders password hashes. Account removal retains the home and
collections, and profile access remains a separate profile-management concern.
The first administrator can only be created by the interactive operator
bootstrap, never through an unauthenticated route.

Mutating browser requests are protected by a session-bound CSRF token. Cookie
configuration is HttpOnly and SameSite=Lax; `Secure` is enabled by the
production strict-HTTPS deployment configuration.

### Administrator profile-management flow

```mermaid
sequenceDiagram
    actor Admin
    participant Browser
    participant Routes as Admin profile routes
    participant Service as profile_management.py
    participant Accounts as account_service.py
    participant Registry as ProfileRegistry

    Admin->>Browser: Open Profiles or submit allowlist change
    Browser->>Routes: GET/POST /admin/profiles...
    Routes->>Routes: Verify session and photo-admin membership; CSRF for mutations
    Routes->>Service: list or set-access (admin re-checked here too)
    Service->>Accounts: list_accounts() for username-to-UID resolution
    Accounts-->>Service: Managed accounts with stable UIDs
    Service->>Registry: list_for_management() / atomic set_allowed_uids()
    Registry-->>Service: Updated allowlist; all other profile fields preserved
    Routes->>Routes: Audit actor, profile ID, grant/revoke, outcome
    Routes-->>Browser: Page or redirect with outcome
```

The page lists every registered profile regardless of the administrator's own
access; the administrator's data access is still governed solely by the
profile's explicit `allowed_uids`. Mutation requests submit only account
usernames and a profile ID; the server resolves usernames to stable UIDs
against the managed account state and rejects unknown or disabled accounts.
The registry update is atomic and preserves the profile's identity, owner,
mount IDs, relative paths, and configuration. Grants and revocations never
touch the database, photo files, collections, or account records, and they do
not require a restart: the allowlist is re-read on every request. Audit log
lines record the actor, profile ID, operation, and outcome, never passwords or
host paths. Profile creation and registration from the Profiles page reuse the
same mount-validating setup service as first-run setup; the first-administrator
bootstrap remains operator-only and is not affected.

## 6. Profile and photo-operation flow

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Browser
    participant Routes as routes.py
    participant Authz as authorization.py
    participant Registry as ProfileRegistry
    participant Runner as ToolRunner
    participant CLI as Existing CLI tool
    participant Data as External catalog/photo mounts

    User->>Browser: Select profile/tree node or submit a change
    Browser->>Routes: Request with session cookie and validated inputs
    Routes->>Authz: Resolve UID; require profile access
    Authz->>Registry: Load requested profile for this UID
    Registry-->>Authz: Profile record and server-managed config path
    Authz-->>Routes: Authorized profile record
    Routes->>Runner: Fixed tool ID + argument array + config path
    Runner->>CLI: Run script without a shell, with bounded timeout/output
    CLI->>Data: Read or mutate only paths referenced by the profile config
    Data-->>CLI: Result
    CLI-->>Runner: Versioned JSON envelope and exit status
    Runner-->>Routes: Validated structured result/error
    Routes-->>Browser: HTML/JSON response with safe status
```

For uploads, the route validates the profile, filename, image type, and size;
it writes the request to a private staging directory under `/tmp`, then
invokes the registered add-image CLI tool. Staging data is cleaned up after
the operation unless a deferred job owns the staged directory.

Deferred uploads and exports use `JobRunner`. The job record is assigned to
the authenticated UID and profile, diagnostics are bounded, and status
requests are owner-checked. The worker invokes the same `ToolRunner`; it does
not create a second subprocess policy.

Collections follow a separate data path: the collection CLI reads profile
access metadata and writes the authenticated UID/profile collection document
to the `collections` volume. Collection documents store stable image IDs and
names; actual image content remains in the external photo directory.

## 7. Security and reliability boundaries

- **Privilege separation:** Container startup uses root only to restore users
  and prepare storage. Flask/Gunicorn and ordinary CLI tools run as UID/GID
  `10001` with supplementary groups cleared. The PAM and account helpers are
  separate root-owned, group-restricted programs with narrow fixed protocols;
  neither grants the web process general root access.
- **Account scope:** Managed Linux users receive stable allocated UIDs/GIDs
  beginning at `20000`; account state is protected in its dedicated volume.
  The helper only authenticates managed-range users.
- **Mount scope:** Browser requests choose profile IDs and relative
  mount-bound values, not host paths. Profile tooling rejects traversal and
  symlink escapes. Startup verifies the inventory against configured mounts.
- **Authorization:** Identity comes from an active session. Profile
  permissions, collection ownership, job ownership, and admin role are
  resolved server-side and checked at operation time. Account-session epochs
  revoke sessions after account changes made through either the UI or CLI.
- **Subprocess boundary:** Tool selection is an internal fixed mapping.
  Arguments are passed as an array, not through a shell. The runner imposes
  timeouts, bounds captured output, validates versioned JSON envelopes, and
  reports deployment errors explicitly.
- **Request safeguards:** CSRF protection applies to mutating routes;
  upload size/content checks and private staging constrain upload handling;
  job concurrency and diagnostics are bounded.
- **Persistent vs. ephemeral state:** User/database/media state belongs in
  named volumes or external bind mounts. Sessions, uploads, exports, and the
  container writable layer are not durable storage.
- **Deployment boundary:** Compose binds the HTTP service to loopback by
  default. TLS termination is an operator responsibility. Do not mount the
  Docker socket or host account databases.

## 8. Source map

| Architecture area | Primary implementation |
|---|---|
| Container build and service mounts | [`websrv/Dockerfile`](../websrv/Dockerfile), [`websrv/docker-compose.yml`](../websrv/docker-compose.yml) |
| Operator bootstrap and setup | [`websrv/docker-setup.sh`](../websrv/docker-setup.sh), [`src/websrv/account_admin.py`](../src/websrv/account_admin.py) |
| Startup and privilege drop | [`src/websrv/container_runtime.py`](../src/websrv/container_runtime.py) |
| Deployment wiring and Flask app | [`src/websrv/wsgi.py`](../src/websrv/wsgi.py), [`src/websrv/app.py`](../src/websrv/app.py) |
| Authentication and PAM | [`src/websrv/auth.py`](../src/websrv/auth.py), [`src/websrv/pam_auth.py`](../src/websrv/pam_auth.py), [`websrv/pam/photo_auth.c`](../websrv/pam/photo_auth.c), [`websrv/photo-tools.pam`](../websrv/photo-tools.pam) |
| Account management and privilege helper | [`src/websrv/account_service.py`](../src/websrv/account_service.py), [`src/websrv/account_admin.py`](../src/websrv/account_admin.py), [`websrv/pam/photo_account.c`](../websrv/pam/photo_account.c) |
| Routes and authorization | [`src/websrv/routes.py`](../src/websrv/routes.py), [`src/websrv/authorization.py`](../src/websrv/authorization.py), [`src/websrv/csrf.py`](../src/websrv/csrf.py) |
| Profiles and mount safety | [`src/websrv/profile_setup.py`](../src/websrv/profile_setup.py), [`src/websrv/profile_tool.py`](../src/websrv/profile_tool.py), [`src/websrv/profile_registry.py`](../src/websrv/profile_registry.py), [`src/websrv/profile_management.py`](../src/websrv/profile_management.py) |
| Tool subprocesses and jobs | [`src/websrv/runner.py`](../src/websrv/runner.py), [`src/websrv/jobs.py`](../src/websrv/jobs.py) |
| Collections | [`src/websrv/collections.py`](../src/websrv/collections.py), [`src/scripts/collections_tool.py`](../src/scripts/collections_tool.py) |
| CLI contract and shared domain logic | [`src/lib/cli_output.py`](../src/lib/cli_output.py), [`src/lib/cpigdb.py`](../src/lib/cpigdb.py), [`src/lib/image.py`](../src/lib/image.py), [`src/lib/config.py`](../src/lib/config.py) |

## 9. Script inventory

This table lists the runnable repository scripts relevant to product
installation, operation, and verification. Python module files that are
libraries rather than command entry points are mapped in the component table
above.

### Host and deployment entry points

| Script | Purpose |
|---|---|
| [`install.sh`](../install.sh) | Install the Python package and dependencies in a local virtual environment; optionally install its CLI entry point with `pipx`. |
| [`photo-tool.sh`](../photo-tool.sh) | Convenience wrapper for setting up or entering the local virtual environment. |
| [`tools/init.sh`](../tools/init.sh) | One-time Docker initialization wrapper; saves non-secret deployment settings after delegated setup succeeds. |
| [`websrv/docker-setup.sh`](../websrv/docker-setup.sh) | Validate Docker and roots, prepare selected data directories, build, bootstrap the administrator, start Compose, and verify health. |
| [`websrv/docker-build.sh`](../websrv/docker-build.sh) | Shared, configurable image-build entry point used by initialization and regular starts. |
| [`tools/start.sh`](../tools/start.sh) | Rebuild/start an initialized deployment, verify health, and report the published URL. |
| [`tools/test-start.sh`](../tools/test-start.sh) | Compatibility wrapper that forwards to `tools/start.sh`. |
| [`websrv/docker-compose.yml`](../websrv/docker-compose.yml) | Compose service, published port, bind mounts, named volumes, runtime environment, and health check. |
| [`websrv/Dockerfile`](../websrv/Dockerfile) | Build the application image and narrowly scoped PAM/account helpers. |

### Photo operation and web-invoked tools

`src/websrv/runner.py` contains a fixed registry of tools the web application
may invoke. The web client cannot select arbitrary executables or pass shell
command text.

| Script / installed command | Purpose |
|---|---|
| [`src/scripts/init_cli.py`](../src/scripts/init_cli.py) | Prepare standalone CLI configuration and required directories. |
| [`src/scripts/create_db.py`](../src/scripts/create_db.py) / runner tool ID `create-db` | Create a database for an explicit config. |
| [`src/scripts/add_image.py`](../src/scripts/add_image.py) / `photo-add-image` | Add one image or recursively import a directory. |
| [`src/scripts/consistence_check.py`](../src/scripts/consistence_check.py) | Check database/schema and photo-file consistency; explicit flags enable repair/delete actions. |
| [`src/scripts/search_images.py`](../src/scripts/search_images.py) | Search by date and tags. |
| [`src/scripts/set_tags.py`](../src/scripts/set_tags.py) | Apply tags to selected database IDs. |
| [`src/scripts/list_images.py`](../src/scripts/list_images.py) / `photo-list-images` | Return paginated image metadata for the grid. |
| [`src/scripts/tree_tool.py`](../src/scripts/tree_tool.py) / `photo-tree` | Return generic navigation nodes for the selected tree strategy. |
| [`src/scripts/profile_tool.py`](../src/scripts/profile_tool.py) / `photo-profile-tool` | Inspect, validate, create, and register profiles within approved mounts. |
| [`src/scripts/collections_tool.py`](../src/scripts/collections_tool.py) / `photo-collections` | Manage collection metadata and stable image-ID membership. |
| [`src/scripts/export_tool.py`](../src/scripts/export_tool.py) / `photo-export` | Prepare collection or selected-image download archives. |
| [`src/websrv/account_admin.py`](../src/websrv/account_admin.py) / `photo-account` | Linux account policy, administrator UI backend, session-epoch validation, and operator account-management CLI. |

### Test support

| Script | Purpose |
|---|---|
| [`test/run.sh`](../test/run.sh) | Create/reuse the project test environment and run system/unit test groups. |
| [`test/run_tests.py`](../test/run_tests.py) | Run the unit/regression test suite and coverage report. |
| [`tools/generate_test_images.py`](../tools/generate_test_images.py) | Generate test-only image fixtures. |

For the complete standalone product/tool overview, see
[Photo Tools architecture](./photo-tools-architecture.md). For user-visible
capabilities and their requirement references, see the
[feature catalog](./photo-tools-features.md).
