#!/usr/bin/env bash
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: docker-setup.sh (--data-root DIR | --catalog-root DIR --photo-root DIR) [options]

Options:
  --data-root DIR           Create catalogs/ and photos/ beneath this directory
  --catalog-root DIR        Existing catalog directory (explicit-directory mode)
  --photo-root DIR          Existing photo directory (explicit-directory mode)
  --compose-file FILE       Compose file (default: docker-compose.yml beside this script)
  --project-name NAME       Isolated Compose project name (default: photo-tools)
  --health-timeout SECONDS  Maximum health wait (default: 90)
  --create-data-roots       Legacy: create the exact missing catalog/photo directories
  --no-build                Use the existing image instead of building it
  -h, --help                Show this help

Use either --data-root or both explicit roots, not both modes. Existing roots
may also be supplied through PHOTO_TOOLS_CATALOG_ROOT and
PHOTO_TOOLS_PHOTO_ROOT. Passwords are entered only by the in-container
interactive bootstrap command; they are never accepted as script options.
Docker socket permission denial is checked before directory creation; any
docker-group change requires interactive confirmation.
EOF
}

fail() {
    printf 'Error: %s\n' "$1" >&2
    return 1
}

parse_args() {
    local script_dir
    script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
    DATA_ROOT=""
    DATA_ROOT_SET=false
    COMPOSE_FILE="${PHOTO_TOOLS_COMPOSE_FILE:-$script_dir/docker-compose.yml}"
    PROJECT_NAME="${PHOTO_TOOLS_COMPOSE_PROJECT:-photo-tools}"
    CATALOG_ROOT="${PHOTO_TOOLS_CATALOG_ROOT:-}"
    PHOTO_ROOT="${PHOTO_TOOLS_PHOTO_ROOT:-}"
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
    if [[ "$DATA_ROOT_SET" == true ]]; then
        [[ -n "$DATA_ROOT" ]] || { fail "--data-root must not be empty."; return 1; }
        [[ -z "$CATALOG_ROOT" && -z "$PHOTO_ROOT" ]] || {
            fail "--data-root cannot be combined with catalog/photo root options or environment variables."
            return 1
        }
        [[ "$CREATE_DATA_ROOTS" == false ]] || {
            fail "--data-root cannot be combined with --create-data-roots."
            return 1
        }
    else
        [[ -n "$CATALOG_ROOT" ]] || { fail "Set --catalog-root or PHOTO_TOOLS_CATALOG_ROOT."; return 1; }
        [[ -n "$PHOTO_ROOT" ]] || { fail "Set --photo-root or PHOTO_TOOLS_PHOTO_ROOT."; return 1; }
    fi
    [[ -f "$COMPOSE_FILE" ]] || { fail "The Compose file is unavailable."; return 1; }
    [[ "$PROJECT_NAME" =~ ^[a-z0-9][a-z0-9_-]*$ ]] || {
        fail "The Compose project name must use lowercase letters, digits, hyphens, or underscores."
        return 1
    }
    [[ "$HEALTH_TIMEOUT" =~ ^[1-9][0-9]*$ ]] || {
        fail "The health timeout must be a positive number of seconds."
        return 1
    }

    if ! command -v docker >/dev/null 2>&1; then
        fail "Docker is required."
        return 1
    fi
    docker compose version >/dev/null 2>&1 || {
        fail "Docker Compose v2 is required."
        return 1
    }
    command -v python3 >/dev/null 2>&1 || {
        fail "Python 3 is required to validate the account command output."
        return 1
    }
}

