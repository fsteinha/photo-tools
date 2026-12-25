#!/usr/bin/env python3
import argparse
import argcomplete
from datetime import datetime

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

FUNCTION_NAME = "search_images"


def log(message, severity="info"):
    get_logger().log(message, severity=severity, source=FUNCTION_NAME)


# library function
def search_images(db: CPigDb, date=None, date_from=None, date_to=None, tags=None) -> dict:
    """Search images by date and/or tags. Returns {"paths": [...], "count": N}."""
    return db.search(date=date, date_from=date_from, date_to=date_to, tags=tags)


def _run_json(args):
    config = load_required_config(args.config)
    db = CPigDb(config.get_db_path(), config.get_images_path())
    if db.get_error() != db.ERROR_STAT_NONE:
        raise CliToolError(
            "DATABASE_OPERATION_FAILED",
            "The database could not be opened.",
            4,
        )

    tags = [tag.strip() for tag in args.tags.split(",") if tag.strip()] if args.tags else None
    result = search_images(
        db,
        date=args.date,
        date_from=args.date_from,
        date_to=args.date_to,
        tags=tags,
    )
    if db.get_error() != db.ERROR_STAT_NONE:
        raise CliToolError(
            "DATABASE_OPERATION_FAILED",
            "The search could not be completed.",
            4,
        )
    return result


def _run_text(args):
    config = load_required_config(args.config)
    db_path = config.get_db_path()

    db = CPigDb(db_path, config.get_images_path())
    if db.get_error() != db.ERROR_STAT_NONE:
        log(f"Error opening database: {db.get_error()}", severity="error")
        exit(1)

    tags = None
    if args.tags:
        tags = [t.strip() for t in args.tags.split(",") if t.strip()]

    result = search_images(db, date=args.date, date_from=args.date_from,
                           date_to=args.date_to, tags=tags)
    for path in result["paths"]:
        print(path)
    log(f"{result['count']} images found.", severity="info")


def main():
    args = parse_args()
    if args.output == "json":
        return execute_json(CliOutput(args.output), lambda: _run_json(args))
    return execute_text(lambda: _run_text(args))


def _iso_date(value):
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError as error:
        raise argparse.ArgumentTypeError("Dates must use YYYY-MM-DD format.") from error
    if parsed.strftime("%Y-%m-%d") != value:
        raise argparse.ArgumentTypeError("Dates must use YYYY-MM-DD format.")
    return value


def parse_args():
    parser = CliArgumentParser(description="Search the image database.")
    parser.add_argument("--date", type=_iso_date, help="Exact date (YYYY-MM-DD)")
    parser.add_argument("--from", dest="date_from", type=_iso_date, help="Start of date range (YYYY-MM-DD)")
    parser.add_argument("--to", dest="date_to", type=_iso_date, help="End of date range (YYYY-MM-DD)")
    parser.add_argument("--tags", help="Comma-separated tags (all must be present)")
    parser.add_argument("--config", required=True, type=absolute_path, help="Absolute path to configuration file")
    add_output_argument(parser)
    argcomplete.autocomplete(parser)
    args = parser.parse_args()
    if args.date_from and args.date_to and args.date_from > args.date_to:
        parser.error("The --from date must not be later than --to.")
    return args


if __name__ == "__main__":
    raise SystemExit(main())
