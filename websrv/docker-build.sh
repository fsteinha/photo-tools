#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: docker-build.sh [options]

Build a Docker Compose service image. Run from the repository root or pass a
Compose file explicitly. PHOTO_TOOLS_CATALOG_ROOT and PHOTO_TOOLS_PHOTO_ROOT
must be set when required by the Compose configuration.

Options:
  --compose-file FILE  Compose file (default: docker-compose.yml beside this script)
  --project-name NAME  Compose project name (default: photo-tools)
  --service NAME       Service to build (default: web)
  --no-cache           Do not use Docker's build cache
  --pull               Always attempt to pull a newer base image
  -h, --help           Show this help
EOF
}

fail() {
    printf 'Error: %s\n' "$1" >&2
    return 1
}

parse_args() {
    local script_dir
    script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
    COMPOSE_FILE="${PHOTO_TOOLS_COMPOSE_FILE:-$script_dir/docker-compose.yml}"
    PROJECT_NAME="${PHOTO_TOOLS_COMPOSE_PROJECT:-photo-tools}"
    SERVICE=web
    NO_CACHE=false
    PULL=false

    while (($#)); do
        case "$1" in
            --compose-file)
                (($# >= 2)) || { fail "Missing value for --compose-file."; return 1; }
                COMPOSE_FILE="$2"
                shift 2
                ;;
            --project-name)
                (($# >= 2)) || { fail "Missing value for --project-name."; return 1; }
                PROJECT_NAME="$2"
                shift 2
                ;;
            --service)
                (($# >= 2)) || { fail "Missing value for --service."; return 1; }
                SERVICE="$2"
                shift 2
                ;;
            --no-cache)
                NO_CACHE=true
                shift
                ;;
            --pull)
                PULL=true
                shift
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
}

validate_inputs() {
    [[ -f "$COMPOSE_FILE" ]] || {
        fail "Compose file does not exist: $COMPOSE_FILE"
        return 1
    }
    [[ "$PROJECT_NAME" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || {
        fail "Project name must start with a lowercase letter or digit and contain only lowercase letters, digits, underscores, or hyphens."
        return 1
    }
    [[ "$SERVICE" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || {
        fail "Service name must start with a lowercase letter or digit and contain only lowercase letters, digits, underscores, or hyphens."
        return 1
    }
}

main() {
    local docker
    local -a build_args
    parse_args "$@"
    validate_inputs

    docker="$(command -v docker)" || {
        fail "Docker CLI is unavailable. Install Docker Engine and the Compose v2 plugin."
        return 1
    }
    if ! "$docker" info --format '{{.ServerVersion}}' >/dev/null 2>&1; then
        fail "Docker Engine is not reachable. Start the daemon and check the active Docker context and account access."
        return 1
    fi
    if ! "$docker" compose version >/dev/null 2>&1; then
        fail "Docker Compose v2 is unavailable. Install or enable the Compose plugin."
        return 1
    fi
    "$docker" compose --file "$COMPOSE_FILE" --project-name "$PROJECT_NAME" config --quiet || {
        fail "The Compose configuration is invalid."
        return 1
    }

    build_args=(build)
    if [[ "$NO_CACHE" == true ]]; then
        build_args+=(--no-cache)
    fi
    if [[ "$PULL" == true ]]; then
        build_args+=(--pull)
    fi
    "$docker" compose --file "$COMPOSE_FILE" --project-name "$PROJECT_NAME" \
        "${build_args[@]}" "$SERVICE" || {
        fail "Docker could not build the Compose service image."
        return 1
    }
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
