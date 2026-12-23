# Photo Tools

Photo Tools is a lightweight Python utility suite for managing photos, validating a local image database, computing image hashes, and performing basic image processing tasks.

## Overview

The project is organized into several scripts under `src/` and a small supporting library under `src/lib/`.

Key capabilities:
- Create and use a SQLite image database
- Compute MD5 hashes and perceptual image hashes
- Check database consistency for unregistered or missing files
- Detect duplicate images using MD5
- Add single images or entire directories to the database (EXIF-based sorting into `YYYY/YYYY-MM/` happens automatically on insert)

## Requirements

- Python >= 3.9
- Dependencies: `imagehash`, `argcomplete`, `Pillow` (see `requirements.txt`; also declared in `pyproject.toml`)

Example installation:

```bash
python3 -m pip install -r requirements.txt
```

`install.sh` additionally creates a virtualenv in `.photo_tool_env/`, installs the package in editable mode and installs the `photo-add-image` console script via `pipx`.

## Configuration

Default configuration file:

```text
~/.config/photo-tools/config.json
```

The configuration is created and maintained by the `Config` class in
`src/lib/config.py` (`Config.default_config_path()` / `default_config_dir()`).
Every tool script loads its configuration through this class: before doing any
work, scripts call `Config.ensure_file()`, which creates the config file with
defaults in the default location if it is missing (parent directories included).
Existing config files are never overwritten.

Default settings from `src/lib/config.py`:

```json
{
  "db_path": "./cpig_database.db",
  "image_extensions": [".jpg", ".jpeg", ".png", ".bmp", ".gif"]
}
```

- `db_path`: path to the SQLite database (relative paths resolve against the
  current working directory).
- `image_extensions`: file extensions treated as images.

You can point a script at a different config file with `--config` (e.g.
`python3 src/add_image.py --dir ./photos --config /path/to/config.json`).

The configuration can be created explicitly with:

```bash
python3 src/lib/config.py --create
# or with a custom database path:
python3 src/lib/config.py --create --db-path /path/to/database.db
```

## User Interface

This project currently provides a command-line interface only. There is no graphical user interface.

The CLI is exposed through several launchable scripts in `src/`.

### General CLI behavior

- Each script uses `argparse` for command-line arguments.
- Most scripts accept a `--config` option to load a JSON config file.
- Output is printed directly to the terminal.
- `argcomplete` support is included for optional shell tab completion if configured.

## Main Scripts and Usage

### Create database

```bash
python3 src/create_db.py
```

Works without a config file too (falls back to the default database path `./cpig_database.db`).

### Add images

Add a single image:

```bash
python3 src/add_image.py --photo /path/to/image.jpg
```

Add all files from a directory recursively:

```bash
python3 src/add_image.py --dir /path/to/directory
```

Dry run mode (no filesystem or database changes):

```bash
python3 src/add_image.py --dir /path/to/directory --dryrun
```

`add_image.py` logs every entry (including skipped images, with the reason) to the shared log file `photo-tools.log` and to stdout. Skipped images are summarized and logged with the reason (e.g. missing EXIF or already registered).

### Check database consistency

```bash
python3 src/consistence_check.py --get-stats --check-doubles
```

Uses the same config as `add_image.py` (falls back to defaults when missing).

Available options:
- `--get-stats`: print database statistics
- `--get-unregistered-files`: list files in the directory that are not registered in the database
- `--check-doubles`: detect duplicate images by MD5
- `--delete-doubles`: delete duplicate entries and their files (keeps the first-registered path, deletes the rest)
- `-v/--verbose`: print more details

## Architecture

### `src/lib/cpigdb.py`

The central database class `CPigDb` manages:
- an `images` table with `md5_hash`, `image_hash`, and `path`
- consistency checks for unregistered and missing files
- duplicate detection via MD5
- inserting images into the database

### `src/lib/image.py`

The image helper class `CImage` computes for a given file:
- MD5 hash (using `md5sum` if available, otherwise Python fallback)
- perceptual image hash via `imagehash.phash`
- EXIF creation timestamp

### `src/lib/config.py`

Handles configuration for the database path and allowed image extensions (singleton-based).

### `src/lib/logger.py`

Central singleton logger (`Logger`, deriving from `logging.Logger`) used by every module. Each module defines a global `FUNCTION_NAME` (e.g. `add_image`, `create_db`) and logs via a module-level `log()` helper, so every entry carries the producing module's name. Entries are written to stdout (colored: error red, warning yellow, debug blue, info white, success green) and to the shared log file `photo-tools.log` (plain text, with timestamp). Log entries are built via `LogEntry` subclasses (`DebugEntry`, `InfoEntry`, `SuccessEntry`, `WarningEntry`, `ErrorEntry`).

### `src/lib/notification.py`

Helper that prints colored status and error messages to the terminal (also writes to `photo-tools.log`). Used internally by `CPigDb`.

### `src/lib/csingleton.py`

Singleton metaclass used by `Config` and the hash helper classes.

## Helper scripts

- `install.sh`: create a virtualenv, install dependencies, and install the package (incl. the `photo-add-image` console script) via `pipx`.
- `photo-tool.sh`: helper script to create/activate the virtualenv (`.photo_tool_env/`).

## Tests

Tests live in `test/` (see `test/README.md` for the full documentation).
They run the real scripts and library code against a throwaway workspace:

```bash
./test/run.sh                 # system + unit tests (creates the venv, installs deps)
./test/run.sh systemtest      # only the system tests (test/test_system.py)
./test/run.sh unittest        # only unit/regression tests (run_tests.py + coverage report)

python3 test/run_tests.py      # all tests + coverage report in test/reports/
python3 -m pytest test/ -v     # just the tests
```

- The **system tests** (`test/test_system.py`) drive the real CLI scripts end-to-end: database creation, EXIF-based sorting into `YYYY/YYYY-MM/`, duplicate detection/removal, consistency checks and dry-run mode.
- The **unit/regression tests** (`test/run_tests.py`) run the library and CLI smoke tests with coverage.

Requires the runtime dependencies plus `pytest` and `pytest-cov` — both are
installed by `install.sh` into the virtualenv.

## Notes

- The scripts are partially prototype code and may contain issues.
- Images without EXIF creation time are skipped by `add_image.py` (no target directory/file can be derived); they are logged as warnings with the reason.
- The database is created by default at `./cpig_database.db`.

## Project structure

- `src/add_image.py`
- `src/consistence_check.py`
- `src/create_db.py`
- `src/lib/config.py`
- `src/lib/cpigdb.py`
- `src/lib/csingleton.py`
- `src/lib/image.py`
- `src/lib/logger.py`
- `src/lib/notification.py`
- `install.sh`, `photo-tool.sh`, `pyproject.toml`, `requirements.txt`
