#!/usr/bin/env python3
import argcomplete
import os

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


from lib.cpigdb import CPigDb
from lib.logger import get_logger
from lib.cli_output import (
    CliArgumentParser,
    CliOutput,
    CliToolError,
    add_output_argument,
    absolute_path,
    execute_json,
    execute_text,
    load_required_config,
)

FUNCTION_NAME = "add_image"


def log(message, severity="info"):
    """Log *message* via the shared singleton logger as source `add_image`."""
    get_logger().log(message, severity=severity, source=FUNCTION_NAME)


# library functions
def add_image(db: CPigDb, image_file_path: str, dryrun: bool = False, tags=None) -> bool:
    return db.insert_image(str(image_file_path), dryrun=dryrun, tags=tags)


# ############################################################################
# Script entry point
##############################################################################
def _open_configured_db(config_path):
    config = load_required_config(config_path)
    return config, CPigDb(config.get_db_path(), config.get_images_path())


def _raise_walk_error(error):
    raise error


def _run_json(args):
    _, db = _open_configured_db(args.config)
    schema_status = db.get_schema_status()
    if not schema_status["ok"]:
        raise CliToolError(
            "SCHEMA_OUTDATED",
            "The database schema is outdated; repair it before importing images.",
            3,
        )
    if not db.consistency_check():
        if db.get_error() == db.ERROR_DATABASE_INTEGRITY:
            raise CliToolError(
                "DATABASE_OPERATION_FAILED",
                "The database consistency check could not be completed.",
                4,
            )
        raise CliToolError(
            "CONSISTENCY_FAILED",
            "The database consistency check failed.",
            3,
        )

    tags = [tag.strip() for tag in args.tags.split(",") if tag.strip()] if args.tags else None
    file_paths = []
    if args.photo:
        file_paths.append(os.path.abspath(args.photo))
    else:
        if not os.path.isdir(args.dir):
            raise CliToolError(
                "INVALID_INPUT",
                "The requested photo directory is unavailable.",
                2,
            )
        for root, _, files in os.walk(args.dir, onerror=_raise_walk_error):
            file_paths.extend(
                os.path.abspath(os.path.join(root, filename))
                for filename in files
            )

    added = 0
    skipped = 0
    for file_path in file_paths:
        if add_image(db, file_path, args.dryrun, tags=tags):
            added += 1
        else:
            skipped += 1

    if db.get_error() == db.ERROR_DATABASE_INTEGRITY:
        raise CliToolError(
            "DATABASE_OPERATION_FAILED",
            "The image import could not be completed.",
            4,
        )
    return {
        "scanned": len(file_paths),
        "added": added,
        "skipped": skipped,
        "dry_run": args.dryrun,
    }


def _run_text(args):
    config = load_required_config(args.config)
    config.print_config()
    db_path = config.get_db_path()
    db = CPigDb(db_path, config.get_images_path())

    tags = None
    if args.tags:
        tags = [t.strip() for t in args.tags.split(",") if t.strip()]

    schema_status = db.get_schema_status()
    if not schema_status["ok"]:
        log(f"Database schema is outdated: {'; '.join(schema_status['issues'])}", severity="error")
        log("Run consistence_check.py --repair to bring the database up to stand.", severity="error")
        exit(1)
    if not db.consistency_check():
        log("Consistency check failed.", severity="error")
        db.diagnose(b_print=True)
        exit(1)

    added = []
    skipped = []

    if args.photo:
        file_path = os.path.abspath(args.photo)
        if add_image(db, file_path, args.dryrun, tags=tags):
            log(f"Photo added successfully: {args.photo}", severity="success")
            added.append(file_path)
        else:
            error = db.get_error()
            log(f"Skipped image: {args.photo} ({error})", severity="warning")
            skipped.append((file_path, error))

    if args.dir:
        for root, dirs, files in os.walk(args.dir):
            for file in files:
                file_path = os.path.join(root, file)
                file_path = os.path.abspath(file_path)
                if add_image(db, file_path, args.dryrun, tags=tags):
                    log(f"Photo added successfully: {file_path}", severity="success")
                    added.append(file_path)
                else:
                    error = db.get_error()
                    log(f"Skipped image: {file_path} ({error})", severity="warning")
                    skipped.append((file_path, error))

    total = len(added) + len(skipped)
    log(f"Summary: {len(added)} added, {len(skipped)} skipped of {total} files.",
        severity="info")
    for path, error in skipped:
        log(f"Skipped image details: {path} ({error})", severity="debug")


def main():
    args = parse_args()
    if args.output == "json":
        return execute_json(CliOutput(args.output), lambda: _run_json(args))
    return execute_text(lambda: _run_text(args))


def parse_args():
    parser = CliArgumentParser(description="Add images to the database.")
    parser.add_argument("--photo", type=absolute_path, help="Absolute path to the photo which should insert.")
    parser.add_argument("--dir", type=absolute_path, help="Absolute path to the directory containing photos.")
    parser.add_argument('--config', required=True, type=absolute_path, help='Absolute path to configuration file')
    parser.add_argument('--dryrun', action='store_true', help='Perform a dry run without making any changes to the database')
    parser.add_argument('--tags', type=str, default=None, help='Comma-separated tags to store for added images')
    add_output_argument(parser)
    argcomplete.autocomplete(parser)
    args = parser.parse_args()
    if bool(args.photo) == bool(args.dir):
        parser.error("Specify exactly one of --photo or --dir.")
    if args.dir and not os.path.isdir(args.dir):
        parser.error("--dir must name an existing directory.")
    return args


if __name__ == "__main__":
    raise SystemExit(main())
