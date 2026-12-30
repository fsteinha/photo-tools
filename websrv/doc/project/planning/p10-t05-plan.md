# P10-T05 Implementation Plan — One-Time Init and Simple Docker Start

**Work-plan status:** Done

**Requirements:** FR-017, FR-018, NFR-003, NFR-010, NFR-011, NFR-012

**Dependencies:** P9-T10, P10-T01, P10-T02, P10-T03, P10-T04.

## Goal and scope

Make the normal start/build path a single short command after one-time setup.
Operators should create or reuse their catalog and photo directories once,
then start or rebuild the Photo Tools image without repeating directory setup,
Docker group guidance, first-admin bootstrap, or Compose options.

Keep `websrv/docker-setup.sh` as the authoritative initializer: it already
validates directory modes, provisions only the selected roots, builds the
image, safely bootstraps the first administrator, starts Compose, and waits for
health. Add a small `tools/init.sh` entry point that delegates to it and saves
the deployment's non-secret settings only after initialization succeeds.
Add `tools/start.sh` to load those saved settings, use a shared image-build
entry point, and start the Compose service; Docker's build cache should make
unchanged rebuilds cheap.

Replace the current `tools/test-start.sh` behavior. It must not try to start
the host Docker service with `sudo systemctl`, because that requires host
privileges and does not work on systems without systemd. The start script
should check whether Docker is usable, provide a concise actionable message if
the daemon is not running or accessible, and stop without privilege changes.

## Commands and saved state

One-time initialization:

```bash
bash tools/init.sh --data-root "$HOME/tmp/photo-tools-data" --project-name photo
```

Normal start (also builds/rebuilds the image if required):

```bash
bash tools/start.sh
```

### Example: adopt an existing Photo Tools deployment

When the Docker Engine and an existing Photo Tools deployment are already
available, reuse the exact same catalog root, photo root, and Compose project
name that deployment already uses. This attaches to/reconciles the existing
Compose project and its named volumes; it must not create another project or
replace existing state. Use the same Compose file too. Existing active
administrator and named-volume state must be reused without another
first-admin prompt.

```bash
bash tools/init.sh \
  --catalog-root "$HOME/tmp/photo-tools-data/catalogs" \
  --photo-root "$HOME/tmp/photo-tools-data/photos" \
  --project-name photo

bash tools/start.sh
```

If the existing deployment uses a non-default Compose file, supply its path
with `--compose-file`. If it already runs as project `photo-tools`, do not
silently switch to `photo`: use `--project-name photo-tools` so Compose reuses
the same named volumes and service.

### Example: create a new deployment from scratch

For a first deployment, `--data-root` creates/reuses exactly the `catalogs/`
and `photos/` children. The initializer builds the image, creates/reuses
Compose-managed persistent volumes, performs the secure first-administrator
bootstrap if needed, starts the service, and verifies health.

```bash
bash tools/init.sh \
  --data-root "$HOME/tmp/photo-tools-data" \
  --project-name photo

bash tools/start.sh
```

### Example: create a new deployment from two existing directories

When the operator already created both data directories and does not want the
initializer to create either one, initialize in explicit-directory mode:

```bash
bash tools/init.sh \
  --catalog-root "$HOME/data/photo-tools/catalogs" \
  --photo-root "$HOME/data/photo-tools/photos" \
  --project-name photo

bash tools/start.sh
```

Init must reject either missing directory and leave directory contents and
ownership unchanged.

### Example: use a custom Compose file or separate deployment state

When keeping more than one deployment, choose a distinct project and explicit
state-file path, and pass the same state file to subsequent starts:

```bash
bash tools/init.sh \
  --data-root "$HOME/data/photo-tools-test" \
  --project-name photo-test \
  --compose-file "$HOME/src/photo-tools/websrv/docker-compose.yml" \
  --state-file "$HOME/.config/photo-tools/test.json"

bash tools/start.sh --state-file "$HOME/.config/photo-tools/test.json"
```

This example must not overwrite the default deployment's saved settings. The
exact project name, roots, Compose path, and state-file path are shown in
successful init output, without credentials.

### Common command after any successful init

The first initialization requires the terminal needed by the existing
first-admin bootstrap. It does not create a default account or password.
After any of the initialization examples above has completed successfully,
ordinary starts use only:

```bash
bash tools/start.sh
```

