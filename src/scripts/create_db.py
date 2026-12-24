#!/usr/bin/env python3
import argparse
import argcomplete
import os
import sqlite3

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


from lib.cpigdb import CPigDb
from lib.config import Config
from lib.logger import get_logger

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


def main():
    args = get_args()
    config = Config(args.config)
    config.ensure_file()
    db_path = config.get_db_path()
    images_path = config.get_images_path()

    if os.path.exists(db_path) and os.path.getsize(db_path) >= 100:
        db = CPigDb(db_path, images_path)
        db.create_database()
        error = db.get_error()
    else:
        conn = sqlite3.connect(db_path)
        try:
            with conn:
                conn.execute(SCHEMA)
        finally:
            conn.close()
        db = CPigDb(db_path, images_path)
        db.create_database()
        error = db.get_error()

    if error == CPigDb.ERROR_STAT_NONE:
        log(f"Database created successfully at {db_path}.", severity="success")
    else:
        log(f"Failed to create database. Error: {error}", severity="error")


def get_args():
    parser = argparse.ArgumentParser(description="Create the Photo Tools database.")
    parser.add_argument('--config', default=Config.default_config_path(), type=str, help='Path to configuration file (default: %(default)s)')

    argcomplete.autocomplete(parser)
    return parser.parse_args()


if __name__ == "__main__":
    main()
