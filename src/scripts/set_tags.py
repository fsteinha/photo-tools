#!/usr/bin/env python3
import argparse
import argcomplete

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


from lib.cpigdb import CPigDb
from lib.config import Config
from lib.logger import get_logger

FUNCTION_NAME = "set_tags"


def log(message, severity="info"):
    get_logger().log(message, severity=severity, source=FUNCTION_NAME)


# library function
def set_tags(db: CPigDb, identifier, tags) -> bool:
    """Set tags for an image. identifier is an int DB id or a filename stem."""
    return db.set_tags(identifier, tags)


def main():
    args = parse_args()
    config = Config(args.config)
    config.ensure_file()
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


def parse_args():
    parser = argparse.ArgumentParser(description="Set tags for an image in the database.")
    parser.add_argument("--id", type=int, help="DB row id of the image")
    parser.add_argument("--name", help="Filename stem of the image (e.g. 2023_05_17__10_30_45)")
    parser.add_argument("--tags", required=True, help="Comma-separated tags to set")
    parser.add_argument("--config", default=Config.default_config_path(), type=str, help="Path to configuration file")
    argcomplete.autocomplete(parser)
    args = parser.parse_args()
    if not args.id and not args.name:
        parser.error("--id or --name is required")
    return args


if __name__ == "__main__":
    main()
