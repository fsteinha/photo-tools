# Photo Tools Architecture

This document describes the repository as an implemented product: the
standalone photo-management CLI and library, plus the optional Docker-based
web application built on the same tools.

## Documentation map

- [Feature catalog and concept requirement trace](./photo-tools-features.md)
- [Detailed web server architecture](./webserver-architecture.md)
- [Web server requirements and target design](../websrv/doc/project/webserver-concept.md)
- [Operator manual](./webserver-manual.md)
- [Documentation index](./README.md)

The concept is authoritative for web-server requirement IDs. This document
describes current implementation boundaries; task completion status belongs
in the [implementation plan](../websrv/doc/project/planning/webserver-implementation-plan.md).

## Product context

Photo Tools has two ways to use the photo-processing capabilities:

1. **Standalone CLI:** an operator or user runs command-line tools directly
   against an explicit JSON configuration, SQLite catalog, and photo root.
2. **Web application:** a browser talks to a Flask application in Docker. The
   web layer authenticates users, authorizes profile access, and invokes the
   same domain tools through a restricted subprocess interface.

The web server is an additional interface, not a second implementation of
database and image operations.

```mermaid
flowchart LR
    Operator["CLI user / operator"]
    Browser["Photo Tools user"]
    Proxy["Optional HTTPS reverse proxy"]
    HostPort["Compose-published HTTP port<br/>127.0.0.1:8000 by default"]
    Compose["Docker Compose"]
    Web["Flask web application<br/>Gunicorn, unprivileged user"]
    Runner["Fixed tool runner"]
    CLITools["Photo operation tools<br/>src/scripts/"]
    Library["Shared domain library<br/>src/lib/"]
    Config["Explicit JSON config"]
    Catalog["SQLite catalog"]
    Photos["Photo files"]
    ContainerState["Named volumes<br/>accounts, profiles, collections, home"]
    DeployScripts["Operator scripts<br/>init / setup / start"]

    Operator -->|"Direct command"| CLITools
    CLITools --> Library
    Library --> Config
    Config --> Catalog
    Config --> Photos

    Browser -->|"HTTPS"| Proxy
    Proxy -->|"HTTP"| HostPort
    HostPort --> Compose
    Compose --> Web
    Web --> Runner
    Runner -->|"argument arrays, JSON result"| CLITools
    Web --> ContainerState
    DeployScripts --> Compose
    DeployScripts -. "select and validate bind roots" .-> Catalog
    DeployScripts -. "select and validate bind roots" .-> Photos
```

By default, the Compose port is bound to the Docker host's loopback interface.
An external reverse proxy is optional and is not included in this repository.
The web application is configured for secure browser sessions; deployments
that expose it to browsers must provide the appropriate HTTPS endpoint.

## Shared photo-processing core

The CLI and web application converge on the same script and library layers:

```mermaid
flowchart TD
    CLI["Standalone CLI invocation"]
    WebUI["Web page / JSON API request"]
    Routes["Flask routes and authorization"]
    Runner["ToolRunner<br/>fixed IDs, argument arrays, limits"]
    Script["src/scripts command"]
    Config["Validated per-operation config"]
    DB["SQLite database"]
    Image["Image helper<br/>hashes and EXIF metadata"]
    FS["Configured photo root"]

    CLI --> Script
    WebUI --> Routes --> Runner --> Script
    Script --> Config
    Script --> DB
    Script --> Image
    Image --> FS
```

`src/lib/config.py` validates the explicit database and photo paths.
`src/lib/cpigdb.py` owns database operations; `src/lib/image.py` handles image
metadata and hashes. The web server does not open SQLite to perform photo
domain mutations: it invokes fixed script tools with explicit configuration
and validates their structured results.

## Storage boundaries

| Data | Standalone CLI | Web deployment |
|---|---|---|
| Configuration | Operator-selected JSON file | Per-profile JSON config in persistent profile state; contains container-visible mount paths |
| Catalog | SQLite database at `db_path` | Host/external catalog root bind-mounted at `/mnt/photo-data/catalogs` |
| Photos | Configured `images_path` (or documented legacy location) | Host/external photo root bind-mounted at `/mnt/photo-data/photos` |
| User accounts and homes | Not managed by the standalone CLI | Dedicated `accounts` and `home` Compose named volumes |
| Profiles, mount inventory, and jobs | Not managed by the standalone CLI | `profiles` Compose named volume |
| Collections | Not managed by the standalone CLI | `collections` Compose named volume; references image IDs, not image bytes |
| Temporary upload/export data | CLI operation-specific temporary paths | `/tmp` tmpfs; staging and generated artifacts are ephemeral |
| Web sessions | Not applicable | Process memory; discarded on container restart/recreation |

