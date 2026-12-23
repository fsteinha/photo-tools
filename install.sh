#!/usr/bin/env bash
# Install Photo Tools: create the virtual environment, install the Python
# package and its dependencies, and install the CLI with pipx.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR" && pwd)"
DEFAULT_VENV_DIR=".photo_tool_env"
PIPX_HOME="${PIPX_HOME:-$HOME/.local/pipx}"
PIPX_BIN_DIR="${PIPX_BIN_DIR:-$HOME/.local/bin}"
PIPX_BIN=""

VENV_DIR=""
SKIP_PIPX=false

print_help() {
    echo "Usage: $0 [options]"
    echo ""
    echo "Options:"
    echo "  --venv-dir DIR   Virtual environment directory (default: $DEFAULT_VENV_DIR)"
    echo "  --skip-pipx      Do not install the CLI with pipx"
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
            --skip-pipx)
                SKIP_PIPX=true
                shift
                ;;
            -h|--help)
                print_help
                exit 0
                ;;
            *)
                echo "Error: unknown option '$1'" >&2
                print_help
                exit 2
                ;;
        esac
    done
}

ensure_venv() {
    local python_bin
    python_bin="$(command -v python3 || command -v python)"
    if [[ ! -x "$VENV_DIR/bin/python" ]]; then
        echo "Creating virtual environment at $VENV_DIR"
        "$python_bin" -m venv "$VENV_DIR"
    fi
}

install_python_packages() {
    local venv_python="$VENV_DIR/bin/python"
    echo "Installing required Python packages into $VENV_DIR"
    "$venv_python" -m pip install --upgrade pip setuptools wheel
    if [[ -f "$ROOT_DIR/requirements.txt" ]]; then
        "$venv_python" -m pip install -r "$ROOT_DIR/requirements.txt"
    fi
    "$venv_python" -m pip install -e "$ROOT_DIR"
    # Test tooling (pytest + coverage) — installed into the same venv so the
    # regression tests in test/ can run out of the box.
    "$venv_python" -m pip install pytest pytest-cov
}

ensure_pipx() {
    local venv_bin_dir="$VENV_DIR/bin"
    export PIPX_HOME="$PIPX_HOME"
    export PIPX_BIN_DIR="$PIPX_BIN_DIR"
    mkdir -p "$PIPX_HOME" "$PIPX_BIN_DIR"

    if [[ -x "$venv_bin_dir/pipx" ]]; then
        PIPX_BIN="$venv_bin_dir/pipx"
        return
    fi
    if command -v pipx >/dev/null 2>&1; then
        PIPX_BIN="$(command -v pipx)"
        return
    fi
    echo "Installing pipx into the virtual environment..." >&2
    "$VENV_DIR/bin/python" -m pip install pipx
    PIPX_BIN="$venv_bin_dir/pipx"
}

add_pipx_bins_to_path() {
    if [[ -n "$HOME" ]]; then
        local shell_rc=""
        local candidate
        for candidate in "$HOME/.bashrc" "$HOME/.profile" "$HOME/.zshrc"; do
            if [[ -f "$candidate" ]]; then
                shell_rc="$candidate"
                break
            fi
        done

        if [[ -n "$shell_rc" ]]; then
            # shellcheck disable=SC2016
            grep -Fq 'export PATH="$HOME/.local/bin:$PATH"' "$shell_rc" 2>/dev/null || echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$shell_rc"
        fi
    fi
}

install_cli() {
    local pipx_bin="$1"
    export PATH="$PIPX_BIN_DIR:$HOME/.local/bin:$PATH"
    export PATH="$VENV_DIR/bin:$PATH"
    add_pipx_bins_to_path

    if ! command -v "$pipx_bin" >/dev/null 2>&1; then
        echo "pipx could not be found after installation." >&2
        exit 1
    fi

    echo "Installing photo-tools with pipx..."
    "$pipx_bin" install --force --python "$VENV_DIR/bin/python" .

    hash -r 2>/dev/null || true

    local executable="$PIPX_BIN_DIR/photo-add-image"
    if [[ -x "$executable" ]]; then
        echo "Installed executable: $executable"
        "$executable" --help | head -10
    else
        echo "Expected executable was not created at $executable" >&2
        exit 1
    fi
}

main() {
    parse_args "$@"
    if [[ -z "$VENV_DIR" ]]; then
        VENV_DIR="$ROOT_DIR/$DEFAULT_VENV_DIR"
    fi
    cd "$ROOT_DIR"

    ensure_venv
    install_python_packages

    if [[ "$SKIP_PIPX" == true ]]; then
        echo "Skipping pipx installation (--skip-pipx)."
        exit 0
    fi

    ensure_pipx
    install_cli "$PIPX_BIN"
}

main "$@"
