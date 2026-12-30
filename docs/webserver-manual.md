# Photo Tools Web Server — Operator Manual

This manual explains how to prepare, install, configure, use, maintain, back
up, and restore the Photo Tools web server. The web application is a user
interface and orchestration layer; the existing Photo Tools command-line tools
perform database and photo operations.

## Contents

1. [Before you begin](#1-before-you-begin)
2. [Install and start the server](#2-install-and-start-the-server)
3. [First login and profile setup](#3-first-login-and-profile-setup)
4. [Everyday use](#4-everyday-use)
5. [Manage user accounts](#5-manage-user-accounts)
6. [Manage database profiles and access](#6-manage-database-profiles-and-access)
7. [Start, stop, restart, and upgrade](#7-start-stop-restart-and-upgrade)
8. [Back up the deployment](#8-back-up-the-deployment)
9. [Restore to a new deployment](#9-restore-to-a-new-deployment)
10. [Troubleshooting](#10-troubleshooting)
11. [Data retention and safety](#11-data-retention-and-safety)

## 1. Before you begin

### Host requirements

- A running Docker Engine with the Docker Compose v2 plugin.
- Bash and Python 3 for the deployment scripts.
- A terminal for creating the first administrator.
- Docker daemon access for the account running setup. If access to the default
  Docker socket is denied, the script can offer an opt-in group change.
- Persistent host storage for the catalog databases and photos. Use either one
  base directory for automatic subdirectory creation or two existing
  directories.
- Sufficient disk space for the databases, photos, Docker image, backups, and
  temporary upload/export work.

The deployment has been validated with Docker Engine 29.10.2 and Compose 5.8.1.
Other supported Docker/Compose versions may work; use the current versions
recommended for your Linux distribution.

### Storage directories and permissions

Choose one of these layouts:

1. **One base directory** (the setup script creates the two child directories):

```text
/srv/photo-tools-data/
├── catalogs/
└── photos/
```

2. **Two explicitly selected, existing directories:**

```text
/srv/photo-tools/catalogs
/srv/photo-tools/photos
```

In the second layout, the directories must be different and must not contain
one another. The web process runs inside the container as UID/GID `10001`.
Make sure it can read the existing data and can write only where Photo Tools
operations require it. Use host ownership or ACLs as appropriate for your
environment. The setup script does not recursively change ownership or
permissions.

The base directory applies only to the external catalog/photo bind mounts.
Compose separately creates and manages the persistent `accounts`, `profiles`,
`collections`, and `home` named volumes; do not create or move those under the
base directory.

Before creating a profile, create the profile's database parent directory
under the catalog root and its photo root under the photo directory. Profile
setup does not create missing nested data directories. For example:

```bash
mkdir -p /srv/photo-tools/catalogs/family
mkdir -p /srv/photo-tools/photos/family
```

The container's web process runs as UID/GID `10001`. The catalog directory
that will contain a new database must also be writable and searchable by that
UID; a host-created directory owned by your login account may not grant it
access. For example, if the database path is `family/library.db`, grant access
to its existing parent directory like this:

```bash
sudo setfacl -m u:10001:rwx /srv/photo-tools/catalogs/family
sudo setfacl -d -m u:10001:rwx /srv/photo-tools/catalogs/family
```

Replace the example path with the directory corresponding to the database's
relative path. The default ACL lets files created there inherit access. This
does not recursively change ownership or permissions of existing data.
If setup reports a missing path, its error identifies the database or photo
mount and includes the submitted relative path, not the host's absolute path.

Do not place databases or photos inside the source checkout or Docker image.
The deployment keeps application state and external media separate.

### Network and HTTPS

The Compose service publishes its backend on host address `127.0.0.1`, port
`8000` by default. This listener speaks **plain HTTP**, not HTTPS. In
particular, `https://localhost:8000` is incorrect and produces
`ERR_SSL_PROTOCOL_ERROR`: the browser attempts TLS on a port that is serving
HTTP.

Use the backend URL for local health checks and as the reverse proxy's
upstream:

```text
http://127.0.0.1:8000
```

```bash
curl --fail http://127.0.0.1:8000/healthz
```

The web server sets secure session cookies and HSTS headers in production.
For browser use, configure a separate TLS reverse proxy and visit its HTTPS
address, for example `https://photos.example.net/`. The proxy terminates TLS
and forwards requests to `http://127.0.0.1:8000`; the proxy's browser-facing
port is commonly `443` and is independent of the backend port `8000`. This
deployment does not include or configure that proxy, so there is no
browser-facing HTTPS URL until one is set up. Do not expose the unencrypted
backend port directly to an untrusted network.

The default `127.0.0.1` bind is reachable only from the Docker host. If the
browser is on another machine, `localhost` refers to that client machine, not
the Docker host; use a reverse proxy on the server. Do not change the bind
address to a public interface unless the exposed network path is properly
protected.

Available configuration variables include:

| Variable | Default | Purpose |
|---|---:|---|
| `PHOTO_TOOLS_WEB_PORT` | `8000` | Host-side HTTP backend port published by Compose |
| `PHOTO_TOOLS_BIND_ADDRESS` | `127.0.0.1` | Host interface for that backend port |
| `PHOTO_TOOLS_TMPFS_SIZE` | `1g` | Size limit for temporary `/tmp` storage |
| `PHOTO_TOOLS_THREADS` | `4` | Number of request threads in the web process |

The server currently uses one Gunicorn process because sessions and login
rate-limiting state are process-local. Multiple worker processes are rejected;
do not increase worker count. Sessions are not persisted and users must sign
in again after a restart or container recreation.

## 2. Install and start the server

Run the commands from a clone of this repository. The setup script builds and
installs the application into the Docker image; a separate host-side Python
package installation is not required.

Run the one-time initializer from the repository root. Choose exactly one
directory mode and replace its example path with your actual storage location.
It delegates root provisioning, image build, first-admin bootstrap, and health
verification to `websrv/docker-setup.sh`, then saves only the deployment
settings needed by later starts.

Docker Engine must be running before initialization. Check the daemon and the
Compose plugin from the same terminal/account you will use for setup:

```bash
docker info --format '{{.ServerVersion}}'
docker compose version
```

Both `tools/init.sh` and `tools/start.sh` perform these checks automatically as
well. Init checks daemon access before creating data roots, building the image,
or bootstrapping an administrator; start checks before invoking Compose. If
`docker info` reports that `/var/run/docker.sock` or another configured socket
is missing, start Docker Engine with the host's service manager or Docker
Desktop, then retry. If the socket exists but access is denied, configure the
current account's Docker access before retrying.

The base-directory mode creates `catalogs/` and `photos/` beneath the
specified directory and reuses them on later runs:

```bash
bash tools/init.sh \
  --data-root /srv/photo-tools-data \
  --project-name photo-tools
```

Alternatively, explicit-directory mode requires both directories to exist:

```bash
bash tools/init.sh \
  --catalog-root /srv/photo-tools/catalogs \
  --photo-root /srv/photo-tools/photos \
  --project-name photo-tools
```

For an existing deployment, reuse its exact catalog root, photo root, Compose
file, and project name. This preserves the existing Compose-managed named
volumes and active administrator instead of creating a parallel deployment.
The default Compose YAML remains at `websrv/docker-compose.yml`; init does not
copy or generate it. Settings are written by default to
`${XDG_CONFIG_HOME:-$HOME/.config}/photo-tools/start.json` (or to the path
specified with `--state-file`). The file contains the resolved Compose path,
project name, catalog root, and photo root, but no credentials. Its containing
directory and file are restricted to the current user. Init prints the exact
settings-file path after success.

Unlike the low-level initializer's opt-in permission assistance described
below, `tools/start.sh` never invokes sudo, starts a host service, changes
group membership, changes socket permissions, or creates data directories.

### Complete init/start examples

Adopt an existing project named `photo` and the roots it already uses. The
active administrator and named volumes must already exist. Init reconciles
that same deployment; it does not switch project names or replace data:

```bash
bash tools/init.sh \
  --catalog-root "$HOME/tmp/photo-tools-data/catalogs" \
  --photo-root "$HOME/tmp/photo-tools-data/photos" \
  --project-name photo
bash tools/start.sh
```

With the default options, this saves settings at
`${XDG_CONFIG_HOME:-$HOME/.config}/photo-tools/start.json`; the Compose YAML
remains `websrv/docker-compose.yml`.

For a fresh deployment using one base directory, init creates only its
`catalogs/` and `photos/` children. The first run prompts for the initial
administrator username and secure password if the Compose project has no
active administrator:

```bash
bash tools/init.sh \
  --data-root "$HOME/tmp/photo-tools-data" \
  --project-name photo
bash tools/start.sh
```

The roots are `$HOME/tmp/photo-tools-data/catalogs` and
`$HOME/tmp/photo-tools-data/photos`; settings use the default
`${XDG_CONFIG_HOME:-$HOME/.config}/photo-tools/start.json`.

For a fresh deployment using two directories you created beforehand, init
requires both directories to exist and leaves their contents and ownership
unchanged. First-admin bootstrap is required if the project has no active
administrator:

```bash
mkdir -p "$HOME/data/photo-tools/catalogs" "$HOME/data/photo-tools/photos"
bash tools/init.sh \
  --catalog-root "$HOME/data/photo-tools/catalogs" \
  --photo-root "$HOME/data/photo-tools/photos" \
  --project-name photo
bash tools/start.sh
```

This uses the two pre-existing directories shown above and saves settings at
the default `${XDG_CONFIG_HOME:-$HOME/.config}/photo-tools/start.json`.

Use an explicit Compose path and settings file for a separate deployment. The
Compose YAML stays at the supplied path; the settings file records that path
and is not a Compose file. Pass the same state-file option to every later
start:

```bash
bash tools/init.sh \
  --data-root "$HOME/data/photo-tools-test" \
  --project-name photo-test \
  --compose-file "$HOME/src/photo-tools/websrv/docker-compose.yml" \
  --state-file "$HOME/.config/photo-tools/test.json"
bash tools/start.sh --state-file "$HOME/.config/photo-tools/test.json"
```

All examples use the same `tools/start.sh` command after init unless an
alternate state file was selected. Start rebuilds with Docker's build cache by
default; `--no-build` skips rebuilding for a start.

The account running this command must be able to use Docker and Compose. On
Linux, Docker-group membership grants root-equivalent control over the host;
grant it only to trusted operators. Before creating data directories or
building the image, the script checks access to the Docker daemon. If the
standard Docker socket denies access, it explains the risk and asks whether
to add the current account to the `docker` group. It makes no group change
unless you explicitly answer yes, and it never changes the socket's
permissions.

If you approve, the script adds the current account with `sudo usermod` when
running in a terminal, or `sudo -A usermod` when `SUDO_ASKPASS` is configured.
It then exits without creating the data directories or starting deployment.
Log out and back in (or restart the VS Code terminal) so the new group
membership takes effect, then rerun the setup command. If the prompt is
declined, unavailable in a noninteractive shell, or the privileged change
fails, setup stops and no deployment is started. If the account is already
in the group but the current shell has not received that membership, run
`newgrp docker` to open a shell with the new group, or log out and back in.
Verify that `id -nG` lists `docker` before retrying. If it does list `docker`
but Docker still denies access, ask an administrator to check the socket
ownership, permissions, and Docker context.

The two directory modes cannot be combined. If catalog/photo root environment
variables are set, unset them before using `--data-root`.

The script validates Docker/Compose and the selected storage roots, builds the
image, and checks the persistent account volume. If there is no active
administrator, it asks for an administrator username and opens the secure
in-container password prompt. Passwords are never supplied as command-line
options or environment variables. First-time setup requires an interactive
terminal and fails closed if the terminal is unavailable or bootstrap fails.

Supported setup-script options:

| Option | Meaning |
|---|---|
| `--data-root DIR` | Create/reuse `catalogs/` and `photos/` beneath one host directory |
| `--catalog-root DIR` | Existing host catalog/database directory; use with `--photo-root` |
| `--photo-root DIR` | Existing host photo directory; use with `--catalog-root` |
| `--compose-file FILE` | Compose file; defaults to `websrv/docker-compose.yml` |
| `--project-name NAME` | Compose project name; defaults to `photo-tools` |
| `--health-timeout SECONDS` | Maximum wait for healthy service; defaults to 90 |
| `--create-data-roots` | Legacy: create the exact explicit catalog/photo roots if missing |
| `--no-build` | Use an already-built image |
| `--help` | Show the script's usage |

In explicit-directory mode, missing directories are not created. The legacy
`--create-data-roots` option remains available for existing automation; new
deployments should prefer `--data-root` or pre-create and explicitly select
both roots.

Use the same project name and the same catalog/photo roots for normal reruns.
The script reuses existing account state and volumes; it does not delete
volumes.

For direct Compose commands in later sections, export the roots in each new
shell session. The setup script's command-line roots apply only to that
invocation:

```bash
export PHOTO_TOOLS_CATALOG_ROOT=/srv/photo-tools/catalogs
export PHOTO_TOOLS_PHOTO_ROOT=/srv/photo-tools/photos
```

### Confirm startup

The script reports success only after the Compose health check is healthy.
You can check status and liveness with:

```bash
docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools ps

curl http://127.0.0.1:8000/healthz
```

If you changed `PHOTO_TOOLS_WEB_PORT`, use that port in the health-check URL.
The host port remains local-only by default.

The health endpoint returns a small liveness response. It does not confirm
that a particular profile or photo library is usable.

To follow application logs:

```bash
docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools logs --follow --tail=100 web
```

Container and tool output is sent to the Docker log stream. Protect access to
logs and configure suitable retention. Do not enter passwords in commands,
shell history, environment variables, or support logs.

## 3. First login and profile setup

1. Make sure a TLS reverse proxy is configured to forward requests to the
   local service.
2. Open the HTTPS address of the server in a browser. The root address shows
   the sign-in page; credentials are submitted to `/login`.
3. Sign in with the first administrator account created by the setup script.
4. If no profile registry exists yet, an administrator signing in is taken to
   the **Profiles** page (see [Manage database profiles and access](#6-manage-database-profiles-and-access)),
   where the first database profile can be created or registered. A regular
   user without an assigned profile sees a message asking them to contact an
   administrator; they cannot use the setup assistant.

When creating a new database, choose **Create a new database**. When using an
existing database, choose **Register an existing database**. In either case:

- Give the profile a recognizable name.
- Choose the configured catalog mount and enter a path relative to it.
- Choose the configured photo mount. Enter a relative path, or leave the photo
  root path empty to use the entire selected photo mount.
- Set an existing container account as owner and choose which container
  accounts are allowed to use the profile.
- Confirm the operation before submitting.

The paths are relative to the selected mounts, not arbitrary host paths. Do
not enter absolute paths or `..` path components. For new database creation,
the target database must not already exist. For existing database registration,
the database must be readable and have a supported schema. Ensure that
database parent and photo-root directories already exist.

The setup page requires an account with the administrator role. If it reports
that administrator access is required, sign in with an administrator account
or have an administrator grant that role in **Manage users**. If it reports
that configured storage mounts could not be loaded, check the server logs and
confirm that the configured catalog and photo directories are mounted and
readable by the service.

## 4. Everyday use

### Browse photos

- In the top bar, the signed-in user's Linux username is shown next to
  **Sign out**. The indicator is plaintext and is omitted when no valid
  session is present.
- Select a profile from the header.
- Open **Photo tree** to browse the date-based hierarchy. The tree and
  collection list appear in the fixed left pane; photos appear in the main
  area.
- Use the action controls in the top bar to upload photos, apply tags, or
  add selected photos to the open collection. Tag and collection controls
  appear only when at least one photo is selected; upload is always available.
- Use **Upload photos** to choose either multiple files or a folder. Folder
  selection includes supported photos in nested subfolders. The importer
  requires an EXIF capture date; the default maximum size is 10 MiB per photo.
  Uploads are processed independently, so the status reports any photos that
  could not be imported while continuing with the rest. After a partial
  failure, review the listed file errors and refresh the page to see successful
  imports.
- Select a tree node to display its images.
- Use the **Search** controls in the top bar to filter by an exact date
  (`YYYY-MM-DD`), comma-separated tags, or both. When multiple tags are
  entered, photos must have every supplied tag. Use **Clear** to remove the
  search filters; pagination and tag actions retain the current search.
- Use the checkboxes to select images and the page controls to move between
  results.
- Missing files are shown as missing entries; the database record is not a
  guarantee that the image still exists at the configured photo path.

The visible tree and image list are scoped to the selected profile. Access is
checked by the server on each request; hiding a profile in the interface is
not the security boundary.

If you sign in but no profile is listed, your account has not been granted
access to any database yet. Ask an administrator to assign one from the
**Profiles** page; the selector updates on your next page load.

### Apply tags

1. Select one or more images in the grid.
2. Select one or more photos, then enter comma-separated tags in the tag
   control in the top bar. Tag controls appear when at least one photo is
   selected.
3. Submit **Apply tags** and review the success or error message.

Tags are applied through the Photo Tools command-line interface. If an
operation fails, review the message and server logs; do not assume that an
error page means the database was changed.

### Use collections

- Open **Collections** to view the collections for the selected profile.
- Enter a name and choose **Create** to make a collection.
- Select a collection to view its images.
- Use the available rename/delete controls to manage that collection.
- On the selected collection's photo view, select images and choose **Add
  selected to collection** in the top bar.
- Remove an image from a collection using its remove control.

Deleting a collection removes only the collection entry; it does not delete
photos or database records.

## 5. Manage user accounts

After signing in with an administrator account, open **Users** in the
navigation. The page lists managed container-local accounts with their
username, UID, administrator role, and active/disabled status. Passwords and
password hashes are never displayed. Profile access is managed separately in
profile setup; an administrator role does not automatically grant access to
every photo profile.

From **Users**, an administrator can:

- Create a regular user or another administrator by entering and confirming a
  password.
- Reset a user's password. The user must sign in again after the reset.
- Promote or demote an administrator, with an explicit confirmation.
- Disable or re-enable an account, with an explicit confirmation.
- Remove an account, with an explicit confirmation.

The last active administrator cannot be disabled, removed, or demoted. Account
role, password, and status changes revoke the affected user's existing
sessions. Account removal retains the user's home and collections; it does not
remove profile registrations or photos. Review profile access and retained
data separately.

The operator CLI remains available for first-administrator bootstrap and
recovery. Use the same Compose file and project name used to deploy the server.
In a shell where the catalog/photo roots are available to Compose, set:

```bash
export PHOTO_TOOLS_CATALOG_ROOT=/srv/photo-tools/catalogs
export PHOTO_TOOLS_PHOTO_ROOT=/srv/photo-tools/photos
```

List accounts:

```bash
docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools run --rm --no-deps web account list
```

Create a regular account:

```bash
docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools run --rm --no-deps web account create \
  --username alice
```

Create an administrator only when required:

```bash
docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools run --rm --no-deps web account create \
  --username operator2 --administrator
```

Reset a password, change an administrator role, enable/disable, or remove an
account:

```bash
docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools run --rm --no-deps web account reset-password \
  --username alice

docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools run --rm --no-deps web account set-administrator \
  --username alice --enabled true

docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools run --rm --no-deps web account disable \
  --username alice

docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools run --rm --no-deps web account enable \
  --username alice

docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools run --rm --no-deps web account remove \
  --username alice
```

Password commands prompt securely. Do not add a password to a command,
environment variable, or log. Operator-side disablement, removal, or
administrator-role changes also invalidate existing sessions on the next
request. Account state remains Linux/PAM-backed; first-admin creation remains
an interactive operator bootstrap and is not available from the UI.

## 6. Manage database profiles and access

Administrators manage database profiles from the **Profiles** page in the
navigation. The page is visible only to administrator accounts; ordinary users
never see it and cannot open its controls. Profile administration is separate
from account administration on the **Users** page: managing an account does not
grant or revoke access to any database.

The page has two parts:

- **Registered profiles** lists every database profile in the deployment,
  including ones you are not allowed to use yourself. For each profile it
  shows the display name, owner, mount IDs and mount-relative paths, and the
  accounts currently allowed to use the profile. Check or clear the accounts
  you want to allow and choose **Update access**. Changes take effect on the
  user's next request; no restart is needed. Revoking access does not delete
  the profile, its configuration, its database or photos, or the user's
  collections. Disabling an account for an allowlist entry keeps the entry,
  but a disabled account can never sign in, so it effectively loses access
  until re-enabled.
- **Create or register a database** runs the same guided flow as first-time
  setup. Choose **Create a new database** to provision a new catalog, or
  **Register an existing database** to register one that already exists. The
  same validation rules apply: paths are relative to the configured mounts,
  new databases must not already exist, and existing databases must be
  readable with a supported schema. Use this section at any time, not only
  during first run.

Important properties of the access model:

- Membership is explicit. Signing in as an administrator never grants access
  to a profile's photos, tree, tags, or collections. Grant your own account
  explicitly if you need data access.
- Only existing, active, managed accounts can be granted access. The server
  resolves usernames to stable account identifiers; nothing typed by the
  browser beyond the username list is trusted.
- A regular user with no assigned profile sees a clear no-profile message and
  is not shown setup controls. Ask an administrator to grant access; after
  the grant, reloading the page lists the profile in the selector.
- Changing access never modifies the database, photo files, collection data,
  or account state.

## 7. Start, stop, restart, and upgrade

After a successful `tools/init.sh`, the usual build-and-start command is:

```bash
bash tools/start.sh
```

It reads the saved project, Compose file, and data roots; rebuilds the `web`
image with Docker's cache and waits for the container's health status. For an
alternate deployment, pass its `--state-file` path. Use `--no-build` to skip
the image build. If the daemon is unavailable, the command explains that it
must be started and accessible; it makes no host privilege or permission
changes. Once healthy, it also prints the browser URL based on the published
Compose port. With the default settings, this is `http://127.0.0.1:8000`. If
the service is bound to all host interfaces, `localhost` is printed for use
on the Docker host; other devices need the host's network address.

Stop and start the service without removing its data:

```bash
docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools stop web

docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools start web
```

Stop and remove the container and network while retaining named volumes:

```bash
docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools down
```

Start it again:

```bash
docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools up -d
```

To build a new image and recreate the container using the same project and
volumes:

```bash
bash websrv/docker-build.sh \
  --compose-file websrv/docker-compose.yml \
  --project-name photo-tools \
  --service web

docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools up -d --force-recreate web
```

`websrv/docker-build.sh` is the shared image-build entry point used by
initialization and `tools/start.sh`. It checks Docker Engine, Compose, and the
Compose configuration before building. Use `--no-cache` for a clean rebuild
or `--pull` to refresh base images. The Compose file's required environment
variables, including the catalog and photo roots, must be set when invoking
the build script directly.

Container restarts and recreation invalidate sessions. Users must sign in
again. Persistent account, home, profile, and collection data stays in named
volumes as long as those volumes are not deleted.

## 8. Back up the deployment

Back up the four persistent volumes and both external roots as a single,
consistent backup set. Stop the service first to prevent changes while data is
being copied. The account archive contains password hashes; keep backup files
in a protected location outside the photo/catalog directories.

Set the project and source paths:

```bash
PROJECT=photo-tools
BACKUP_ROOT=/srv/backups
BACKUP_DIR="$BACKUP_ROOT/photo-tools-$(date -u +%Y%m%dT%H%M%SZ)"
CATALOG_ROOT=/srv/photo-tools/catalogs
PHOTO_ROOT=/srv/photo-tools/photos
mkdir -p "$BACKUP_ROOT"
mkdir -m 0700 "$BACKUP_DIR"

export PHOTO_TOOLS_CATALOG_ROOT="$CATALOG_ROOT"
export PHOTO_TOOLS_PHOTO_ROOT="$PHOTO_ROOT"

docker compose --file websrv/docker-compose.yml \
  --project-name "$PROJECT" stop web
```

Archive each named volume. The archive commands preserve numeric ownership
and permissions; the example uses the `alpine:3.21` image for `tar`:

```bash
docker run --rm --volume "${PROJECT}_accounts:/source:ro" \
  --volume "$BACKUP_DIR:/backup" alpine:3.21 \
  sh -ec 'tar -C /source -cpf /backup/accounts.tar . && chmod 0600 /backup/accounts.tar'

docker run --rm --volume "${PROJECT}_home:/source:ro" \
  --volume "$BACKUP_DIR:/backup" alpine:3.21 \
  sh -ec 'tar -C /source -cpf /backup/home.tar . && chmod 0600 /backup/home.tar'

docker run --rm --volume "${PROJECT}_profiles:/source:ro" \
  --volume "$BACKUP_DIR:/backup" alpine:3.21 \
  sh -ec 'tar -C /source -cpf /backup/profiles.tar . && chmod 0600 /backup/profiles.tar'

docker run --rm --volume "${PROJECT}_collections:/source:ro" \
  --volume "$BACKUP_DIR:/backup" alpine:3.21 \
  sh -ec 'tar -C /source -cpf /backup/collections.tar . && chmod 0600 /backup/collections.tar'

# The container creates the volume archives as root; make them operator-owned.
sudo chown --reference="$BACKUP_DIR" \
  "$BACKUP_DIR/accounts.tar" "$BACKUP_DIR/home.tar" \
  "$BACKUP_DIR/profiles.tar" "$BACKUP_DIR/collections.tar"
```

Back up the external roots using a host backup tool that preserves the
metadata needed by your storage. GNU tar example:

```bash
tar --numeric-owner --acls --xattrs \
  -cpf "$BACKUP_DIR/catalogs.tar" -C "$CATALOG_ROOT" .
tar --numeric-owner --acls --xattrs \
  -cpf "$BACKUP_DIR/photos.tar" -C "$PHOTO_ROOT" .
chmod 0600 "$BACKUP_DIR/catalogs.tar" "$BACKUP_DIR/photos.tar"
```

Verify the archives can be listed, record the project name and original roots
with the backup set, and restart the service:

```bash
for archive in accounts home profiles collections catalogs photos; do
  tar -tf "$BACKUP_DIR/$archive.tar" >/dev/null
done

docker compose --file websrv/docker-compose.yml \
  --project-name "$PROJECT" start web
```

Also keep a copy of the exact Compose configuration and any operator-managed
reverse-proxy configuration needed to restore the service.

## 9. Restore to a new deployment

Restore into a new project with fresh, empty volumes and new, empty host
directories. Do not extract an archive into a live, non-empty volume or an
existing photo/catalog directory. Preserve the backup files and original
deployment until the restored instance has been verified.

First choose a unique project name and verify none of its four volume names
exists. The loop below refuses to overwrite an existing volume and creates
the four empty targets:

```bash
BACKUP_DIR=/srv/backups/photo-tools-YYYYMMDDTHHMMSSZ
RESTORE_PROJECT=photo-tools-restore

for volume in accounts home profiles collections; do
  if docker volume inspect "${RESTORE_PROJECT}_${volume}" >/dev/null 2>&1; then
    printf 'Refusing to overwrite existing volume: %s\n' "${RESTORE_PROJECT}_${volume}" >&2
    exit 1
  fi
done

docker volume create "${RESTORE_PROJECT}_accounts"
docker volume create "${RESTORE_PROJECT}_home"
docker volume create "${RESTORE_PROJECT}_profiles"
docker volume create "${RESTORE_PROJECT}_collections"
```

Extract each matching archive into its corresponding new volume:

```bash
docker run --rm --volume "${RESTORE_PROJECT}_accounts:/target" \
  --volume "$BACKUP_DIR:/backup:ro" alpine:3.21 \
  tar -C /target -xpf /backup/accounts.tar

docker run --rm --volume "${RESTORE_PROJECT}_home:/target" \
  --volume "$BACKUP_DIR:/backup:ro" alpine:3.21 \
  tar -C /target -xpf /backup/home.tar

docker run --rm --volume "${RESTORE_PROJECT}_profiles:/target" \
  --volume "$BACKUP_DIR:/backup:ro" alpine:3.21 \
  tar -C /target -xpf /backup/profiles.tar

docker run --rm --volume "${RESTORE_PROJECT}_collections:/target" \
  --volume "$BACKUP_DIR:/backup:ro" alpine:3.21 \
  tar -C /target -xpf /backup/collections.tar
```

Restore the external catalog and photo archives to separate empty host
directories, preserving the original numeric ownership, ACLs, and extended
attributes as required:

```bash
sudo mkdir -p /srv/photo-tools-restore/catalogs
sudo mkdir -p /srv/photo-tools-restore/photos

sudo tar --numeric-owner --same-owner --acls --xattrs \
  -xpf "$BACKUP_DIR/catalogs.tar" \
  -C /srv/photo-tools-restore/catalogs
sudo tar --numeric-owner --same-owner --acls --xattrs \
  -xpf "$BACKUP_DIR/photos.tar" \
  -C /srv/photo-tools-restore/photos
```

Check the restored roots and permissions. Then start the new Compose project
using those roots:

```bash
./websrv/docker-setup.sh \
  --catalog-root /srv/photo-tools-restore/catalogs \
  --photo-root /srv/photo-tools-restore/photos \
  --project-name "$RESTORE_PROJECT" \
  --no-build
```

Confirm health, account listing, profile access, collections, and expected
external data before switching users to the restored deployment. The stored
mount inventory uses stable in-container mount points; host paths can differ
if they are mounted at the same container paths. Users must sign in again
because sessions are not backed up.

## 10. Troubleshooting

### First setup fails

- Confirm Docker and Compose v2 are installed and usable by the operator.
- Confirm both roots exist, are different, and do not contain one another.
- Confirm the operator has an interactive terminal for first-admin setup.
- Confirm the administrator username follows the local account naming rules.
- Do not start the web service manually to bypass a failed bootstrap.

### Service does not become healthy

Check Compose status and logs:

```bash
docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools ps
docker compose --file websrv/docker-compose.yml \
  --project-name photo-tools logs --tail=200 web
```

Check that an active administrator exists and that the configured roots are
available. Do not bypass the health check or run Gunicorn directly as an
unauthenticated service.

### Login works only intermittently or cookie is missing

Use HTTPS through the configured reverse proxy. Secure session cookies are not
sent by browsers over plain HTTP. Keep the service to one worker process; the
runtime rejects multiple workers because sessions are held in process memory.

### Profile setup reports an unavailable or invalid path

Use a path relative to the selected mount, verify it contains no parent
traversal, and create the required database parent or photo-root directories
before setup. Confirm that the container service identity can access them.

### Mount inventory mismatch after restore

The profile volume stores the configured mount mapping and the service fails
closed if that mapping does not match the deployment. Ensure that the
restored catalog/photo host roots are mounted to the expected container paths.
Do not edit `mounts.json` by hand; plan a controlled migration if mount
locations need to change.

## 11. Data retention and safety

- `docker compose down` removes the service container/network but keeps named
  volumes.
- Never use `docker compose down --volumes` or Docker volume pruning as normal
  maintenance. Those operations can permanently delete account, home, profile,
  and collection data.
- The account volume contains sensitive password hashes; protect it like
  credential material.
- The home, profile, and collection volumes are persistent user data and need
  regular backups.
- Catalog databases and photos are external host data; back them up separately
  but consistently with the volumes.
- Do not store passwords in shell history, command arguments, environment
  variables, or logs.
- Do not mount the Docker socket or host account files into the service.
