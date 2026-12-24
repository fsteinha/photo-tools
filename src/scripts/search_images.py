#!/usr/bin/env python3
import argparse
import argcomplete
import os

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


from lib.cpigdb import CPigDb
from lib.config import Config
from lib.logger import get_logger

FUNCTION_NAME = "search_images"


def log(message, severity="info"):
    get_logger().log(message, severity=severity, source=FUNCTION_NAME)


# library function
def search_images(db: CPigDb, date=None, date_from=None, date_to=None, tags=None) -> dict:
    """Search images by date and/or tags. Returns {"paths": [...], "count": N}."""
    return db.search(date=date, date_from=date_from, date_to=date_to, tags=tags)


def main():
    args = parse_args()
    config = Config(args.config)
    config.ensure_file()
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


def parse_args():
    parser = argparse.ArgumentParser(description="Search the image database.")
    parser.add_argument("--date", help="Exact date (YYYY-MM-DD)")
    parser.add_argument("--from", dest="date_from", help="Start of date range (YYYY-MM-DD)")
    parser.add_argument("--to", dest="date_to", help="End of date range (YYYY-MM-DD)")
    parser.add_argument("--tags", help="Comma-separated tags (all must be present)")
    parser.add_argument("--config", default=Config.default_config_path(), type=str, help="Path to configuration file")
    argcomplete.autocomplete(parser)
    return parser.parse_args()


if __name__ == "__main__":
    main()
