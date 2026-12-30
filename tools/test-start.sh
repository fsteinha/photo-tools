#!/usr/bin/env bash
set -euo pipefail

main() {
    local script_dir
    script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
    bash "$script_dir/start.sh" "$@"
}

main "$@"

