#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: start.sh [--state-file FILE] [--no-build] [--health-timeout SECONDS]

Start the initialized Photo Tools Compose deployment. The image is rebuilt
with Docker's build cache by default. This command never creates data roots
or changes Docker permissions. Docker daemon access is checked before Compose
is started.

Options:
  --state-file FILE        Settings file written by tools/init.sh
  --no-build               Start without rebuilding the image
  --health-timeout SECONDS Maximum health wait (default: 90)
  -h, --help               Show this help
EOF
}

fail() {
    printf 'Error: %s\n' "$1" >&2
    return 1
}

parse_args() {
    STATE_FILE="${PHOTO_TOOLS_START_STATE_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/photo-tools/start.json}"
    HEALTH_TIMEOUT="${PHOTO_TOOLS_HEALTH_TIMEOUT:-90}"
    BUILD_IMAGE=true

    while (($#)); do
        case "$1" in
            --state-file)
                (($# >= 2)) || { fail "Missing value for --state-file."; return 1; }
                STATE_FILE="$2"
                shift 2
                ;;
            --no-build)
                BUILD_IMAGE=false
                shift
                ;;
            --health-timeout)
                (($# >= 2)) || { fail "Missing value for --health-timeout."; return 1; }
                HEALTH_TIMEOUT="$2"
                shift 2
                ;;
            -h|--help)
                usage
                exit 0
                ;;
            *)
                fail "Unknown option: $1"
                return 1
                ;;
        esac
    done
    [[ "$HEALTH_TIMEOUT" =~ ^[1-9][0-9]*$ ]] || {
        fail "The health timeout must be a positive number of seconds."
        return 1
    }
}

run_start() {
    local script_dir build_script
    script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
    build_script="$script_dir/../websrv/docker-build.sh"
    python3 - "$STATE_FILE" "$HEALTH_TIMEOUT" "$BUILD_IMAGE" "$build_script" <<'PY'
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from urllib.parse import urlsplit

state_path, timeout_text, build_text, build_script = sys.argv[1:]
timeout = int(timeout_text)

def fail(message, status=1):
    print(f"Error: {message}", file=sys.stderr)
    raise SystemExit(status)

try:
    state_stat = os.stat(state_path, follow_symlinks=False)
except FileNotFoundError:
    fail(f"No initialized deployment settings found at {state_path}. Run bash tools/init.sh first.")
if not stat.S_ISREG(state_stat.st_mode) or state_stat.st_uid != os.getuid():
    fail("The settings file must be a regular file owned by the current user.")
if stat.S_IMODE(state_stat.st_mode) & 0o077:
    fail("The settings file must not be accessible to group or other users.")

try:
    with open(state_path, "r", encoding="utf-8") as handle:
        settings = json.load(handle)
except (OSError, UnicodeError, json.JSONDecodeError):
    fail("The deployment settings file is unreadable or malformed.")

required = {
    "schema_version",
    "compose_file",
    "project_name",
    "catalog_root",
    "photo_root",
}
if not isinstance(settings, dict) or set(settings) != required or settings["schema_version"] != 1:
    fail("The deployment settings file has an unsupported structure. Run init again.")

compose_file = settings["compose_file"]
project_name = settings["project_name"]
catalog_root = settings["catalog_root"]
photo_root = settings["photo_root"]
if not all(isinstance(value, str) and value and "\n" not in value and "\x00" not in value
           for value in (compose_file, project_name, catalog_root, photo_root)):
    fail("The deployment settings contain invalid values. Run init again.")
if not os.path.isabs(compose_file) or not os.path.isfile(compose_file):
    fail("The saved Compose file is unavailable. Reinitialize with its current path.")
if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project_name):
    fail("The saved Compose project name is invalid. Reinitialize the deployment.")
if not os.path.isdir(catalog_root) or not os.path.isdir(photo_root):
    fail("A saved catalog/photo directory is unavailable. Restore it or reinitialize with the correct paths.")
catalog_resolved = os.path.realpath(catalog_root)
photo_resolved = os.path.realpath(photo_root)
if catalog_resolved == photo_resolved or catalog_resolved.startswith(photo_resolved + os.sep) or photo_resolved.startswith(catalog_resolved + os.sep):
    fail("Saved catalog and photo directories must be distinct and non-overlapping.")

docker = shutil.which("docker")
if docker is None:
    fail("Docker CLI is unavailable. Install Docker Engine and the Compose v2 plugin.")

def docker_call(arguments, *, capture=False):
    return subprocess.run(
        [docker, *arguments],
        env={
            **os.environ,
            "PHOTO_TOOLS_CATALOG_ROOT": catalog_resolved,
            "PHOTO_TOOLS_PHOTO_ROOT": photo_resolved,
        },
        text=True,
        capture_output=capture,
        check=False,
    )

compose_prefix = ["compose", "--file", compose_file, "--project-name", project_name]
compose_version = docker_call(["compose", "version"], capture=True)
if compose_version.returncode != 0:
    fail("Docker Compose v2 is unavailable. Install or enable the Compose plugin.")

daemon = docker_call(["info", "--format", "{{.ServerVersion}}"], capture=True)
if daemon.returncode != 0:
    details = (daemon.stderr or daemon.stdout).strip().replace("\n", " ")[:300]
    fail(
        "Docker Engine is not running or this account cannot access it. "
        "Start Docker using the host service manager or Docker Desktop, then retry. "
        "This script does not use sudo or change permissions."
        + (f" Docker reported: {details}" if details else "")
    )

config = docker_call([*compose_prefix, "config", "--quiet"], capture=True)
if config.returncode != 0:
    details = (config.stderr or config.stdout).strip().replace("\n", " ")[:300]
    fail("The saved Compose configuration is invalid." + (f" {details}" if details else ""))

if build_text == "true":
    build = subprocess.run(
        [
            build_script,
            "--compose-file", compose_file,
            "--project-name", project_name,
            "--service", "web",
        ],
        env={
            **os.environ,
            "PHOTO_TOOLS_CATALOG_ROOT": catalog_resolved,
            "PHOTO_TOOLS_PHOTO_ROOT": photo_resolved,
        },
        check=False,
    )
    if build.returncode != 0:
        fail("The Photo Tools image could not be built.")

up_args = [*compose_prefix, "up", "-d", "web"]
up = docker_call(up_args)
if up.returncode != 0:
    fail("Photo Tools could not be started. Review the Docker Compose output.")

deadline = time.monotonic() + timeout
while time.monotonic() < deadline:
    container = docker_call([*compose_prefix, "ps", "-q", "web"], capture=True)
    container_id = container.stdout.strip() if container.returncode == 0 else ""
    if container_id:
        health = subprocess.run(
            [docker, "inspect", "--format", "{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}", container_id],
            text=True,
            capture_output=True,
            check=False,
        )
        if health.returncode != 0:
            fail("The Photo Tools container health status could not be read.")
        state = health.stdout.strip()
        if state == "healthy":
            published = docker_call([*compose_prefix, "port", "web", "8000"], capture=True)
            if published.returncode != 0 or not published.stdout.strip():
                details = (published.stderr or published.stdout).strip().replace("\n", " ")[:300]
                fail(
                    "Photo Tools is healthy, but its browser URL could not be determined. "
                    "Check that the Compose service publishes container port 8000."
                    + (f" Docker reported: {details}" if details else "")
                )
            urls = []
            for mapping in published.stdout.splitlines():
                try:
                    address = urlsplit(f"//{mapping.strip()}")
                    host = address.hostname
                    port = address.port
                except ValueError:
                    host = None
                    port = None
                if not host or port is None or address.path or address.query or address.fragment:
                    fail("Docker Compose returned an invalid host-port mapping for web:8000.")
                if host in ("0.0.0.0", "::"):
                    host = "localhost"
                if ":" in host:
                    host = f"[{host}]"
                urls.append(f"http://{host}:{port}")
            print("Photo Tools is healthy.")
            for url in urls:
                print(f"Open in your browser: {url}")
            print(f"Settings: {os.path.realpath(state_path)}")
            raise SystemExit(0)
        if state in ("unhealthy", "none"):
            fail("The Photo Tools container did not report a healthy state.")
    time.sleep(1)

fail(f"Photo Tools did not become healthy within {timeout} seconds.")
PY
}

main() {
    parse_args "$@"
    command -v python3 >/dev/null 2>&1 || {
        fail "Python 3 is required to validate the saved deployment settings."
        return 1
    }
    run_start
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