offer_docker_group_setup() {
    local username user_groups process_groups answer
    printf 'Docker socket access was denied.\n' >&2
    printf "Membership in the 'docker' group grants root-equivalent control of this host.\n" >&2

    if ! command -v getent >/dev/null 2>&1 || ! getent group docker >/dev/null 2>&1; then
        fail "The docker group is unavailable. Ask an administrator to configure Docker access."
        return 1
    fi
    username="$(id -un)" || {
        fail "The current account name could not be determined."
        return 1
    }
    [[ "$username" != "root" ]] || {
        fail "The process is already root. Ask an administrator to check Docker socket permissions."
        return 1
    }
    user_groups="$(id -nG "$username")" || {
        fail "The current account's group membership could not be checked."
        return 1
    }
    if [[ " $user_groups " == *" docker "* ]]; then
        process_groups="$(id -nG)" || {
            fail "The active process groups could not be checked."
            return 1
        }
        if [[ " $process_groups " != *" docker "* ]]; then
            fail "This account is already in the docker group, but the current shell has not received that membership. Run 'newgrp docker' or log out and back in, verify 'id -nG' includes docker, then retry."
        else
            fail "The current process already has docker-group access, but the socket still denies access. Ask an administrator to check the socket ownership, permissions, and Docker context."
        fi
        return 1
    fi

    if [[ ! -t 0 || ! -t 1 ]]; then
        fail "Run setup in an interactive terminal to request Docker-group access, or ask an administrator to configure it."
        return 1
    fi
    printf "Would you like to add '%s' to the 'docker' group? [y/N] " "$username" >&2
    IFS= read -r answer || {
        fail "No response was received; Docker access was not changed."
        return 1
    }
    case "$answer" in
        y|Y|yes|YES|Yes)
            ;;
        *)
            printf 'No changes made. Ask an administrator to configure Docker access if needed.\n' >&2
            return 1
            ;;
    esac

    command -v sudo >/dev/null 2>&1 || {
        fail "sudo is required to add the current account to the docker group."
        return 1
    }
    if [[ -n "${SUDO_ASKPASS:-}" ]]; then
        if ! sudo -A usermod -aG docker "$username"; then
            fail "Docker-group membership was not updated. No deployment was started."
            return 1
        fi
    elif ! sudo usermod -aG docker "$username"; then
        fail "Docker-group membership was not updated. No deployment was started."
        return 1
    fi
    printf "Added '%s' to the docker group. Log out and back in (or restart the terminal), then rerun setup. No data directories were created and deployment did not start.\n" "$username"
    return 1
}

check_docker_daemon_access() {
    local docker_error
    if docker_error="$(docker info --format '{{.ServerVersion}}' 2>&1)"; then
        return 0
    fi

    if [[ "$docker_error" == *"permission denied"* &&
        ( "$docker_error" == *"unix:///var/run/docker.sock"* ||
            "$docker_error" == *"unix:///run/docker.sock"* ) ]]; then
        printf '%s\n' "$docker_error" >&2
        offer_docker_group_setup
        return $?
    fi

    fail "Docker Engine is not reachable. Check that the daemon is running, the active Docker context is correct, and this account can access it."
    printf '%s\n' "$docker_error" >&2
    return 1
}

prepare_data_roots() {
    local catalog_parent photo_parent child_path child_name
    if [[ "$DATA_ROOT_SET" == true ]]; then
        mkdir -p -- "$DATA_ROOT" || {
            fail "The requested data root could not be created."
            return 1
        }
        DATA_ROOT="$(realpath -e -- "$DATA_ROOT")" || {
            fail "The requested data root could not be resolved."
            return 1
        }
        [[ -d "$DATA_ROOT" ]] || {
            fail "The requested data root must be a directory."
            return 1
        }
        [[ "$DATA_ROOT" != "/" ]] || {
            fail "The filesystem root cannot be used as the data root."
            return 1
        }
        for child_name in catalogs photos; do
            child_path="$DATA_ROOT/$child_name"
            [[ ! -L "$child_path" ]] || {
                fail "The data-root child '$child_name' must not be a symlink."
                return 1
            }
            if [[ -e "$child_path" && ! -d "$child_path" ]]; then
                fail "The data-root child '$child_name' exists but is not a directory."
                return 1
            fi
            if [[ ! -d "$child_path" ]]; then
                if ! mkdir -- "$child_path"; then
                    if [[ ! -d "$child_path" || -L "$child_path" ]]; then
                        fail "The data-root child '$child_name' could not be created safely."
                        return 1
                    fi
                fi
            fi
        done
        CATALOG_ROOT="$DATA_ROOT/catalogs"
        PHOTO_ROOT="$DATA_ROOT/photos"
    fi
    if [[ "$CREATE_DATA_ROOTS" == true ]]; then
        mkdir -p -- "$CATALOG_ROOT" "$PHOTO_ROOT" || {
            fail "The requested data roots could not be created."
            return 1
        }
    fi
    [[ -d "$CATALOG_ROOT" && -d "$PHOTO_ROOT" ]] || {
        fail "Catalog and photo roots must already exist (or use --create-data-roots)."
        return 1
    }
    CATALOG_ROOT="$(realpath -e -- "$CATALOG_ROOT")" || {
        fail "The catalog root could not be resolved."
        return 1
    }
    PHOTO_ROOT="$(realpath -e -- "$PHOTO_ROOT")" || {
        fail "The photo root could not be resolved."
        return 1
    }
    [[ "$CATALOG_ROOT" != "$PHOTO_ROOT" ]] || {
        fail "Catalog and photo roots must be different directories."
        return 1
    }
    catalog_parent="$CATALOG_ROOT/"
    photo_parent="$PHOTO_ROOT/"
    if [[ "$catalog_parent" == "$photo_parent"* || "$photo_parent" == "$catalog_parent"* ]]; then
        fail "Catalog and photo roots must not contain one another."
        return 1
    fi
    export PHOTO_TOOLS_CATALOG_ROOT="$CATALOG_ROOT"
    export PHOTO_TOOLS_PHOTO_ROOT="$PHOTO_ROOT"
}

