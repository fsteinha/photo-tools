#!/usr/bin/env bash
# Test runner for Photo Tools.
# Creates the virtual environment if needed, installs the test dependencies
# and then runs the tests.
#
# Positional arguments (optional, may be combined):
#   systemtest   Run only the system tests (test/test_system.py)
#   unittest     Run only the unit/regression tests (test/run_tests.py)
#   (none)       Run both system and unit tests
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
DEFAULT_VENV_DIR=".photo_tool_env"

VENV_DIR=""
SKIP_INSTALL=false
POSITIONAL_ARGS=()

print_help() {
    echo "Usage: $0 [options] [systemtest|unittest ...]"
    echo ""
    echo "Positional arguments (at least one; omit for both):"
    echo "  systemtest   Run only the system tests (test/test_system.py)"
    echo "  unittest     Run only the unit/regression tests (test/run_tests.py)"
    echo ""
    echo "Options:"
    echo "  --venv-dir DIR   Virtual environment directory (default: $DEFAULT_VENV_DIR)"
    echo "  --skip-install   Skip dependency installation (reuse existing venv)"
    echo "  -h, --help       Show this help message and exit"
}

parse_args() {
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --venv-dir)
                if [[ $# -lt 2 ]]; then
                    echo "Error: --venv-dir requires a value" >&2
                    exit 2
                fi
                VENV_DIR="$2"
                shift 2
                ;;
            --skip-install)
                SKIP_INSTALL=true
                shift
                ;;
            -h|--help)
                print_help
                exit 0
                ;;
            systemtest|unittest)
                POSITIONAL_ARGS+=("$1")
                shift
                ;;
            *)
                echo "Error: unknown option or argument '$1'" >&2
                print_help
                exit 2
                ;;
        esac
    done
}

ensure_venv() {
    local venv_python="$VENV_DIR/bin/python"
    if [[ ! -x "$venv_python" ]]; then
        local python_bin
        python_bin="$(command -v python3 || command -v python)"
        echo "Creating virtual environment at $VENV_DIR ..."
        "$python_bin" -m venv "$VENV_DIR"
    fi
}

install_dependencies() {
    local venv_python="$VENV_DIR/bin/python"
    echo "Installing/updating test dependencies ..."
    "$venv_python" -m pip install --quiet --upgrade pip
    "$venv_python" -m pip install --quiet -r requirements.txt pytest pytest-cov
}

run_system_tests() {
    echo "Running system tests (test/test_system.py) ..."
    "$VENV_DIR/bin/python" -m pytest test/test_system.py -v
}

run_unit_tests() {
    echo "Running unit/regression tests (test/run_tests.py) ..."
    "$VENV_DIR/bin/python" test/run_tests.py
}

main() {
    parse_args "$@"
    if [[ -z "$VENV_DIR" ]]; then
        VENV_DIR="$ROOT_DIR/$DEFAULT_VENV_DIR"
    fi
    cd "$ROOT_DIR"
    ensure_venv
    if [[ "$SKIP_INSTALL" != true ]]; then
        install_dependencies
    fi

    local targets=("${POSITIONAL_ARGS[@]}")
    if [[ ${#targets[@]} -eq 0 ]]; then
        targets=(systemtest unittest)
    fi
    for target in "${targets[@]}"; do
        case "$target" in
            systemtest) run_system_tests ;;
            unittest)   run_unit_tests ;;
        esac
    done
}

main "$@"
