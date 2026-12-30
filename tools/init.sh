#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage:
  init.sh --data-root DIR [options]
  init.sh --catalog-root DIR --photo-root DIR [options]

Initialize a Photo Tools Compose deployment once, then save its non-secret
settings for tools/start.sh.
Docker daemon access is checked before any data roots are created.

Options:
  --data-root DIR          Create/reuse catalogs/ and photos/ beneath DIR
  --catalog-root DIR       Existing catalog directory; use with --photo-root
  --photo-root DIR         Existing photo directory; use with --catalog-root
  --compose-file FILE      Compose YAML (default: repository websrv/docker-compose.yml)
  --project-name NAME      Compose project (default: photo-tools)
  --state-file FILE        Settings path (default: XDG_CONFIG_HOME/photo-tools/start.json)
  --health-timeout SEC     Health timeout passed to docker-setup.sh
  --create-data-roots      Legacy explicit-root creation option
  --no-build               Skip image build during this initialization
  -h, --help               Show this help

The Compose file remains at its selected path. Settings are written only after
docker-setup.sh completes successfully. No credentials are saved.
EOF
}

fail() {
    printf 'Error: %s\n' "$1" >&2
    return 1
}

parse_args() {
    local script_dir
    script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
    REPOSITORY_ROOT="$(cd -- "$script_dir/.." && pwd -P)"
    SETUP_SCRIPT="$REPOSITORY_ROOT/websrv/docker-setup.sh"
    DATA_ROOT=""
    DATA_ROOT_SET=false
    CATALOG_ROOT="${PHOTO_TOOLS_CATALOG_ROOT:-}"
    PHOTO_ROOT="${PHOTO_TOOLS_PHOTO_ROOT:-}"
    COMPOSE_FILE="${PHOTO_TOOLS_COMPOSE_FILE:-$REPOSITORY_ROOT/websrv/docker-compose.yml}"
    PROJECT_NAME="${PHOTO_TOOLS_COMPOSE_PROJECT:-photo-tools}"
    STATE_FILE="${PHOTO_TOOLS_START_STATE_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/photo-tools/start.json}"
    HEALTH_TIMEOUT="${PHOTO_TOOLS_HEALTH_TIMEOUT:-90}"
    CREATE_DATA_ROOTS=false
    BUILD_IMAGE=true

    while (($#)); do
        case "$1" in
            --data-root)
                (($# >= 2)) || { fail "Missing value for --data-root."; return 1; }
                DATA_ROOT="$2"
                DATA_ROOT_SET=true
                shift 2
                ;;
            --catalog-root)
                (($# >= 2)) || { fail "Missing value for --catalog-root."; return 1; }
                CATALOG_ROOT="$2"
                shift 2
                ;;
            --photo-root)
                (($# >= 2)) || { fail "Missing value for --photo-root."; return 1; }
                PHOTO_ROOT="$2"
                shift 2
                ;;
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
            --state-file)
                (($# >= 2)) || { fail "Missing value for --state-file."; return 1; }
                STATE_FILE="$2"
                shift 2
                ;;
            --health-timeout)
                (($# >= 2)) || { fail "Missing value for --health-timeout."; return 1; }
                HEALTH_TIMEOUT="$2"
                shift 2
                ;;
            --create-data-roots)
                CREATE_DATA_ROOTS=true
                shift
                ;;
            --no-build)
                BUILD_IMAGE=false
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
    [[ -x "$SETUP_SCRIPT" ]] || {
        fail "The deployment initializer is unavailable: $SETUP_SCRIPT"
        return 1
    }
    [[ -n "$STATE_FILE" ]] || {
        fail "The settings-file path must not be empty."
        return 1
    }
    [[ "$PROJECT_NAME" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || {
        fail "The Compose project name must use lowercase letters, digits, hyphens, or underscores."
        return 1
    }
    [[ "$HEALTH_TIMEOUT" =~ ^[1-9][0-9]*$ ]] || {
        fail "The health timeout must be a positive number of seconds."
        return 1
    }

    if [[ "$DATA_ROOT_SET" == true ]]; then
        [[ -n "$DATA_ROOT" ]] || { fail "--data-root must not be empty."; return 1; }
        [[ -z "${PHOTO_TOOLS_CATALOG_ROOT:-}" && -z "${PHOTO_TOOLS_PHOTO_ROOT:-}" ]] || {
            fail "--data-root cannot be combined with catalog/photo root environment variables."
            return 1
        }
        [[ -z "$CATALOG_ROOT" && -z "$PHOTO_ROOT" ]] || {
            fail "--data-root cannot be combined with --catalog-root or --photo-root."
            return 1
        }
        [[ "$CREATE_DATA_ROOTS" == false ]] || {
            fail "--data-root cannot be combined with --create-data-roots."
            return 1
        }
    else
        [[ -n "$CATALOG_ROOT" && -n "$PHOTO_ROOT" ]] || {
            fail "Specify --data-root or both --catalog-root and --photo-root."
            return 1
        }
    fi

    command -v realpath >/dev/null 2>&1 || {
        fail "realpath is required."
        return 1
    }
    command -v python3 >/dev/null 2>&1 || {
        fail "Python 3 is required to save deployment settings."
        return 1
    }
    COMPOSE_FILE="$(realpath -e -- "$COMPOSE_FILE")" || {
        fail "The Compose file could not be resolved."
        return 1
    }
    [[ -f "$COMPOSE_FILE" ]] || {
        fail "The Compose file must be a regular file."
        return 1
    }
}

run_initializer() {
    local -a setup_args
    setup_args=(--compose-file "$COMPOSE_FILE" --project-name "$PROJECT_NAME" --health-timeout "$HEALTH_TIMEOUT")
    if [[ "$DATA_ROOT_SET" == true ]]; then
        setup_args+=(--data-root "$DATA_ROOT")
    else
        setup_args+=(--catalog-root "$CATALOG_ROOT" --photo-root "$PHOTO_ROOT")
        if [[ "$CREATE_DATA_ROOTS" == true ]]; then
            setup_args+=(--create-data-roots)
        fi
    fi
    if [[ "$BUILD_IMAGE" == false ]]; then
        setup_args+=(--no-build)
    fi

    "$SETUP_SCRIPT" "${setup_args[@]}"
}

resolve_roots() {
    if [[ "$DATA_ROOT_SET" == true ]]; then
        local resolved_data_root
        resolved_data_root="$(realpath -e -- "$DATA_ROOT")" || {
            fail "The initialized data root could not be resolved."
            return 1
        }
        CATALOG_ROOT="$resolved_data_root/catalogs"
        PHOTO_ROOT="$resolved_data_root/photos"
    fi
    CATALOG_ROOT="$(realpath -e -- "$CATALOG_ROOT")" || {
        fail "The initialized catalog root could not be resolved."
        return 1
    }
    PHOTO_ROOT="$(realpath -e -- "$PHOTO_ROOT")" || {
        fail "The initialized photo root could not be resolved."
        return 1
    }
    [[ -d "$CATALOG_ROOT" && -d "$PHOTO_ROOT" ]] || {
        fail "Both initialized data roots must be directories."
        return 1
    }
}

save_settings() {
    python3 - "$STATE_FILE" "$COMPOSE_FILE" "$PROJECT_NAME" "$CATALOG_ROOT" "$PHOTO_ROOT" <<'PY'
import json
import os
import stat
import sys
import tempfile

state_path, compose_file, project_name, catalog_root, photo_root = sys.argv[1:]
parent = os.path.abspath(os.path.dirname(state_path) or ".")
os.makedirs(parent, mode=0o700, exist_ok=True)
parent_stat = os.stat(parent, follow_symlinks=False)
if not stat.S_ISDIR(parent_stat.st_mode) or parent_stat.st_uid != os.getuid():
    raise SystemExit("Settings directory must be a directory owned by the current user.")
if stat.S_IMODE(parent_stat.st_mode) & 0o077:
    raise SystemExit("Settings directory must not be accessible to group or other users.")

payload = {
    "schema_version": 1,
    "compose_file": compose_file,
    "project_name": project_name,
    "catalog_root": catalog_root,
    "photo_root": photo_root,
}
fd, temporary_path = tempfile.mkstemp(prefix=".start-", suffix=".json", dir=parent)
try:
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary_path, state_path)
    directory_fd = os.open(parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)
except BaseException:
    try:
        os.unlink(temporary_path)
    except FileNotFoundError:
        pass
    raise
PY
}

main() {
    parse_args "$@"
    validate_inputs
    run_initializer
    resolve_roots
    save_settings || {
        fail "Deployment started, but settings could not be saved. Correct the settings path/permissions and rerun init."
        return 1
    }
    printf 'Deployment settings saved to: %s\n' "$(realpath -m -- "$STATE_FILE")"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
