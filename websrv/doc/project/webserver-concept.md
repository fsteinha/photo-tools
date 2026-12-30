# Photo Tools Web Server Concept

For implementation architecture, the current feature-to-requirement index,
and operator guidance, see the [documentation index](../../../docs/README.md).

## 1. Requirements

### 1.1 Functional requirements

- **FR-001 — Container-local Linux account authentication:** Every user must authenticate with a Linux account managed inside the Docker container. Host Linux accounts are not the application's user source, and the application must not maintain a separate password database.
- **FR-002 — Per-user identity:** An authenticated request must be associated with the corresponding container-local Linux user (at minimum its stable UID) for authorization and per-user data.
- **FR-003 — Container-local user and home management:** User account management and user home directories must be provided inside the Docker deployment. Authenticated administrators must be able to manage users through the web UI and the operator must retain an in-container CLI for setup and recovery. Account and home data must persist across container replacement using explicitly configured persistent storage or an equivalent reproducible account-provisioning mechanism.
- **FR-004 — Multiple photo databases:** The service must support multiple managed databases. Each database must have its own configuration, and users must be able to select a database they are authorized to use. Authorization is the explicit per-profile allowlist of container-local UIDs; users must be able to select only profiles explicitly assigned to their UID, and the assignment is independent of administrator status.
- **FR-005 — First-run setup:** If no usable database configuration exists, the service must offer a setup assistant instead of silently creating or selecting a default database. The assistant is an administrator workflow that remains available after initial setup; a regular user without an assigned profile must see a clear no-profile state instead of the setup assistant.
- **FR-006 — Create or register a database:** The assistant must let an authorized user either create a new database or select and register an existing one. For a new database, it must collect both the database path and the photo storage path. For an existing database, it must collect or confirm the database path and its photo storage root. Creating or registering a database is an administrator operation available at any time, not only during first run.
- **FR-007 — Script-based photo operations:** Photo-management operations must be executable through independent tools in `src/scripts/`. The web service must invoke these tools rather than duplicate their domain logic. Missing operations must be implemented as additional script tools or as explicit extensions to existing tools.
- **FR-008 — Required database operations:** The tools must cover database creation, adding photos, consistency checks, setting tags, and searching photos.
- **FR-009 — Extensible photo navigation:** Photos must be navigable in a tree whose default hierarchy is year, month, then day. The design must allow additional tree organizations to be added without redesigning the page.
- **FR-010 — Tree and image layout:** The photo view must show navigation on the left and images on the right. Selecting a tree node must show all photos belonging to that node and its descendant nodes.
- **FR-011 — Selection and collections:** Users must be able to select photos and add them to a collection. Users must be able to create a collection before adding photos to it.
- **FR-012 — Per-user collection persistence:** A user's collections must persist across sessions and be manageable by that user, including deletion. Collection data must be stored outside the photo database, in that user's container-local home directory or other user-specific profile data persisted outside the container's writable layer.
- **FR-013 — Alternate collection navigation:** The image view must allow switching between the date tree and the user's collections.
- **FR-014 — Bulk tag updates:** A control bar must allow the user to set tags on the currently selected photos.
- **FR-015 — Collection download:** Users must be able to download the photos in a collection. A selected subset of a collection should be downloadable as well.
- **FR-016 — Photo upload:** Users must be able to upload one or more photos from selected files or a selected directory. Directory selection must include supported photos in all descendant directories. The service must pass each uploaded photo to the `add_image` tool so that it is registered in the selected database and stored using the configured photo organization. Upload failures must be reported without hiding successful or failed file outcomes.
- **FR-017 — Docker first-run setup:** An operator must be able to initialize and start the Docker deployment using a setup script. On an empty account state, the script must guide secure creation of the first container-local administrator. There must be no built-in administrator account or default password, and first-admin creation must not be exposed as an unauthenticated web flow.
- **FR-018 — Deployment data-directory modes:** The operator must be able to prepare external catalog and photo directories either by supplying one base directory, beneath which the setup script creates the required `catalogs/` and `photos/` directories, or by supplying both directory paths explicitly, in which case both must already exist. The script must use exactly one of these modes.
- **FR-019 — Docker access recovery:** Before creating host data directories or starting deployment, the setup script must verify access to the Docker daemon. For a permission-denied error on the standard Docker socket, it must explain the issue and offer an interactive, opt-in way to add the current account to the `docker` group. It must not continue deployment until the operator starts a new login session.
- **FR-020 — Administrator account management UI:** An authenticated container-local administrator must be able to list and manage Photo Tools Linux accounts through the web UI. The UI must support creating regular and administrator accounts, resetting passwords, changing administrator status, disabling and re-enabling accounts, and removing accounts. Every operation must be authorized server-side. The first administrator must still be created only through operator-controlled Docker bootstrap; public self-registration is not allowed.
- **FR-021 — Administrator profile and access management:** An authenticated container-local administrator must be able to manage database profiles through the web UI at any point in the deployment lifecycle. Administrators must be able to list every registered profile, create a new database profile or register an existing one, and grant or revoke access for existing, active container-local accounts per profile. Regular users may select only profiles whose explicit allowlist contains their UID. Profile creation, registration, granting, and revocation must be authorized server-side; administrator status alone must not grant data access to a profile.
- **FR-022 — Signed-in user identity in the top bar:** The top bar must display the Linux username of the authenticated container-local account next to the sign-out control. The display must be plaintext and must not expose roles, UIDs, or account metadata beyond the username. The indicator must be omitted when no valid session is present or the username cannot be resolved.