For deployments initialized with `--state-file`, repeat that option on each
start. The start command rebuilds/reuses the image and does not create
directories, volumes, or administrator accounts.

### Exercise every documented scenario

The operator manual must include complete init-then-start command sequences
for adopting an existing deployment, a fresh base-directory setup, fresh
explicit existing directories, and a custom Compose/state-file deployment.
Clearly mark which commands prompt for first-admin setup and which one reuses
existing account/volume state. Each sequence must state the expected
directories and settings-file path and the expected non-destructive behavior.

Before calling P10-T05 done, execute every documented sequence as a
throwaway-workspace acceptance scenario using Docker/Compose command doubles
or the isolated Compose runner. The cases must verify Compose arguments,
configuration-file contents/location, root creation versus no-creation,
project/volume reuse, and that the following `tools/start.sh` uses the saved
settings. For any command that cannot safely be exercised on the current
host, record the exact limitation and the equivalent isolated test evidence;
never use a production Docker context or real photo/catalog roots.

The existing Compose file's path and the init settings-file path must be
distinguished explicitly in all examples: init does not copy or generate the
Compose YAML. Its default configuration path is
`${XDG_CONFIG_HOME:-$HOME/.config}/photo-tools/start.json`; its exact
resolved path is printed on success. A custom `--state-file` is used on every
start for that deployment.

The init command must accept the existing mutually exclusive data-root modes:
one `--data-root` or both existing `--catalog-root` and `--photo-root`. It may
also expose `--project-name`, `--compose-file`, and a configurable state-file
path. It must pass all deployment and bootstrap behavior through to
`websrv/docker-setup.sh`, not duplicate that security-sensitive implementation.

### Where initialization saves deployment settings

Initialization does **not** copy or generate a Docker Compose file. The
authoritative Compose file remains in the repository at
`websrv/docker-compose.yml` (or at the explicit path supplied with
`--compose-file`). The per-user settings file stores that resolved Compose
file path along with the project name and the two resolved data-root paths.

By default, save this file at
`${XDG_CONFIG_HOME:-$HOME/.config}/photo-tools/start.json`; when
`XDG_CONFIG_HOME` is unset, the full default is
`$HOME/.config/photo-tools/start.json`. Create its parent directory as needed
and restrict both directory/file permissions to the current user (0700/0600).
An explicit `--state-file PATH` option must allow alternate locations and
multiple saved deployments, with `tools/start.sh --state-file PATH` selecting
one. The normal no-argument start command reads the default file. Display the
exact path that was saved at successful init, without printing secret data.

Save only the resolved Compose file, project name, catalog root, and photo
root. Do not save credentials, tokens, Docker context authentication, or
environment dumps. Write atomically with restrictive permissions. The start
command must read and validate structured state without sourcing/evaluating
shell code. It must fail clearly if initialization has not completed or if
the saved file is malformed.

## File layout

- `tools/init.sh` — configurable one-time wrapper around `websrv/docker-setup.sh`.
- `tools/start.sh` — concise build/start command using saved init settings.
- `tools/test-start.sh` — remove or retain only as a compatibility wrapper to
  `tools/start.sh`; it must not start Docker Engine or embed separate roots.
- `test/test_docker_start.py` — command-double coverage for init state,
  configuration validation, build/start invocations, and daemon failures.
- `docs/webserver-manual.md` — explain one-time initialization versus the
  normal one-command start, with all lifecycle examples executed or covered by
  equivalent isolated acceptance tests.
- `websrv/README.md` — link the scripts and document their relation to the
  existing full deployment initializer.

## Safety and compatibility

- All scripts use Bash, `set -euo pipefail`, functions, a `main` entry point,
  and command-line options for configurable paths/project/settings.
- Run `shellcheck` on every changed/new shell script; if unavailable, report
  the required install command instead of silently skipping the check.
- Never invoke `sudo`, `systemctl`, or modify Docker group/socket permissions
  from the normal start path. Do not automatically start the host daemon.
- Never delete/prune named volumes or clear/recreate data roots.
- The init wrapper must preserve the existing setup script's terminal-only
  first-admin bootstrap and opt-in Docker permission assistance.
- Use only temporary paths, unique Compose project names, and Docker command
  doubles in tests; do not touch the operator's real Docker context/data.
- Ensure saved config paths handle spaces safely and cannot inject shell
  commands. Avoid `source`, `eval`, or constructing command text from stored
  settings.
