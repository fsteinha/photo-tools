# Photo Tools Features and Requirement Trace

This catalog describes current Photo Tools capabilities and points to their
implementation and, for the web application, the requirements in the
[web server concept](../websrv/doc/project/webserver-concept.md).

The concept is the requirement source of truth:

- [Functional requirements FR-001 through FR-022](../websrv/doc/project/webserver-concept.md#11-functional-requirements)
- [Non-functional requirements NFR-001 through NFR-014](../websrv/doc/project/webserver-concept.md#12-non-functional-requirements)

[FR]: ../websrv/doc/project/webserver-concept.md#11-functional-requirements
[NFR]: ../websrv/doc/project/webserver-concept.md#12-non-functional-requirements

Some long-standing standalone CLI capabilities have no dedicated web-concept
requirement. Those rows are identified as CLI baseline behavior rather than
being assigned an unrelated requirement.

## Feature index

| Feature | What it provides | Requirement references |
|---|---|---|
| Standalone database setup and configuration | Explicit JSON config, database/photo roots, and separate CLI initialization/database creation steps. | [FR-007][FR], [FR-008][FR]; CLI-specific setup is an existing product capability outside the web concept. |
| Photo ingestion and organization | Add individual images or recursively scan a directory; read image metadata, compute hashes, organize using EXIF creation time, and register records. | [FR-007][FR], [FR-008][FR], [FR-016][FR]; [NFR-005][NFR], [NFR-006][NFR], [NFR-008][NFR] |
| Catalog consistency and duplicate handling | Inspect schema and registered files, identify missing/unregistered files and duplicates, and perform explicit repair/delete operations. | [FR-007][FR], [FR-008][FR]; [NFR-005][NFR], [NFR-006][NFR] |
| Search and tags | Search the photo tree by exact capture date, comma-separated tags, or both; all supplied tags must match. Update tags by stable image identity. | [FR-007][FR], [FR-008][FR], [FR-014][FR]; [NFR-005][NFR], [NFR-008][NFR] |
| Web identity and account lifecycle | Authenticate container-managed Linux accounts through PAM, map requests to stable UIDs, persist account/home state, and let administrators manage users in the UI or through the operator CLI. | [FR-001][FR], [FR-002][FR], [FR-003][FR], [FR-020][FR], [FR-021][FR]; [NFR-001][NFR], [NFR-003][NFR], [NFR-013][NFR], [NFR-014][NFR] |
| Signed-in user identity | Show the Linux username of the signed-in container-local account in the top bar next to the sign-out control (plaintext, omitted when unavailable). | [FR-022][FR] |
| Profiles and first-run setup | Create or register multiple databases, show setup instead of silently choosing a database, restrict profile use to assigned users and approved mounts, and manage profile membership and creation at any time from the administrator Profiles page. | [FR-004][FR], [FR-005][FR], [FR-006][FR], [FR-021][FR]; [NFR-002][NFR], [NFR-004][NFR], [NFR-007][NFR], [NFR-014][NFR] |
| Photo navigation and grid | Browse a strategy-driven date tree and paginated image grid; a selected node includes its descendants. | [FR-009][FR], [FR-010][FR]; [NFR-008][NFR], [NFR-009][NFR] |
| Collections | Create and manage per-user/per-profile collections of stable image IDs, switch navigation to collections, and retain collection data outside SQLite. | [FR-011][FR], [FR-012][FR], [FR-013][FR]; [NFR-003][NFR], [NFR-007][NFR] |
| Bulk tag updates | Apply tags to the currently selected images from the web selection controls. | [FR-014][FR]; [NFR-005][NFR], [NFR-007][NFR] |
| Upload | Choose multiple files or a directory, recursively include descendant directories, stage safely, import through the existing image tool, and report individual outcomes. | [FR-016][FR]; [NFR-005][NFR], [NFR-009][NFR] |
| Collection and selection download | Produce a downloadable archive for a complete collection or selected subset. | [FR-015][FR]; [NFR-005][NFR], [NFR-009][NFR] |
| Background operation status | Keep long-running upload/export work out of request handling and expose owner-scoped job status and errors. | [NFR-005][NFR], [NFR-007][NFR], [NFR-009][NFR] |
| Docker initialization and repeatable start | Safely initialize a deployment, retain existing named volumes/data, bootstrap an administrator without defaults, and validate daemon/data-root conditions. | [FR-017][FR], [FR-018][FR], [FR-019][FR]; [NFR-002][NFR], [NFR-003][NFR], [NFR-010][NFR], [NFR-011][NFR], [NFR-012][NFR] |

Every `FR-*` and `NFR-*` identifier above refers to the linked concept
requirements sections. Use the identifiers to search directly within the
concept document.

## Standalone Photo Tools

The standalone interface is a set of command-line programs under
[`src/scripts/`](../src/scripts/) backed by the shared library in
[`src/lib/`](../src/lib/). Each operation receives an explicit config path;
database creation and config/directory preparation are separate operations.

### Catalog and photo lifecycle

- `init_cli.py` prepares a CLI configuration and its configured directories.
- `create_db.py` creates the SQLite catalog explicitly.
- `add_image.py` imports one image or walks a directory recursively. Import
  derives the organization date from EXIF creation metadata, creates the
  corresponding photo organization, and records database metadata. Images
  without required creation metadata are skipped and reported.
- The image library calculates MD5 and perceptual hashes used by catalog and
  duplicate workflows.

### Integrity, search, and metadata

- `consistence_check.py` reports catalog statistics, missing/unregistered
  files, duplicate records, and schema status. Repair and duplicate deletion
  require explicit options.
- `search_images.py` supports date and tag searches.
- `set_tags.py` changes tags on records selected by database ID or, for the
  text interface, image name.
- The database version module tracks schema version and supports explicit
  repair paths while preserving documented legacy photo-root behavior.

The core CLI behaviors are baseline Photo Tools capabilities. Their web
integration is covered by [FR-007][FR]/[FR-008][FR] and database/photo
compatibility by [NFR-006][NFR]; the concept does not separately specify every
standalone CLI option.

## Web application

The web application adds browser workflows while keeping operations in the
existing tool layer. It is divided into these capability groups:

### Identity, profiles, and access

- Login uses managed container-local Linux accounts and PAM rather than host
  users or a second application password database.
- Sessions map to stable container UIDs. Each profile, collection, and job is
  checked against that identity at operation time.
- Administrators can create and manage container-local accounts through the
  Users page; Linux/PAM remains the account authority and the operator CLI
  remains available for bootstrap and recovery. Passwords and hashes are never
  shown in the UI, and account role/status changes invalidate existing
  sessions.
- A first-run setup assistant creates or registers profiles using only
  operator-approved container mount roots; it does not pick or create an
  implicit default database.
- Administrators manage database profiles on a dedicated Profiles page: they
  see every registered profile, grant or revoke access for existing accounts
  per profile, and create or register additional databases at any time. The
  browser submits account names only; the server resolves them to stable
  UIDs against managed account state. A regular user without an assigned
  profile sees a clear no-profile state instead of setup controls.

**Requirements:** [FR-001][FR]-[FR-006][FR], [FR-017][FR], [FR-020][FR], [FR-021][FR];
[NFR-001][NFR], [NFR-002][NFR], [NFR-003][NFR], [NFR-004][NFR],
[NFR-007][NFR], [NFR-013][NFR], and [NFR-014][NFR].

### Browse and organize photos

- The default date tree groups images by year, month, day, with an Undated
  grouping for images that lack usable dates. Tree strategies return generic
  nodes; the interface does not hard-code the hierarchy.
- The image grid is paginated and supports selecting image IDs.
- The toolbar search accepts an exact date in `YYYY-MM-DD` form and/or
  comma-separated tags. When multiple tags are supplied, every tag must match;
  pagination and tag actions retain the active search.
- Collections are separate from SQLite and contain references, not photo
  bytes. Users can create, rename, delete, and edit membership without
  deleting catalog rows or image files.
- Selected images can receive bulk tag updates.

**Requirements:** [FR-009][FR]-[FR-014][FR]; [NFR-003][NFR], [NFR-007][NFR],
[NFR-008][NFR], and [NFR-009][NFR].

### Upload and download

- Uploads are staged under a size-limited temporary area, validated, and
  passed to `add_image.py`. Directory input includes supported descendants;
  results identify successes and failures per file.
- Downloads create archives for a collection or selected image IDs. Long
  operations are represented by bounded, owner-scoped jobs whose status and
  errors can be checked separately.

**Requirements:** [FR-015][FR], [FR-016][FR]; [NFR-005][NFR], [NFR-007][NFR],
and [NFR-009][NFR].

### Deployment and operations

- `tools/init.sh` delegates to `websrv/docker-setup.sh`, which validates
  Docker, configures only the selected host data roots, builds the image,
  securely bootstraps a first administrator when needed, starts Compose, and
  waits for health.
- `tools/start.sh` uses the private saved deployment settings for later
  build/start operations. It checks daemon access and reports the published
  browser URL after the service becomes healthy.
- Account/profile/collection/home persistence uses Compose named volumes;
  catalogs and photos use separate operator-selected external bind mounts.
  Directory creation modes and permission recovery are explicit and safe to
  rerun.

**Requirements:** [FR-017][FR]-[FR-019][FR]; [NFR-002][NFR], [NFR-003][NFR],
[NFR-010][NFR], [NFR-011][NFR], and [NFR-012][NFR].

See the [detailed web server architecture](./webserver-architecture.md) for
component interactions, data persistence, privilege boundaries, and the full
script/source map.