The image contains code and dependencies, not operator catalogs or photos.
The web container does not mount the Docker socket or host account databases.
See the [web server architecture](./webserver-architecture.md#4-storage-and-persistence-model)
for the complete runtime persistence model.

## Script and entry-point map

### Standalone and shared CLI tools

| Script / command | Role |
|---|---|
| [`src/scripts/init_cli.py`](../src/scripts/init_cli.py) | Prepare explicit standalone CLI config and required directories; does not create the SQLite database. |
| [`src/scripts/create_db.py`](../src/scripts/create_db.py) | Create the configured SQLite database. |
| [`src/scripts/add_image.py`](../src/scripts/add_image.py) / `photo-add-image` | Add one image or recursively import a directory; uses EXIF creation time for the configured organization and registers image metadata. |
| [`src/scripts/consistence_check.py`](../src/scripts/consistence_check.py) | Report database/schema consistency, missing or unregistered files, and duplicates; explicit options enable repair/deletion operations. |
| [`src/scripts/search_images.py`](../src/scripts/search_images.py) | Search by date and tags. |
| [`src/scripts/set_tags.py`](../src/scripts/set_tags.py) | Update tags for selected database image records. |
| [`src/scripts/list_images.py`](../src/scripts/list_images.py) / `photo-list-images` | Return stable, paginated image metadata for the web interface. |
| [`src/scripts/tree_tool.py`](../src/scripts/tree_tool.py) / `photo-tree` | Produce a tree using an explicit strategy; the initial strategy groups by date. |
| [`src/scripts/profile_tool.py`](../src/scripts/profile_tool.py) / `photo-profile-tool` | Validate profile configs, inspect databases, and create/register profiles within approved mount roots. |
| [`src/scripts/collections_tool.py`](../src/scripts/collections_tool.py) / `photo-collections` | Manage per-user/profile collection metadata and image-ID membership outside SQLite. |
| [`src/scripts/export_tool.py`](../src/scripts/export_tool.py) / `photo-export` | Prepare an archive for a collection or selected image IDs. |

The web-facing commands use versioned JSON output, explicit configuration,
meaningful exit status, and stderr diagnostics. The human-oriented CLI remains
available for direct operations.

### Installation and Docker lifecycle scripts

| Script | Role |
|---|---|
| [`install.sh`](../install.sh) | Create/configure the Python virtual environment, install the package and dependencies, and optionally install the CLI with `pipx`. |
| [`photo-tool.sh`](../photo-tool.sh) | Convenience helper for installing/activating the local virtual environment or launching a shell in it. |
| [`tools/init.sh`](../tools/init.sh) | One-time deployment entry point; delegates Docker access checks, root preparation, first-admin bootstrap, Compose startup, and health verification to `websrv/docker-setup.sh`, then saves private non-secret start settings. |
| [`websrv/docker-setup.sh`](../websrv/docker-setup.sh) | Authoritative Docker initializer; validates daemon/Compose and data roots, builds, bootstraps the first administrator when needed, starts the service, and waits for health. |
| [`websrv/docker-build.sh`](../websrv/docker-build.sh) | Shared Docker image build entry point used by initialization and regular starts. |
| [`tools/start.sh`](../tools/start.sh) | Reads saved settings, checks Docker/Compose, builds and starts the saved Compose project, checks health, and prints the published browser URL. |
| [`tools/test-start.sh`](../tools/test-start.sh) | Compatibility wrapper that forwards to `tools/start.sh`. |
| [`src/websrv/account_admin.py`](../src/websrv/account_admin.py) / [`src/websrv/account_service.py`](../src/websrv/account_service.py) / [`websrv/pam/photo_account.c`](../websrv/pam/photo_account.c) | Container-local Linux account policy for the administrator UI and operator CLI, behind a restricted helper. |
| [`test/run.sh`](../test/run.sh) | Run the isolated system and unit/regression test suites. |
| [`tools/generate_test_images.py`](../tools/generate_test_images.py) | Generate test photo fixtures; not a production import or deployment tool. |

## Runtime and source maps

The Docker image is built from [`websrv/Dockerfile`](../websrv/Dockerfile)
through [`websrv/docker-build.sh`](../websrv/docker-build.sh), which is shared
by initialization and regular starts, and launched by
[`websrv/docker-compose.yml`](../websrv/docker-compose.yml).
The container entrypoint is
[`src/websrv/container_runtime.py`](../src/websrv/container_runtime.py);
deployment wiring is in [`src/websrv/wsgi.py`](../src/websrv/wsgi.py).

For web authentication, authorization, profile setup, jobs, collections,
upload/export, and UI components, use the detailed
[web server architecture](./webserver-architecture.md). For capability
descriptions with requirement references, use the
[feature catalog](./photo-tools-features.md).