compose() {
    docker compose --file "$COMPOSE_FILE" --project-name "$PROJECT_NAME" "$@"
}

administrator_exists() {
    local account_json
    account_json="$(compose run --rm --no-deps web account list)" || {
        fail "The persistent account state could not be read."
        return 1
    }
    if printf '%s' "$account_json" | python3 -c '
import json
import sys

records = json.load(sys.stdin)
if not isinstance(records, list):
    raise SystemExit(2)
raise SystemExit(0 if any(
    isinstance(record, dict)
    and record.get("administrator") is True
    and record.get("active") is True
    for record in records
) else 1)
'; then
        return 0
    else
        local status=$?
        if [[ "$status" == 1 ]]; then
            return 1
        fi
        fail "The account command returned invalid data."
        return 2
    fi
}

bootstrap_administrator() {
    local username
    [[ -t 0 && -t 1 ]] || {
        fail "First-administrator setup requires an interactive terminal."
        return 1
    }
    printf 'Administrator username: ' >&2
    IFS= read -r username || {
        fail "An administrator username is required."
        return 1
    }
    [[ "$username" =~ ^[a-z_][a-z0-9_-]{0,31}$ ]] || {
        fail "Use a valid local Linux username."
        return 1
    }
    printf 'Enter the new password in the secure container prompt.\n' >&2
    compose run --rm --no-deps -it web account bootstrap --username "$username"
}

wait_for_health() {
    local deadline container_id status
    deadline=$((SECONDS + HEALTH_TIMEOUT))
    while ((SECONDS < deadline)); do
        container_id="$(compose ps -q web)"
        if [[ -n "$container_id" ]]; then
            status="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$container_id")" || {
                fail "The service health status could not be read."
                return 1
            }
            case "$status" in
                healthy)
                    printf 'Photo Tools is healthy.\n'
                    return 0
                    ;;
                unhealthy|none)
                    fail "The service did not report a healthy state."
                    return 1
                    ;;
            esac
        fi
        sleep 1
    done
    fail "The service did not become healthy before the timeout."
}

main() {
    local admin_status access_status script_dir
    script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
    parse_args "$@"
    validate_inputs
    if check_docker_daemon_access; then
        :
    else
        access_status=$?
        return "$access_status"
    fi
    prepare_data_roots

    compose config --quiet || {
        fail "The Compose configuration is invalid."
        return 1
    }
    if [[ "$BUILD_IMAGE" == true ]]; then
        "$script_dir/docker-build.sh" \
            --compose-file "$COMPOSE_FILE" \
            --project-name "$PROJECT_NAME" \
            --service web || {
            fail "The Photo Tools image could not be built."
            return 1
        }
    fi

    if administrator_exists; then
        printf 'An active Photo Tools administrator already exists.\n'
    else
        admin_status=$?
        [[ "$admin_status" == 1 ]] || return "$admin_status"
        bootstrap_administrator || return 1
    fi

    compose up -d web || {
        fail "The Photo Tools service could not be started."
        return 1
    }
    wait_for_health
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