### 1.2 Non-functional requirements

- **NFR-001 — Credential handling:** Passwords must be verified against the container's Linux account authentication mechanism (for example, container-local PAM); host accounts must not be assumed or queried. Plaintext passwords must never be persisted by Photo Tools or written to application logs. Password hashes may exist only in the protected canonical Linux account state.
- **NFR-002 — Docker deployment and data boundary:** The web server and its account-management/authentication components must run in Docker. SQLite databases and photo files must remain outside the container and be made available only through explicitly configured host/external storage mounts. They must not be stored in the container image or writable layer.
- **NFR-003 — Persistent container user data:** Container-local account state and home directories must survive container recreation. Use dedicated persistent mounts or reproducible provisioning, with documented backup and restore procedures; do not rely on ephemeral container filesystem state.
- **NFR-004 — Filesystem boundaries:** Database and photo paths must resolve only within administrator-configured mount points. A browser request must not select arbitrary host paths, escape a mount, or read arbitrary files.
- **NFR-005 — Safe tool execution:** The service must invoke tools with argument arrays (not shell-composed command strings), enforce timeouts, capture exit status and diagnostics, and report failures explicitly.
- **NFR-006 — Backward compatibility:** Existing configurations and databases must remain usable. Any new photo-root setting or storage behavior must have a documented migration/compatibility path.
- **NFR-007 — Isolation:** Database selection and collection access must be checked on every request. Users must not be able to access another user's collections or an unassigned database.
- **NFR-008 — Maintainability:** The web layer must remain an orchestration and presentation layer; database and photo mutations must have script-level interfaces that can also be run independently.
- **NFR-009 — Responsiveness:** Long-running imports and consistency checks must not block web request workers. The interface must expose operation status and errors.
- **NFR-010 — Safe Docker setup:** The operator-facing setup script must accept configurable command-line parameters, validate Docker/Compose and external data roots, and be safe to rerun. It must not delete existing persistent volumes or pass/store/log passwords through command arguments or environment variables.
- **NFR-011 — Safe directory provisioning:** Directory input modes must be mutually exclusive and validated before service startup. Base-directory mode may create only the documented catalog/photo subdirectories; explicit-directory mode must not create missing paths. Both modes must reject invalid, overlapping, or unsafe roots and must not recursively change ownership, permissions, or contents of operator data. Existing persistent Docker named volumes must remain untouched.
- **NFR-012 — Safe Docker permission assistance:** The setup script must never change Docker socket permissions. It may add the current user to the `docker` group only after explicit interactive confirmation, must warn that membership grants root-equivalent host control, and must stop after the change with instructions to log out and back in.
- **NFR-013 — Secure web account administration:** Account-management pages and operations must require server-side authorization against the container-local administrator group; state-changing requests must have CSRF protection. The web process must remain unprivileged and use only a narrowly scoped, allowlisted in-container account-management helper; it must not receive general root access or a Docker socket. Plaintext passwords must not be passed in command arguments or environment variables, logged, or retained in application state; the helper must accept password input only through a bounded private input channel. Account administration must preserve stable UIDs, persistent protected account state, last-active-administrator protection, and account data on removal. Disabling, removing, or demoting a user must invalidate that user's existing sessions. Account actions must be auditable without recording credentials or password hashes.
- **NFR-014 — Secure profile management:** Profile-management pages and operations must require server-side authorization against the container-local administrator group; state-changing requests must have CSRF protection. Account names submitted for membership changes must be resolved to stable UIDs against the trusted, managed container-local account state on the server; browser-supplied UIDs, roles, or account metadata must never be trusted. Profile creation, registration, and mount validation must remain constrained to configured mount IDs and mount-relative paths. Registry updates must be atomic and must preserve all non-membership profile data (database configuration, photo root, owner, and profile identity). Changing a profile's allowlist must not modify, delete, or reassign database, photo, collection, or account data. Profile-management outcomes must be auditable without recording secrets or arbitrary host filesystem paths.

