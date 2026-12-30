#!/usr/bin/env python3
"""Prepare a Photo Tools CLI config and its required directories."""

import argparse
import argcomplete
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.config import Config
from lib.cli_output import absolute_path


class SetupInputError(Exception):
    """A setup request conflicts with the requested config or path roles."""


def _normalized_path(value):
    return Path(os.path.abspath(value))


def _paths_from_args(args):
    config_path = _normalized_path(args.config)
    db_path = _normalized_path(args.db_path)
    images_path = _normalized_path(args.images_path)

    if config_path == db_path:
        raise SetupInputError("--config and --db-path must refer to different files.")
    if config_path == images_path or db_path == images_path:
        raise SetupInputError("A file path cannot also be the photo-root directory.")

    file_paths = (config_path, db_path)
    directory_paths = (config_path.parent, db_path.parent, images_path)
    for file_path in file_paths:
        if any(
            directory_path == file_path or file_path in directory_path.parents
            for directory_path in directory_paths
        ):
            raise SetupInputError(
                "A requested file path conflicts with a directory that setup must prepare."
            )

    return config_path, db_path, images_path


def _validate_existing_path_types(config_path, db_path, images_path):
    if config_path.exists() and not config_path.is_file():
        raise SetupInputError("The config destination exists and is not a regular file.")
    if db_path.exists() and db_path.is_dir():
        raise SetupInputError("The database path exists and is a directory.")
    if images_path.exists() and not images_path.is_dir():
        raise SetupInputError("The photo-root path exists and is not a directory.")


def _matching_config(config_path, db_path, images_path):
    if not config_path.exists():
        return False
    try:
        config = Config.load_existing(str(config_path))
    except (FileNotFoundError, ValueError) as error:
        raise SetupInputError(
            f"An existing config cannot be reused ({error}); it was not changed."
        ) from error

    configured_db_path = _normalized_path(config.get_db_path())
    configured_images_path = config.get_images_path()
    if not (
        configured_db_path == db_path
        and configured_images_path is not None
        and _normalized_path(configured_images_path) == images_path
    ):
        raise SetupInputError(
            "An existing config uses different paths; it was not changed."
        )
    return True


def _prepare_directories(config_path, db_path, images_path):
    for directory in (config_path.parent, db_path.parent, images_path):
        if directory.exists() and not directory.is_dir():
            raise SetupInputError(f"Required directory path is not a directory: {directory}")
        directory.mkdir(parents=True, exist_ok=True)


def _create_config(config_path, db_path, images_path):
    config = Config()
    config.make_default_config()
    config.path_to_cfg = str(config_path)
    config.db_path = str(db_path)
    config.images_path = str(images_path)
    config.save_config(overwrite=False)


def setup(args):
    config_path, db_path, images_path = _paths_from_args(args)
    _validate_existing_path_types(config_path, db_path, images_path)
    config_matches = _matching_config(config_path, db_path, images_path)
    _prepare_directories(config_path, db_path, images_path)

    if config_matches:
        print("Configuration already matches the requested paths; setup is complete.")
        return 0

    try:
        _create_config(config_path, db_path, images_path)
    except FileExistsError as error:
        raise SetupInputError(
            "A config was created concurrently; refusing to overwrite it."
        ) from error

    print("CLI setup completed. Create a new database separately with create_db.py.")
    return 0


def parse_args():
    parser = argparse.ArgumentParser(
        description="Prepare a Photo Tools CLI config and its directories."
    )
    parser.add_argument(
        "--config",
        required=True,
        type=absolute_path,
        help="Absolute path to the config file to create.",
    )
    parser.add_argument(
        "--db-path",
        required=True,
        type=absolute_path,
        help="Absolute path for the database file.",
    )
    parser.add_argument(
        "--images-path",
        required=True,
        type=absolute_path,
        help="Absolute path for the separate photo root.",
    )

    argcomplete.autocomplete(parser)
    return parser.parse_args()


def main():
    args = parse_args()
    try:
        return setup(args)
    except SetupInputError as error:
        print(f"Setup failed: {error}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"Setup failed due to a filesystem error: {error}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
