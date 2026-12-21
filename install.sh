#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

VENV_DIR="$ROOT_DIR/.photo_tool_env"
PYTHON_BIN="$(command -v python3 || command -v python)"

if [ ! -x "$VENV_DIR/bin/python" ]; then
  echo "Creating virtual environment at $VENV_DIR"
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

PYTHON_BIN="$VENV_DIR/bin/python"
VENV_BIN_DIR="$VENV_DIR/bin"

echo "Installing required Python packages into $VENV_DIR"
"$PYTHON_BIN" -m pip install --upgrade pip setuptools wheel
if [ -f "$ROOT_DIR/requirements.txt" ]; then
  "$PYTHON_BIN" -m pip install -r "$ROOT_DIR/requirements.txt"
fi
"$PYTHON_BIN" -m pip install -e "$ROOT_DIR"

export PIPX_HOME="${PIPX_HOME:-$HOME/.local/pipx}"
export PIPX_BIN_DIR="${PIPX_BIN_DIR:-$HOME/.local/bin}"
mkdir -p "$PIPX_HOME" "$PIPX_BIN_DIR"

if [ -x "$VENV_BIN_DIR/pipx" ]; then
  PIPX_BIN="$VENV_BIN_DIR/pipx"
elif command -v pipx >/dev/null 2>&1; then
  PIPX_BIN="$(command -v pipx)"
else
  echo "Installing pipx into the virtual environment..."
  "$PYTHON_BIN" -m pip install pipx
  PIPX_BIN="$VENV_BIN_DIR/pipx"
fi

export PATH="$PIPX_BIN_DIR:$HOME/.local/bin:$PATH"
export PATH="$VENV_BIN_DIR:$PATH"

if [ -n "$HOME" ]; then
  SHELL_RC=""
  for candidate in "$HOME/.bashrc" "$HOME/.profile" "$HOME/.zshrc"; do
    if [ -f "$candidate" ]; then
      SHELL_RC="$candidate"
      break
    fi
  done

  if [ -n "$SHELL_RC" ]; then
    grep -Fq 'export PATH="$HOME/.local/bin:$PATH"' "$SHELL_RC" 2>/dev/null || echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$SHELL_RC"
  fi
fi

if ! command -v "$PIPX_BIN" >/dev/null 2>&1; then
  echo "pipx could not be found after installation." >&2
  exit 1
fi

echo "Installing photo-tools with pipx..."
"$PIPX_BIN" install --force --python "$PYTHON_BIN" .

hash -r 2>/dev/null || true

if [ -x "$PIPX_BIN_DIR/photo-add-image" ]; then
  echo "Installed executable: $PIPX_BIN_DIR/photo-add-image"
  "$PIPX_BIN_DIR/photo-add-image" --help | head -10
else
  echo "Expected executable was not created at $PIPX_BIN_DIR/photo-add-image" >&2
  exit 1
fi
