# Photo Tools

Photo Tools is a lightweight Python utility suite for managing photos, validating a local image database, computing image hashes, and performing basic image processing tasks.

## Overview

The project is organized into several scripts under `src/scripts/` and a small supporting library under `src/lib/`, with an optional Docker-based web application under `src/websrv/` and `websrv/` built on the same tools.

Key capabilities:
- Create and use a SQLite image database
- Compute MD5 hashes and perceptual image hashes
- Check database consistency for unregistered or missing files
- Detect duplicate images using MD5
- Add single images or entire directories to the database (EXIF-based sorting into `YYYY/YYYY-MM/` happens automatically on insert)
- Search images by creation date or by tags
- Store comma-separated tags per image
- Track the database schema version (currently 1.0) and repair out-dated databases

## Architecture and feature documentation

The [documentation index](docs/README.md) links to the product architecture,
feature catalog with web-concept requirement references, detailed web-server
architecture, requirements concept, and operator manual.

## Requirements

- Python >= 3.9
- Dependencies: `imagehash`, `argcomplete`, `Pillow` (see `requirements.txt`; also declared in `pyproject.toml`)

Example installation:

```bash
python3 -m pip install -r requirements.txt
```

`install.sh` additionally creates a virtualenv in `.photo_tool_env/`, installs the package in editable mode and installs the `photo-add-image` console script via `pipx`.

## Configuration

All photo-operation CLIs require `--config` with an absolute path to an
existing JSON config. They do not create a default config when one is missing;
`Config.default_config_path()` is available to programmatic callers but is not
an implicit CLI default.

### Config fields

```json
{
  "db_path": "/srv/photo-tools/catalogs/library.db",
  "images_path": "/srv/photo-tools/photos/library",
  "image_extensions": [".jpg", ".jpeg", ".png", ".bmp", ".gif"]
}
```

- `db_path` is the absolute path to the SQLite database file.
- `images_path` may be an absolute photo-root path or `null`. If the key is
  missing or `null`, photos use legacy storage beside the database. With a
  configured photo root, stored relative image paths are looked up there first
  and then beside the database as a legacy fallback. Changing this setting
  does not move photos or rewrite paths stored in SQLite.
- `image_extensions` must be a list of strings in the config. The current
  database runtime accepts `.jpg`, `.jpeg`, `.png`, `.bmp`, `.gif`, and
  `.tiff`, case-insensitively. The runtime currently uses this fixed list rather
  than the list in the config, so editing `image_extensions` does not change
  which files are accepted.

The config path, `db_path`, non-null `images_path`, and import source paths
(`--photo` or `--dir`) must be absolute. Relative paths are rejected so
behavior does not depend on the caller's working directory. Config loading
does not create the database or photo directories.

### Initialize the CLI paths

For a new local CLI setup, use `init_cli.py` with explicit absolute paths:

```bash
python3 src/scripts/init_cli.py \
  --config /absolute/path/config.json \
  --db-path /absolute/path/database.db \
  --images-path /absolute/path/photos
```

The command creates missing config-parent, database-parent, and photo-root
directories and writes the config. It does not create or modify the SQLite
database. Run database creation explicitly when needed:

```bash
python3 src/scripts/create_db.py --config /absolute/path/config.json
```

Repeating setup with the same config and paths succeeds without rewriting the
config. If a required directory has since been removed, setup recreates it. An
existing config with different paths is preserved and reported as a conflict.

### Create and inspect a config directly

The lower-level config utility can create or inspect a config without preparing
the database/photo directories:

```bash
python3 src/lib/config.py --create \
  --config /absolute/path/config.json \
  --db-path /absolute/path/database.db \
  --images-path /absolute/path/photos
```

Omit `--images-path` to select legacy photo storage. The command creates the
config file and its parent directory, but does not create the database or photo
root. It refuses to overwrite an existing config. To inspect and validate an
existing config without modifying it:

```bash
python3 src/lib/config.py --config /absolute/path/config.json
```

The config utility and CLI initializer are local CLI tools; neither performs
Docker/web deployment setup.

### Migrate a config with relative paths

Back up the config, database, and photo data before changing path settings.
Current CLIs reject relative `db_path` and `images_path` values; they do not
automatically convert them. To preserve the existing locations:

