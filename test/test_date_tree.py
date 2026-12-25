"""Tests for chronological date-tree grouping."""

from contextlib import closing
import sqlite3

import pytest

from lib.cpigdb import DatabaseSchemaError, build_date_tree
from lib.version import CURRENT_VERSION, KEY_DB_VERSION


def create_database(path, rows=()):
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "CREATE TABLE images ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "md5_hash TEXT,"
            "image_hash TEXT,"
            "path TEXT UNIQUE,"
            "creation_date TEXT,"
            "tags TEXT)"
        )
        connection.execute(
            "CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)"
        )
        connection.execute(
            "INSERT INTO metadata (key, value) VALUES (?, ?)",
            (KEY_DB_VERSION, CURRENT_VERSION),
        )
        connection.executemany(
            "INSERT INTO images (id, path, creation_date) VALUES (?, ?, ?)",
            rows,
        )


def test_tree_groups_dates_and_invalid_values_with_subtree_counts(tmp_path):
    database_path = tmp_path / "catalog.db"
    rows = [
        (1, "one.jpg", "2024-02-29"),
        (2, "two.jpg", "2023-12-31"),
        (3, "three.jpg", "2024-01-01"),
        (4, "four.jpg", "2024-02-29"),
        (5, "five.jpg", None),
        (6, "six.jpg", ""),
        (7, "seven.jpg", "  "),
        (8, "eight.jpg", "2024-2-01"),
        (9, "nine.jpg", "2023-02-29"),
        (10, "ten.jpg", "2024-13-01"),
        (11, "eleven.jpg", sqlite3.Binary(b"2024-01-01")),
    ]
    create_database(database_path, rows)
    original_database = database_path.read_bytes()

    result = build_date_tree(database_path)

    assert result == {
        "nodes": [
            {
                "selector": "date:year:2023",
                "level": "year",
                "label": "2023",
                "image_count": 1,
                "children": [
                    {
                        "selector": "date:month:2023-12",
                        "level": "month",
                        "label": "2023-12",
                        "image_count": 1,
                        "children": [
                            {
                                "selector": "date:day:2023-12-31",
                                "level": "day",
                                "label": "2023-12-31",
                                "image_count": 1,
                                "children": [],
                            }
                        ],
                    }
                ],
            },
            {
                "selector": "date:year:2024",
                "level": "year",
                "label": "2024",
                "image_count": 3,
                "children": [
                    {
                        "selector": "date:month:2024-01",
                        "level": "month",
                        "label": "2024-01",
                        "image_count": 1,
                        "children": [
                            {
                                "selector": "date:day:2024-01-01",
                                "level": "day",
                                "label": "2024-01-01",
                                "image_count": 1,
                                "children": [],
                            }
                        ],
                    },
                    {
                        "selector": "date:month:2024-02",
                        "level": "month",
                        "label": "2024-02",
                        "image_count": 2,
                        "children": [
                            {
                                "selector": "date:day:2024-02-29",
                                "level": "day",
                                "label": "2024-02-29",
                                "image_count": 2,
                                "children": [],
                            }
                        ],
                    },
                ],
            },
            {
                "selector": "date:undated",
                "level": "undated",
                "label": "Undated",
                "image_count": 7,
                "children": [],
            },
        ]
    }
    assert database_path.read_bytes() == original_database
    assert not database_path.with_name("catalog.db-journal").exists()


def test_empty_database_produces_no_tree_nodes(tmp_path):
    database_path = tmp_path / "empty.db"
    create_database(database_path)

    assert build_date_tree(database_path) == {"nodes": []}


def test_tree_reuses_current_schema_validation(tmp_path):
    database_path = tmp_path / "unsupported.db"
    with closing(sqlite3.connect(database_path)) as connection, connection:
        connection.execute(
            "CREATE TABLE images (id INTEGER PRIMARY KEY, creation_date TEXT)"
        )
        connection.execute(
            "CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)"
        )
        connection.execute(
            "INSERT INTO metadata (key, value) VALUES (?, ?)",
            (KEY_DB_VERSION, CURRENT_VERSION),
        )

    with pytest.raises(DatabaseSchemaError, match="unsupported"):
        build_date_tree(database_path)
