"""Tests for generic tree normalization, strategy selection, and CLI output."""

from contextlib import closing
import json
import sqlite3

import pytest

from conftest import run_script
from lib.tree_strategy import (
    DuplicateTreeStrategyError,
    TreeNode,
    TreeStrategyRegistry,
    TreeStrategyError,
    UnknownTreeStrategyError,
    build_tree,
)
from lib.version import CURRENT_VERSION, KEY_DB_VERSION


def create_database(path, rows):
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


def write_config(workspace, database_path):
    config_path = workspace / "tree-config.json"
    config_path.write_text(
        json.dumps({
            "db_path": str(database_path),
            "images_path": str(workspace / "photos"),
            "image_extensions": [".jpg"],
        }),
        encoding="utf-8",
    )
    return config_path


def run_json(*args, cwd):
    result = run_script("tree_tool.py", *args, "--output", "json", cwd=cwd)
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == 1
    return result, payload


def test_date_strategy_normalizes_to_generic_nodes_without_date_levels(tmp_path):
    database_path = tmp_path / "catalog.db"
    create_database(
        database_path,
        [
            (1, "one.jpg", "2024-05-17"),
            (2, "two.jpg", "2024-05-18"),
            (3, "three.jpg", None),
        ],
    )

    result = build_tree(database_path, "date")

    assert result == {
        "strategy": "date",
        "nodes": [
            {
                "id": "date:year:2024",
                "label": "2024",
                "has_children": True,
                "child_count": 1,
                "image_count": 2,
                "query_selector": "date:year:2024",
                "children": [
                    {
                        "id": "date:month:2024-05",
                        "label": "2024-05",
                        "has_children": True,
                        "child_count": 2,
                        "image_count": 2,
                        "query_selector": "date:month:2024-05",
                        "children": [
                            {
                                "id": "date:day:2024-05-17",
                                "label": "2024-05-17",
                                "has_children": False,
                                "child_count": 0,
                                "image_count": 1,
                                "query_selector": "date:day:2024-05-17",
                                "children": [],
                            },
                            {
                                "id": "date:day:2024-05-18",
                                "label": "2024-05-18",
                                "has_children": False,
                                "child_count": 0,
                                "image_count": 1,
                                "query_selector": "date:day:2024-05-18",
                                "children": [],
                            },
                        ],
                    }
                ],
            },
            {
                "id": "date:undated",
                "label": "Undated",
                "has_children": False,
                "child_count": 0,
                "image_count": 1,
                "query_selector": "date:undated",
                "children": [],
            },
        ],
    }
    assert all(
        "level" not in node
        for year in result["nodes"]
        for node in [year, *year["children"]]
    )


def test_date_strategy_normalizes_an_empty_tree(tmp_path):
    database_path = tmp_path / "empty.db"
    create_database(database_path, ())

    assert build_tree(database_path, "date") == {
        "strategy": "date",
        "nodes": [],
    }


def test_strategy_registry_accepts_an_additional_generic_strategy():
    class FolderStrategy:
        strategy_id = "folder"

        def build_tree(self, _database_path):
            return (
                TreeNode(
                    id="folder:root",
                    label="Library",
                    image_count=1,
                    query_selector="folder:root",
                ),
            )

        def build_selector_filter(self, _query_selector):
            return None

    registry = TreeStrategyRegistry()
    registry.register(FolderStrategy())

    assert build_tree("unused.db", "folder", registry=registry) == {
        "strategy": "folder",
        "nodes": [
            {
                "id": "folder:root",
                "label": "Library",
                "has_children": False,
                "child_count": 0,
                "image_count": 1,
                "query_selector": "folder:root",
                "children": [],
            }
        ],
    }


def test_strategy_selection_is_required_and_unknown_ids_fail_explicitly():
    with pytest.raises(UnknownTreeStrategyError):
        build_tree("unused.db", "")

    with pytest.raises(UnknownTreeStrategyError):
        build_tree("unused.db", "unsupported")


def test_duplicate_strategy_registration_does_not_replace_existing():
    class Strategy:
        strategy_id = "date"

        def build_tree(self, _database_path):
            return ()

        def build_selector_filter(self, _query_selector):
            return None

    registry = TreeStrategyRegistry()
    registry.register(Strategy())
    with pytest.raises(DuplicateTreeStrategyError):
        registry.register(Strategy())


@pytest.mark.parametrize("duplicate_field", ["id", "query_selector"])
def test_duplicate_node_ids_or_selectors_are_rejected(duplicate_field):
    class DuplicateNodeStrategy:
        strategy_id = "duplicate"

        def build_tree(self, _database_path):
            return (
                TreeNode(
                    id="same" if duplicate_field == "id" else "one",
                    label="One",
                    image_count=1,
                    query_selector=(
                        "selector:same"
                        if duplicate_field == "query_selector"
                        else "selector:one"
                    ),
                ),
                TreeNode(
                    id="same" if duplicate_field == "id" else "two",
                    label="Two",
                    image_count=1,
                    query_selector=(
                        "selector:same"
                        if duplicate_field == "query_selector"
                        else "selector:two"
                    ),
                ),
            )

        def build_selector_filter(self, _query_selector):
            return None

    registry = TreeStrategyRegistry((DuplicateNodeStrategy(),))
    with pytest.raises(TreeStrategyError, match="duplicate"):
        build_tree("unused.db", "duplicate", registry=registry)


def test_tree_cli_emits_generic_contract_without_filesystem_paths(tmp_path):
    database_path = tmp_path / "catalog.db"
    create_database(
        database_path,
        [(1, "private/one.jpg", "2024-05-17")],
    )
    config_path = write_config(tmp_path, database_path)

    result, payload = run_json(
        "--config",
        str(config_path),
        "--strategy",
        "date",
        cwd=tmp_path,
    )

    assert result.returncode == 0
    assert payload["ok"] is True
    assert payload["data"]["strategy"] == "date"
    assert payload["data"]["nodes"][0]["id"] == "date:year:2024"
    assert "level" not in payload["data"]["nodes"][0]
    assert str(database_path) not in result.stdout
    assert "private/" not in result.stdout


def test_tree_cli_reports_unknown_strategy_in_standard_json_envelope(tmp_path):
    database_path = tmp_path / "missing.db"
    config_path = write_config(tmp_path, database_path)

    result, payload = run_json(
        "--config",
        str(config_path),
        "--strategy",
        "unsupported",
        cwd=tmp_path,
    )

    assert result.returncode == 2
    assert payload == {
        "schema_version": 1,
        "ok": False,
        "error": {
            "code": "TREE_STRATEGY_UNSUPPORTED",
            "message": "The requested tree strategy is unsupported.",
        },
    }
    assert not database_path.exists()