## 2. Current project baseline

For the current repository baseline, implementation status, and completed work, see the [web server implementation plan](./planning/webserver-implementation-plan.md). This concept captures requirements and target architecture; the implementation plan is the source of truth for project progress.

## 3. Proposed architecture

Use a small Python web application as a presentation, container-local authentication, and orchestration layer. Package it and the existing/new command-line tools in a Docker image. Keep the tools as the authoritative interface for photo and database operations.

```text
Browser
  |
  | HTTPS, session cookie, JSON/HTML requests
  v
Docker container
  |-- Web application (unprivileged runtime)
  |-- Container-local Linux accounts and authentication
  |-- Persistent /home and account/provisioning state
  |-- setup wizard and database registry
  |-- image/tree/collection views
  |-- upload staging, download streaming, job status
  |
  | subprocess calls with explicit --config and validated mount paths
  v
Independent tools in src/scripts/
  |
  v
Photo Tools library (src/lib/)
  |
  +--> host/external storage mounted into container --> SQLite databases
  +--> host/external storage mounted into container --> photo files

Persistent container-local home/profile data --> collections keyed by container UID and database
```

Host database and photo directories should be bind-mounted at administrator-selected, stable paths inside the container (for example `/srv/photo-tools/catalogs` and `/srv/photo-tools/photos`). The profile registry refers to these in-container mount paths; the setup wizard must offer only configured mounts, not arbitrary host paths. Home directories and account state should use dedicated persistent Docker mounts, separate from the host photo/database mounts.

The operator-facing deployment entry point is `websrv/docker-setup.sh`. It must offer two preferred ways to supply the external data roots:

1. **Base-directory mode:** accept one host directory and create the exact `catalogs/` and `photos/` child directories beneath it. Re-running this mode reuses those directories without clearing or modifying their contents.
2. **Explicit-directory mode:** accept both catalog and photo directory paths, require that both already exist, and fail with an actionable error if either is missing.

The modes are mutually exclusive. Docker Compose continues to create and manage the separate persistent account, profile, collection, and home named volumes; those volume-backed paths are not created under the host data directory. Existing exact-root creation options must retain documented compatibility or provide a clear migration path.

The web application should not open SQLite directly for domain operations and should not independently implement import, tag, or consistency logic. Tools should provide stable, machine-readable output (for example JSON on stdout), meaningful exit codes, and diagnostics on stderr. Existing human-readable CLI output can remain available for interactive use.

## 4. Configuration and setup

### 4.1 Database registry

Maintain a server-side registry of named database profiles. Each profile points to a dedicated Photo Tools JSON config and includes a stable profile ID, display name, container-visible database path, container-visible photo root, and access policy. The registry/configuration is persisted separately from the container image. Do not accept a config path or filesystem path directly from an untrusted browser request.

Extend the Photo Tools config with a photo-root setting, for example:

