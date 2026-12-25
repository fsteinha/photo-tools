#!/usr/bin/env python3
import argcomplete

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

FUNCTION_NAME = "set_tags"


def log(message, severity="info"):
    get_logger().log(message, severity=severity, source=FUNCTION_NAME)


# library function
def set_tags(db: CPigDb, identifier, tags) -> bool:
    """Set tags for an image. identifier is an int DB id or a filename stem."""
    return db.set_tags(identifier, tags)


def _run_json(args):
    config = load_required_config(args.config)
    db = CPigDb(config.get_db_path(), config.get_images_path())
    if db.get_error() != db.ERROR_STAT_NONE:
        raise CliToolError(
            "DATABASE_OPERATION_FAILED",
            "The database could not be opened.",
            4,
        )

    tags = [tag.strip() for tag in args.tags.split(",") if tag.strip()]
    if set_tags(db, args.id, tags):
        return {"updated": True}
    if db.get_error() != db.ERROR_STAT_NONE:
        raise CliToolError(
            "DATABASE_OPERATION_FAILED",
            "The image tags could not be updated.",
            4,
        )
    raise CliToolError("IMAGE_NOT_FOUND", "The requested image was not found.", 3)


def _run_text(args):
    config = load_required_config(args.config)
    db_path = config.get_db_path()

    db = CPigDb(db_path, config.get_images_path())
    if db.get_error() != db.ERROR_STAT_NONE:
        log(f"Error opening database: {db.get_error()}", severity="error")
        exit(1)

    tags = [t.strip() for t in args.tags.split(",") if t.strip()]
    identifier = args.id if args.id is not None else args.name

    if set_tags(db, identifier, tags):
        log(f"Tags set for {identifier!r}: {','.join(tags)}", severity="success")
    else:
        log(f"Image not found: {identifier!r}", severity="error")
        exit(1)


def main():
    args = parse_args()
    if args.output == "json":
        return execute_json(CliOutput(args.output), lambda: _run_json(args))
    return execute_text(lambda: _run_text(args))


def parse_args():
    parser = CliArgumentParser(description="Set tags for an image in the database.")
    parser.add_argument("--id", type=int, help="DB row id of the image")
    parser.add_argument("--name", help="Filename stem of the image (e.g. 2023_05_17__10_30_45)")
    parser.add_argument("--tags", required=True, help="Comma-separated tags to set")
    parser.add_argument("--config", required=True, type=absolute_path, help="Absolute path to configuration file")
    add_output_argument(parser)
    argcomplete.autocomplete(parser)
    args = parser.parse_args()
    if args.output == "json" and args.id is None:
        parser.error("--id is required for JSON output.")
    if args.id is None and not args.name:
        parser.error("--id or --name is required")
    if args.id is not None and args.name is not None:
        parser.error("Use either --id or --name, not both.")
    return args


if __name__ == "__main__":
    raise SystemExit(main())
