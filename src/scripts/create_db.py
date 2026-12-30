#!/usr/bin/env python3
import argcomplete
import os
import sqlite3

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

FUNCTION_NAME = "create_db"


def log(message, severity="info"):
    get_logger().log(message, severity=severity, source=FUNCTION_NAME)

SCHEMA = """CREATE TABLE IF NOT EXISTS images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    md5_hash TEXT,
    image_hash TEXT,
    path TEXT UNIQUE,
    creation_date TEXT,
    tags TEXT
)"""


def _create_database(db_path, images_path):
    if os.path.exists(db_path) and os.path.getsize(db_path) >= 100:
        db = CPigDb(db_path, images_path)
        db.create_database()
    else:
        conn = sqlite3.connect(db_path)
        try:
            with conn:
                conn.execute(SCHEMA)
        finally:
            conn.close()
        db = CPigDb(db_path, images_path)
        db.create_database()
    return db.get_error()


def _run_json(args):
    config = load_required_config(args.config)
    error = _create_database(config.get_db_path(), config.get_images_path())
    if error != CPigDb.ERROR_STAT_NONE:
        raise CliToolError(
            "DATABASE_CREATE_FAILED",
            "The database could not be created.",
            4,
        )
    return {"created": True}


def _run_text(args):
    config = load_required_config(args.config)
    db_path = config.get_db_path()
    images_path = config.get_images_path()

    error = _create_database(db_path, images_path)
    if error == CPigDb.ERROR_STAT_NONE:
        log(f"Database created successfully at {db_path}.", severity="success")
    else:
        log(f"Failed to create database. Error: {error}", severity="error")


def main():
    args = get_args()
    if args.output == "json":
        return execute_json(CliOutput(args.output), lambda: _run_json(args))
    return execute_text(lambda: _run_text(args))


def get_args():
    parser = CliArgumentParser(description="Create the Photo Tools database.")
    parser.add_argument('--config', required=True, type=absolute_path, help='Absolute path to configuration file')
    add_output_argument(parser)

    argcomplete.autocomplete(parser)
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(main())