```json
{
  "db_path": "/mnt/photo-data/catalogs/family.db",
  "images_path": "/mnt/photo-data/photos/family",
  "image_extensions": [".jpg", ".jpeg", ".png", ".bmp", ".gif"]
}
```

For compatibility, the tool layer should treat a missing `images_path` as the existing database-relative storage behavior until the profile is explicitly migrated. The registry should define which container-local Linux users may use each profile. The example paths are container mount points backed by storage outside Docker; the host paths that supply those mounts are configured by the operator, not by the browser.

### 4.2 Setup assistant

When the registry contains no configured profiles, show a setup wizard with two paths:

1. **Create a database:** collect a profile name and choose a database mount and photo mount from the administrator-configured mounts; validate the in-container paths and permissions; create a dedicated config; invoke the database-creation tool; then register the profile.
2. **Use an existing database:** choose an existing database path and photo root from the configured mounts; run a read-only schema/health validation; require explicit repair or migration rather than silently changing the database; create a dedicated config and register it.

The setup process must not overwrite existing config files. Failed validation or tool execution must leave the profile unregistered and display an actionable error.

## 5. Script/tool interface

Retain the current scripts and add capabilities where needed. A proposed initial tool surface is:

| Tool | Responsibility |
|---|---|
| `create_db.py` | Create a database for an explicit config. |
| `add_image.py` | Import an uploaded or staged photo into the configured photo root and database; optionally apply initial tags. |
| `consistence_check.py` | Report schema and data consistency; destructive repair or duplicate deletion must require explicit user action and confirmation. |
| `search_images.py` | Search by date and tags, with pagination and structured output. |
| `set_tags.py` | Set tags for one or more selected image IDs. |
| New image listing/tree tool | Return tree nodes and paginated image metadata for a selected node or collection; support tree strategy selection. |
| New collections tool | Create, list, rename, and delete per-user collections, and add/remove image references. It must store collection metadata outside SQLite. |
| New export tool (or download job command) | Validate a collection or selected image IDs and prepare an archive for download. |
| New config/profile tool | Validate a config, inspect a database read-only, and create/register profiles without relying on `Config.ensure_file()` defaults. |

Tools should accept `--config` consistently. New mutating tools should provide clear success/failure status and avoid silent fallback behavior. Any JSON output schema should be versioned or documented so the web layer can depend on it.

## 6. User interface and workflows

### 6.1 Main photo view

- A top bar selects the active database profile and exposes upload and account actions.
- A left navigation panel switches between the **Date tree** and **Collections**.
- The default Date tree expands `year / month / day`. Selecting a year shows photos in that year; selecting a month shows that month's photos; selecting a day shows that day's photos. A node's result includes its descendants.
- The right panel presents a paginated, responsive thumbnail grid with selection controls.
- A selection control bar supports adding selected photos to a collection and setting tags.

The tree component should consume a generic node structure (ID, label, child state/count, and query selector), rather than hard-coding year/month/day in the UI. A date-tree strategy is the initial implementation; future strategies can include folder or tag groupings.

### 6.2 Collections

Collections are per-user, per-database lists of stable image identifiers. Store them in the user's container-local home directory (or equivalent profile data), outside SQLite, keyed by container-local Linux UID and database profile ID. Persist the home/profile location on a dedicated Docker volume so it survives container replacement. Prefer atomic file replacement and a lock or equivalent synchronization for concurrent updates. Deleting a collection must not delete its photos or database records.

Opening a collection displays its photos in the same grid as the date tree. The user can add/remove selected photos, rename or delete the collection, and download all or selected members. Missing image references should be reported and removable without corrupting the rest of the collection.

### 6.3 Upload

Uploads should first be written to a size-limited temporary staging area. The photo workspace should expose one upload button that opens an accessible source chooser for multiple files or a directory. Directory selection must include supported photos recursively from descendant directories. Validate each file as an allowed image type, then invoke `add_image.py` with the selected profile config; process files independently so one rejected file does not prevent the remaining photos from being attempted. The existing importer requires EXIF creation time and skips images without it; the web UI must communicate that current limitation. Do not report a successful upload until the tool confirms registration. Clean up staged files on success and failure.