1. Determine the actual database and photo locations currently in use. Before
   the absolute-path requirement, relative values were resolved against the
   process working directory, not the config file's directory. If tools were
   run from different directories, verify the intended targets rather than
   assuming one base directory.
2. Replace `db_path` with the absolute path to the same database file. Replace
   a non-null `images_path` with the absolute path to the same photo root.
   Keep `images_path` missing or `null` to retain legacy storage beside the
   database.
3. Do not edit image paths stored in SQLite or move files just to convert the
   config. The stored image paths are relative; when a photo root is configured,
   the runtime checks that root first and the database directory second.
4. Validate the edited config:

   ```bash
   python3 src/lib/config.py --config /absolute/path/config.json
   ```

5. Run a read-only operation with the same absolute config path, for example
   `consistence_check.py --get-stats`, before resuming normal operations.

For example, tools can be run from an unrelated current directory by supplying
absolute paths to both the script and config:

```bash
cd /tmp
python3 /absolute/path/photo-tools/src/scripts/consistence_check.py \
  --get-stats --config /absolute/path/config.json
```

## User Interface

Photo Tools has two interfaces over the same library and scripts:

- **Command-line interface:** launchable scripts in `src/scripts/` (see below).
- **Web application:** a Flask/Gunicorn UI in Docker (see
  [docs/webserver-architecture.md](docs/webserver-architecture.md)) for browsing
  photos, managing collections, tags, uploads/exports, and (for administrators)
  users and profiles. See the
  [documentation index](docs/README.md) for architecture, feature, and operator
  documentation.

The CLI is exposed through several launchable scripts in `src/scripts/`.

### General CLI behavior

- Each script uses `argparse` for command-line arguments.
- All photo-operation scripts require `--config` with an absolute path to an
  existing JSON config file.
- Output is printed directly to the terminal.
- `argcomplete` support is included for optional shell tab completion if configured.

The web-invoked tools (`create_db.py`, `add_image.py`, `consistence_check.py`,
`search_images.py`, and `set_tags.py`) also accept `--output json`. Text output
remains the default. JSON mode writes one versioned document to stdout and
sends diagnostics to stderr:

```bash
python3 src/scripts/search_images.py --date 2023-05-17 \
  --config /absolute/path/config.json --output json
```

Successful results and handled errors use the version 1 envelope by default.
`search_images.py` JSON output uses envelope version 2 and returns matching
database IDs and a count instead of filesystem paths. Operation-specific result
fields are documented in the [P1-T04 CLI contract plan](websrv/doc/project/planning/p1-t04-plan.md)
and [P3-T05 implementation plan](websrv/doc/project/planning/p3-t05-plan.md).

In JSON mode, exit codes are `0` for a completed operation, `2` for invalid
arguments/configuration, `3` for an expected unsuccessful domain result, and
`4` for an operational failure. A search with no matches and an import that
completes with skipped files are successful operations; their results describe
the empty/partial outcome.

## Main Scripts and Usage

### Create database

```bash
python3 src/scripts/create_db.py --config /absolute/path/config.json
```

### Add images

Add a single image:

```bash
python3 src/scripts/add_image.py --photo /absolute/path/image.jpg \
  --config /absolute/path/config.json
```

Add all files from a directory recursively:

```bash
python3 src/scripts/add_image.py --dir /absolute/path/directory \
  --config /absolute/path/config.json
```

Dry run mode (no filesystem or database changes):

```bash
python3 src/scripts/add_image.py --dir /absolute/path/directory --dryrun \
  --config /absolute/path/config.json
```

`add_image.py` logs every entry (including skipped images, with the reason) to the shared log file `photo-tools.log` and to stdout. Skipped images are summarized and logged with the reason (e.g. missing EXIF or already registered).

Tags can be stored alongside the image:

```bash
python3 src/scripts/add_image.py --dir /absolute/path/directory --tags family,beach \
  --config /absolute/path/config.json
```

`add_image.py` refuses to run against a database whose schema is out of date (see below).

### Check database consistency

```bash
python3 src/scripts/consistence_check.py --get-stats --check-doubles \
  --config /absolute/path/config.json
```

Uses the same explicit config format as `add_image.py`.

Available options:
- `--get-stats`: print database statistics
- `--get-unregistered-files`: list files in the directory that are not registered in the database
- `--check-doubles`: detect duplicate images by MD5
- `--delete-doubles`: delete duplicate entries and their files (keeps the first-registered path, deletes the rest)
- `--repair`: bring the database schema up to the current stand (creates the metadata table, adds missing columns, sets the version)
- `-v/--verbose`: print more details

