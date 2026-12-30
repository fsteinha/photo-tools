#!/usr/bin/env python3
"""Database schema version management for Photo Tools.

Every tool script imports this module and asks whether the database is at
the current schema stand.  The current version is ``CURRENT_VERSION``;
it is stored in the database's ``metadata`` table as ``db_version``.
"""

from __future__ import annotations

import sqlite3

CURRENT_VERSION = "1.0"

TABLE_METADATA = "metadata"
KEY_DB_VERSION = "db_version"


def get_db_version(conn: sqlite3.Connection) -> str | None:
    """Return the stored ``db_version`` or ``None`` if unavailable."""
    try:
        row = conn.execute(
            f"SELECT value FROM {TABLE_METADATA} WHERE key=?",
            (KEY_DB_VERSION,),
        ).fetchone()
    except sqlite3.DatabaseError:
        return None
    return row[0] if row else None


def is_current(conn: sqlite3.Connection) -> bool:
    """Return True if the database reports the current schema version."""
    return get_db_version(conn) == CURRENT_VERSION
