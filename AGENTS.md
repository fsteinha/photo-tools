# AGENTS.md — Project Conventions

This file is read by the coding agent on every task. Follow these rules strictly.

## Language
- All comments and output text (echoed messages, logs, report text, docstrings meant
  for humans) must be written in **English** — even in projects where the surrounding
  docs are German.
- Keep documentation, commit messages, and code identifiers in English unless the
  user explicitly asks otherwise.

## Scripts and programs
- Every script or program must be **configurable via command-line parameters**.
  Do not hard-code paths, thresholds, or options — expose them as flags/arguments
  with sensible defaults.
- Prefer `argparse` (Python) or `getopts`/`getopt`-style argument parsing (shell).

## Shell scripts
- **Bash** is the default shell for all shell scripts, unless explicitly required
  otherwise (e.g. POSIX sh, zsh).
- Scripts must be split into functions. The entry point is the function
  `main`, invoked at the bottom of the script.
- Shell scripts use `set -euo pipefail`.
- Do not `exec` the interpreter unless it's the only sensible cleanup; prefer
  letting the script return the process exit code through `main`.

## Variable naming
- Variables only used inside a function: declared with `local`, named in
  lowercase `snake_case`.
- Global variables: `SCREAMING_SNAKE_CASE`.
- Avoid globals; keep state local to functions.

## Shell script quality
- Every shell script must be checked with `shellcheck` and corrected before it is
  considered done. Run `shellcheck <file>` on each script; fix or locally
  suppress (with a `# shellcheck disable=...` comment and a reason) every hit.
- If `shellcheck` is not installed, print a warning asking the user to install
  it (e.g. `apt install shellcheck` or `brew install shellcheck`) instead of
  failing silently.

## Testing
- Tests live in `test/`. Use the virtualenv created by `install.sh` /
  `test/run.sh` to run them (`./test/run.sh`).
- Never run tests against the real workspace — tests must use throwaway
  workspaces (tmp paths).