### Search images

```bash
python3 src/scripts/search_images.py --config /absolute/path/config.json
python3 src/scripts/search_images.py --date 2023-05-17 --config /absolute/path/config.json
python3 src/scripts/search_images.py --from 2023-01-01 --to 2023-12-31 --config /absolute/path/config.json
python3 src/scripts/search_images.py --tags family,beach --config /absolute/path/config.json
```

Prints one image path per line. Dates come from the EXIF creation time (`creation_date`, `YYYY-MM-DD`); rows without EXIF are excluded from date searches. Tag searches require all given tags to be present (AND match).

With `--output json`, search results use envelope version 2 and return
`{"ids": [...], "count": n}` without photo paths. The text command above retains
its path-oriented output.

### Set tags

```bash
python3 src/scripts/set_tags.py --id 5 --tags family,vacation --config /absolute/path/config.json
python3 src/scripts/set_tags.py --name 2023_05_17__10_30_45 --tags vacation --config /absolute/path/config.json
```

Looks up the image by DB row ID (`--id`) or by its filename stem (`--name`, e.g. `2023_05_17__10_30_45`).
JSON mode requires `--id`; `--name` remains available only in text mode.

## Architecture

### `src/lib/cpigdb.py`

The central database class `CPigDb` manages:
- an `images` table with `md5_hash`, `image_hash`, `path`, `creation_date` and `tags`
- consistency checks for unregistered and missing files
- duplicate detection via MD5
- inserting images into the database
- date/tag search (`search_images`)
- tag management (`set_tags`)
- schema version check / repair (`get_schema_status`, `repair_schema`)

### `src/lib/image.py`

The image helper class `CImage` computes for a given file:
- MD5 hash (using `md5sum` if available, otherwise Python fallback)
- perceptual image hash via `imagehash.phash`
- EXIF creation timestamp

### `src/lib/config.py`

Handles configuration for the database path and allowed image extensions (singleton-based).

### `src/lib/logger.py`

Central singleton logger (`Logger`, deriving from `logging.Logger`) used by every module. Each module defines a global `FUNCTION_NAME` (e.g. `add_image`, `create_db`) and logs via a module-level `log()` helper, so every entry carries the producing module's name. Entries are written to stdout (colored: error red, warning yellow, debug blue, info white, success green) and to the shared log file `photo-tools.log` (plain text, with timestamp). Log entries are built via `LogEntry` subclasses (`DebugEntry`, `InfoEntry`, `SuccessEntry`, `WarningEntry`, `ErrorEntry`).

### `src/lib/version.py`

Holds the current database schema version (`CURRENT_VERSION = "1.0"`) and helpers to read and compare it. Every script imports it: the consistency check verifies the schema (columns + metadata table), `--repair` migrates an out-dated database, and `add_image` aborts against an out-dated database.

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
- The database schema is versioned starting at `1.0`. Running `consistence_check.py` without `--repair` against an out-dated database prints the issues and leaves the check as failed; `add_image.py` aborts in that case. Use `consistence_check.py --repair` to bring the database up to stand.

## Project structure

- `src/scripts/` — CLI entry points (`add_image.py`, `consistence_check.py`, `create_db.py`, `search_images.py`, `set_tags.py`, `list_images.py`, `tree_tool.py`, `profile_tool.py`, `collections_tool.py`, `export_tool.py`, `init_cli.py`)
- `src/lib/` — shared library (`config.py`, `version.py`, `cpigdb.py`, `csingleton.py`, `image.py`, `logger.py`, `notification.py`)
- `src/websrv/` — Flask web application (`app.py`, `routes.py`, `auth.py`, `account_service.py`, `profile_management.py`, templates, static assets, `wsgi.py`)
- `websrv/` — Docker deployment (`Dockerfile`, `docker-setup.sh`, `docker-build.sh`, `docker-compose.yml`, PAM helper) and design docs
- `tools/` — operator lifecycle scripts (`init.sh`, `start.sh`, `test-start.sh`, `generate_test_images.py`)
- `test/` — system and unit/regression tests
- `docs/` — architecture, feature catalog, web server docs, and operator manual
- `install.sh`, `photo-tool.sh`, `pyproject.toml`, `requirements.txt`
