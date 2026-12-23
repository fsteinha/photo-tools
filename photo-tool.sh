#!/usr/bin/env bash

# Main entry point for the Photo Tools. It can be used to run various
# importers and other photo-tools-related tasks.

set -euo pipefail

PHY_ENV=".photo_tool_env"

help() {
    echo "Usage: $0 [options] [arguments]"
    echo ""
    echo "Options:"
    echo "  -i, --install     Create virtual environment and install dependencies"
    echo "      --enter       Open an interactive shell with the virtualenv activated"
    echo "      --print-activate  Print the activation command after install"
    echo "      --leave       Deactivate the virtualenv in the current shell (works when script is sourced)"
    echo "  --help            Show this help message and exit"
    echo ""
    echo "Arguments:"
    echo "  [arguments]       Arguments to pass to the photo-tools scripts (e.g., importer name)"
}

source_venv() {
    # shellcheck source=/dev/null
    source "$PHY_ENV/bin/activate"
}

handle_install() {
    local enter_shell="$1"
    local print_activation="$2"
    echo "Creating virtual environment and installing dependencies..."
    if [[ ! -d "$PHY_ENV" ]]; then
        python3 -m venv "$PHY_ENV"
    fi
    source_venv
    pip install -r requirements.txt
    echo "Environment setup complete."
    if [[ "$print_activation" == true ]]; then
        echo "Run: source $PHY_ENV/bin/activate"
    fi
    if [[ "$enter_shell" == true ]]; then
        exec "$SHELL"
    fi
    exit 0
}

handle_leave() {
    # If the script is sourced, BASH_SOURCE[0] != $0
    if [[ "${BASH_SOURCE[0]}" != "$0" ]]; then
        if type deactivate >/dev/null 2>&1; then
            deactivate
            echo "Virtualenv deactivated."
        else
            echo "No active virtualenv detected in this shell."
        fi
        # shellcheck disable=SC2317
        return 0 2>/dev/null || exit 0
    else
        echo "This command must be sourced to deactivate the current shell's virtualenv."
        echo "Run: source ./photo-tool.sh --leave"
        echo "Or manually run: deactivate"
        exit 0
    fi
}

main() {
    local install=false
    local enter=false
    local print_activate=false
    local leave=false

    # collect options first
    while [[ "${1:-}" == -* ]]; do
        case "$1" in
            -i|--install)
                install=true
                ;;
            --enter)
                enter=true
                ;;
            --print-activate)
                print_activate=true
                ;;
            --leave)
                leave=true
                ;;
            --help)
                help
                exit 0
                ;;
            *)
                # stop option parsing on unknown / positional
                break
                ;;
        esac
        shift
    done

    if [[ "$install" == true ]]; then
        handle_install "$enter" "$print_activate"
    fi

    if [[ "$leave" == true ]]; then
        handle_leave
    fi

    # check execution environment
    if [[ ! -d "$PHY_ENV" ]]; then
        echo "Environment not found. Please run this script with -i option to create the environment and install dependencies."
        exit 1
    fi

    source_venv

    if [[ "$enter" == true ]]; then
        exec "$SHELL"
    fi
}

main "$@"
