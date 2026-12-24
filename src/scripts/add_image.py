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
def main():
    args = parse_args()
    config = Config(args.config)
    config.ensure_file()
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


def parse_args():
    parser = argparse.ArgumentParser(description="Check database consistency.")
    parser.add_argument("--photo", help="Path to the photo which should insert.")
    parser.add_argument("--dir", help="Path to the directory containing photos.")
    parser.add_argument('--config', default=Config.default_config_path(), type=str, help='Path to configuration file')
    parser.add_argument('--dryrun', action='store_true', help='Perform a dry run without making any changes to the database')
    parser.add_argument('--tags', type=str, default=None, help='Comma-separated tags to store for added images')
    argcomplete.autocomplete(parser)
    return parser.parse_args()


if __name__ == "__main__":
    main()