## 7. Authentication, authorization, and operational safety

- Authenticate against Linux accounts managed inside the container through container-local PAM or an equivalent mechanism. Do not depend on host accounts or mount host password databases into the container.
- Use HTTPS, secure/HttpOnly/SameSite session cookies, CSRF protection for state-changing requests, login rate limiting, and session expiry.
- Map the authenticated container account to its stable UID. Check profile access and collection ownership on each operation. Account creation, password reset, and account removal must use an explicitly defined administrative flow inside the container.
- Run the web process as a dedicated, unprivileged container-local account. If PAM authentication or account administration needs elevated access, isolate that capability in a narrowly scoped helper rather than running the web process as root.
- Mount external database and photo storage only at administrator-approved container paths, with only required read/write permissions. Restrict profile paths to those mount points; resolve paths before use and reject path traversal, symlink escapes, and unsafe archive members.
- Do not mount the Docker socket or host `/etc/passwd`, `/etc/shadow`, or host home directories into the application container. Keep account/home persistence in explicitly managed Docker volumes and document their backup/restore lifecycle.
- Invoke child processes without a shell. Apply per-operation timeouts, resource limits, upload limits, and bounded output capture. Log operation ID, user UID, profile ID, tool name, exit status, and duration, but never passwords or session secrets.
- Treat consistency repair, duplicate removal, database creation, and collection deletion as explicit operations. Require confirmation in the UI where they can alter or remove data.

## 8. Suggested API boundaries

Exact routes depend on the chosen web framework, but the web layer should expose operations equivalent to:

| Operation | Purpose |
|---|---|
| `GET /api/profiles` | List profiles accessible to the signed-in user. |
| `POST /api/profiles/setup` | Validate and create/register a profile through the setup tool using configured in-container mount paths. |
| `GET /api/tree?profile=…&strategy=date` | Return the selected profile's tree. |
| `GET /api/images?profile=…&node=…` | Return a page of images for a tree node. |
| `GET/POST/DELETE /api/collections` | List, create, or delete the signed-in user's collections. |
| `POST /api/collections/{id}/members` | Add/remove image references. |
| `POST /api/tags` | Set tags on selected images through `set_tags.py` or its batch extension. |
| `POST /api/uploads` | Stage and import uploaded images through `add_image.py`. |
| `POST /api/downloads` | Start a collection/selection export; return a job ID. |
| `GET /api/jobs/{id}` | Return status and any actionable operation error. |

Every route that accepts a profile, image, collection, or job ID must verify ownership/access before invoking a tool or returning a file.

## 9. Delivery sequence and acceptance checks

1. **Tool contracts and storage paths:** Add explicit `images_path` support while preserving legacy config behavior. Add machine-readable output and focused tests for the existing tool interfaces.
2. **Profile setup and registry:** Implement create/register/validate flows and prove missing config leads to the wizard rather than implicit default creation.
3. **Image listing and date tree:** Implement paginated listings and a date-tree tool; test year/month/day selection and empty-date handling.
4. **Container-local login and core UI:** Add authentication against container-managed Linux accounts, profile authorization, date-tree browsing, image selection, and tag updates.
5. **Collections and downloads:** Add per-container-UID collection storage in persistent container-local home/profile data, collection management, archive generation, and authorization tests.
6. **Uploads and operational hardening:** Add staging, importer invocation, job handling, limits, and failure cleanup while writing photo/database changes only to configured external mounts.
7. **Docker deployment:** Build and run the service as a Docker image with persistent account/home/profile volumes and explicit host/external bind mounts for database and photo data; verify least privilege and restart/recreate behavior. The setup entry point must support both base-directory provisioning and validation of explicitly supplied existing data roots.

The first release is acceptable when a container-managed Linux user can authenticate, create or register a database profile on configured external mounts, browse photos by year/month/day, select photos, manage persistent collections in their container-local home/profile, apply tags, upload photos through the existing importer, and download a collection. User accounts and home/profile data must survive container replacement; database and photo files must remain outside the container. Unauthorized users must not access the profile, files, or collections. Tests must use temporary databases and photo roots, never the real photo workspace.