- A Docker daemon availability error should explain that Docker Engine must
  be started by the host's normal service manager or desktop app, and that the
  user must have daemon permission; it should not attempt either repair.

## Acceptance criteria

- One-time init provisions the selected data roots once, delegates secure
  image build/bootstrap/health checks to `websrv/docker-setup.sh`, then stores
  validated non-secret settings with owner-only permissions.
- `bash tools/start.sh` from the repository root needs no repeated root or
  project flags after initialization, delegates image builds to
  `websrv/docker-build.sh`, then starts the Compose service.
- Normal start never invokes `sudo`, `systemctl`, account/group changes, or
  data-directory creation.
- Start fails with actionable guidance when init state is absent/malformed,
  a saved data root is missing, Compose is unavailable, or Docker daemon access
  is denied/unavailable. It must not attempt to repair Docker permissions.
- Start reuses the stored Compose project and roots so it cannot silently
  attach to a different deployment; existing named volumes remain untouched.
- The old `tools/test-start.sh` no longer hardcodes a different lifecycle or
  starts the host daemon.
- CLI parsing, `shellcheck`, Bash syntax, command-double tests, relevant
  deployment tests, and `git diff --check` pass.
- The operator manual includes complete init/start examples for an existing
  deployment, both fresh data-root modes, and custom Compose/state-file use;
  each documented sequence has been exercised in an isolated acceptance test.
- Init leaves the Compose YAML at its supplied/repository path and clearly
  reports the exact per-user `start.json` path where the start settings were
  written. The manual documents both paths and their distinct purposes.
- After successful startup, the start command prints the browser URL based on
  the effective Compose port mapping, and clearly reports if no URL mapping is
  available.

## Verification plan

- `bash -n tools/init.sh tools/start.sh tools/test-start.sh`
- `shellcheck tools/init.sh tools/start.sh tools/test-start.sh`
- `.photo_tool_env/bin/python -m pytest test/test_docker_start.py test/test_docker_setup.py test/test_websrv_deployment_config.py -q`
- `./test/run.sh --skip-install`
- `git diff --check`

Use temporary test config/data paths and Docker/Compose command doubles. Do not
run the initializer or start script against the developer's production Docker
context or photo/catalog directories.

## Implementation result

Implemented the lifecycle scripts and documentation:

- `tools/init.sh` delegates all provisioning/bootstrap/startup behavior to
  `websrv/docker-setup.sh`, then atomically writes only the resolved Compose
  file, project, catalog root, and photo root. The default state file is
  `$XDG_CONFIG_HOME/photo-tools/start.json` (or
  `$HOME/.config/photo-tools/start.json`); the settings directory/file use
  owner-only `0700`/`0600` permissions. The delegated Docker preflight runs
  before creating data roots; an unavailable daemon message directs the
  operator to start Docker and check the active context/access.
- `tools/start.sh` validates that structured state, checks the Docker CLI,
  Compose plugin, and daemon, then invokes `websrv/docker-build.sh` before
  starting Compose and waiting for container health. It queries the published
  Compose port and prints the browser URL after startup; if no mapping is
  available, it reports that explicitly. It does not create roots or alter
  host permissions. `--no-build` and `--health-timeout` are available.
- `tools/test-start.sh` is now a compatibility wrapper around
  `tools/start.sh`.
- The operator manual covers existing deployment reuse, both fresh root
  modes, separate Compose/state paths, the saved settings location, and the
  difference between the Compose YAML and its settings file. The README links
  both lifecycle scripts.
- `test/test_docker_start.py` exercises existing deployment reuse, successful
  first-admin bootstrap in both root modes, custom Compose/state-file
  selection, private atomic-state output, path-with-spaces handling,
  non-creation of missing explicit roots, malformed/missing/insecure state,
  unavailable roots/Compose/daemon, start invocations using saved roots and
  project names, and URL reporting from Docker Compose's actual port mapping.
  All Docker operations use temporary command doubles.

Verification:

- Focused Docker setup/start and deployment configuration tests: **40 passed**.
- `./test/run.sh --skip-install`: **10 system tests and 555 unit/regression
  tests passed** (40 warnings).
- Bash syntax, ShellCheck, `git diff --check`, and checks for privileged
  commands in the normal-start scripts passed.
- No live Docker deployment was run; lifecycle behavior was verified with
  isolated Docker/Compose command doubles as required.
