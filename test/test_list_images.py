"""Tests for the paginated image metadata CLI."""

from contextlib import closing
import json
import sqlite3
from pathlib import Path

import pytest

from conftest import run_script
from lib.version import CURRENT_VERSION, KEY_DB_VERSION


def create_database(path, rows=(), *, include_tags=True, id_primary_key=True):
    tags_column = ", tags TEXT" if include_tags else ""
    id_column = (
        "id INTEGER PRIMARY KEY AUTOINCREMENT"
        if id_primary_key
        else "id INTEGER"
    )
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "CREATE TABLE images ("
            f"{id_column},"
            "md5_hash TEXT,"
            "image_hash TEXT,"
            "path TEXT UNIQUE,"
            "creation_date TEXT"
            f"{tags_column})"
        )
        connection.execute(
            "CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)"
        )
        connection.execute(
            "INSERT INTO metadata (key, value) VALUES (?, ?)",
            (KEY_DB_VERSION, CURRENT_VERSION),
        )
        if include_tags:
            connection.executemany(
                "INSERT INTO images (id, path, creation_date, tags) "
                "VALUES (?, ?, ?, ?)",
                rows,
            )


def write_config(workspace, database_path):
    config_path = workspace / "config.json"
    config_path.write_text(
        json.dumps({
            "db_path": str(database_path),
            "images_path": str(workspace / "photos"),
            "image_extensions": [".jpg", ".jpeg", ".png"],
        }),
        encoding="utf-8",
    )
    return config_path


def run_json(*args, cwd):
    result = run_script("list_images.py", *args, "--output", "json", cwd=cwd)
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == 1
    return result, payload


def test_json_listing_is_stably_ordered_paginated_and_read_only(tmp_path):
    database_path = tmp_path / "catalog.db"
    create_database(
        database_path,
        [
            (40, "private/third.jpg", "2024-03-01", "family,trip"),
            (2, "private/first.jpg", "2024-01-01", "family"),
            (7, "private/second.jpg", None, None),
        ],
    )
    config_path = write_config(tmp_path, database_path)
    original_database = database_path.read_bytes()

    first_result, first = run_json(
        "--config",
        str(config_path),
        "--page",
        "1",
        "--page-size",
        "2",
        cwd=tmp_path,
    )
    second_result, second = run_json(
        "--config",
        str(config_path),
        "--page",
        "2",
        "--page-size",
        "2",
        cwd=tmp_path,
    )

    assert first_result.returncode == second_result.returncode == 0
    assert first["data"] == {
        "items": [
            {
                "id": 2,
                "filename": "first.jpg",
                "creation_date": "2024-01-01",
                "tags": ["family"],
            },
            {
                "id": 7,
                "filename": "second.jpg",
                "creation_date": None,
                "tags": [],
            },
        ],
        "pagination": {
            "page": 1,
            "page_size": 2,
            "total_items": 3,
            "total_pages": 2,
            "has_previous": False,
            "has_next": True,
        },
    }
    assert second["data"]["items"] == [{
        "id": 40,
        "filename": "third.jpg",
        "creation_date": "2024-03-01",
        "tags": ["family", "trip"],
    }]
    assert second["data"]["pagination"] == {
        "page": 2,
        "page_size": 2,
        "total_items": 3,
        "total_pages": 2,
        "has_previous": True,
        "has_next": False,
    }
    assert str(database_path) not in first_result.stdout
    assert "private/" not in first_result.stdout
    assert database_path.read_bytes() == original_database
    assert not database_path.with_name("catalog.db-journal").exists()


def test_empty_and_out_of_range_pages_return_empty_results(tmp_path):
    database_path = tmp_path / "empty.db"
    create_database(database_path)
    config_path = write_config(tmp_path, database_path)

    for page in ("1", "999"):
        result, payload = run_json(
            "--config",
            str(config_path),
            "--page",
            page,
            "--page-size",
            "5",
            cwd=tmp_path,
        )
        assert result.returncode == 0
        assert payload["data"]["items"] == []
        assert payload["data"]["pagination"]["total_items"] == 0
        assert payload["data"]["pagination"]["total_pages"] == 0
        assert payload["data"]["pagination"]["page"] == int(page)


@pytest.mark.parametrize(
    "pagination_args",
    [
        ["--page", "0"],
        ["--page-size", "3", "--max-page-size", "2"],
        ["--page-size", "0"],
        ["--max-page-size", "0"],
    ],
)
def test_invalid_pagination_uses_json_argument_error(
    tmp_path,
    pagination_args,
):
    database_path = tmp_path / "catalog.db"
    create_database(database_path)
    config_path = write_config(tmp_path, database_path)

    result, payload = run_json(
        "--config",
        str(config_path),
        *pagination_args,
        cwd=tmp_path,
    )

    assert result.returncode == 2
    assert payload == {
        "schema_version": 1,
        "ok": False,
        "error": {
            "code": "INVALID_ARGUMENTS",
            "message": "Invalid command-line arguments.",
        },
    }


def test_missing_or_invalid_config_and_database_fail_without_defaults(
    tmp_path,
    monkeypatch,
):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    missing_config = tmp_path / "missing.json"
    result, payload = run_json(
        "--config",
        str(missing_config),
        cwd=tmp_path,
    )
    assert result.returncode == 2
    assert payload["error"]["code"] == "CONFIG_NOT_FOUND"
    assert not missing_config.exists()

    invalid_config = tmp_path / "invalid.json"
    invalid_config.write_text("{", encoding="utf-8")
    result, payload = run_json(
        "--config",
        str(invalid_config),
        cwd=tmp_path,
    )
    assert result.returncode == 2
    assert payload["error"]["code"] == "CONFIG_INVALID"

    missing_database = tmp_path / "missing.db"
    config_path = write_config(tmp_path, missing_database)
    result, payload = run_json(
        "--config",
        str(config_path),
        cwd=tmp_path,
    )
    assert result.returncode == 3
    assert payload["error"]["code"] == "DATABASE_NOT_FOUND"
    assert not missing_database.exists()
    assert not (tmp_path / "cpig_database.db").exists()
    assert not (
        tmp_path / "home" / ".config" / "photo-tools" / "config.json"
    ).exists()


def test_unsupported_schema_fails_without_changing_database(tmp_path):
    database_path = tmp_path / "old.db"
    create_database(database_path, include_tags=False)
    config_path = write_config(tmp_path, database_path)
    original_database = database_path.read_bytes()

    result, payload = run_json(
        "--config",
        str(config_path),
        cwd=tmp_path,
    )

    assert result.returncode == 3
    assert payload["error"]["code"] == "DATABASE_SCHEMA_UNSUPPORTED"
    assert database_path.read_bytes() == original_database


def test_non_primary_key_image_id_is_rejected(tmp_path):
    database_path = tmp_path / "invalid-id.db"
    create_database(database_path, id_primary_key=False)
    config_path = write_config(tmp_path, database_path)

    result, payload = run_json(
        "--config",
        str(config_path),
        cwd=tmp_path,
    )

    assert result.returncode == 3
    assert payload["error"]["code"] == "DATABASE_SCHEMA_UNSUPPORTED"


def test_text_listing_does_not_expose_database_paths(tmp_path):
    database_path = tmp_path / "catalog.db"
    create_database(
        database_path,
        [(1, "private/photo.jpg", "2024-01-01", "family")],
    )
    config_path = write_config(tmp_path, database_path)

    result = run_script(
        "list_images.py",
        "--config",
        str(config_path),
        "--page-size",
        "5",
        cwd=tmp_path,
    )

    assert result.returncode == 0
    assert "photo.jpg" in result.stdout
    assert "2024-01-01" in result.stdout
    assert str(database_path) not in result.stdout
    assert "private/" not in result.stdout


@pytest.fixture
def tree_query_workspace(tmp_path):
    database_path = tmp_path / "tree-query.db"
    create_database(
        database_path,
        [
            (1, "private/first.jpg", "2024-01-10", "family, trip"),
            (2, "private/second.jpg", "2024-01-20", "family"),
            (3, "private/third.jpg", "2024-02-01", "trip"),
            (4, "private/fourth.jpg", "2023-12-31", "family"),
            (5, "private/undated.jpg", None, "family"),
            (6, "private/impossible.jpg", "2024-02-30", "family"),
            (7, "private/noncanonical.jpg", "2024-2-01", "family"),
            (
                8,
                "private/blob-date.jpg",
                sqlite3.Binary(b"2024-01-05"),
                "family",
            ),
            (9, "private/not-family.jpg", "2024-01-11", "notfamily"),
        ],
    )
    config_path = write_config(tmp_path, database_path)
    return tmp_path, config_path, database_path


@pytest.mark.parametrize(
    ("selector", "expected_ids"),
    [
        ("date:year:2024", [1, 2, 3, 9]),
        ("date:month:2024-01", [1, 2, 9]),
        ("date:day:2024-01-10", [1]),
        ("date:undated", [5, 6, 7, 8]),
    ],
)
def test_date_selector_returns_its_exact_descendant_images(
    tree_query_workspace,
    selector,
    expected_ids,
):
    workspace, config_path, _ = tree_query_workspace

    result, payload = run_json(
        "--config",
        str(config_path),
        "--strategy",
        "date",
        "--selector",
        selector,
        cwd=workspace,
    )

    assert result.returncode == 0
    assert [item["id"] for item in payload["data"]["items"]] == expected_ids
    if selector == "date:undated":
        blob_date_item = next(
            item for item in payload["data"]["items"] if item["id"] == 8
        )
        assert blob_date_item["creation_date"] is None


def test_tree_selector_tags_and_pagination_are_combined_before_counting(
    tree_query_workspace,
):
    workspace, config_path, database_path = tree_query_workspace
    original_database = database_path.read_bytes()

    result, payload = run_json(
        "--config",
        str(config_path),
        "--strategy",
        "date",
        "--selector",
        "date:year:2024",
        "--tags",
        " family ",
        "--page",
        "2",
        "--page-size",
        "1",
        cwd=workspace,
    )

    assert result.returncode == 0
    assert payload["data"] == {
        "items": [
            {
                "id": 2,
                "filename": "second.jpg",
                "creation_date": "2024-01-20",
                "tags": ["family"],
            }
        ],
        "pagination": {
            "page": 2,
            "page_size": 1,
            "total_items": 2,
            "total_pages": 2,
            "has_previous": True,
            "has_next": False,
        },
    }
    assert str(database_path) not in result.stdout
    assert "private/" not in result.stdout
    assert database_path.read_bytes() == original_database


def test_tag_filter_uses_exact_tokens_and_and_semantics(tree_query_workspace):
    workspace, config_path, _ = tree_query_workspace

    result, payload = run_json(
        "--config",
        str(config_path),
        "--tags",
        "family,trip",
        cwd=workspace,
    )

    assert result.returncode == 0
    assert [item["id"] for item in payload["data"]["items"]] == [1]


@pytest.mark.parametrize(
    ("selector", "page", "tags", "expected_total", "expected_pages"),
    [
        ("date:year:2022", "1", None, 0, 0),
        ("date:year:2024", "99", "family", 2, 2),
    ],
)
def test_filtered_no_match_and_out_of_range_pages_are_empty(
    tree_query_workspace,
    selector,
    page,
    tags,
    expected_total,
    expected_pages,
):
    workspace, config_path, _ = tree_query_workspace
    args = [
        "--config",
        str(config_path),
        "--strategy",
        "date",
        "--selector",
        selector,
        "--page",
        page,
        "--page-size",
        "1",
    ]
    if tags:
        args.extend(("--tags", tags))

    result, payload = run_json(*args, cwd=workspace)

    assert result.returncode == 0
    assert payload["data"]["items"] == []
    assert payload["data"]["pagination"]["total_items"] == expected_total
    assert payload["data"]["pagination"]["total_pages"] == expected_pages
    assert payload["data"]["pagination"]["page"] == int(page)


@pytest.mark.parametrize(
    ("strategy", "selector", "expected_code"),
    [
        ("unsupported", "any:value", "TREE_STRATEGY_UNSUPPORTED"),
        ("date", "date:year:2024' OR 1=1 --", "TREE_SELECTOR_INVALID"),
    ],
)
def test_unknown_strategy_or_invalid_selector_is_a_safe_error(
    tree_query_workspace,
    strategy,
    selector,
    expected_code,
):
    workspace, config_path, _ = tree_query_workspace

    result, payload = run_json(
        "--config",
        str(config_path),
        "--strategy",
        strategy,
        "--selector",
        selector,
        cwd=workspace,
    )

    assert result.returncode == 2
    assert payload["ok"] is False
    assert payload["error"]["code"] == expected_code
    assert "OR 1=1" not in result.stdout


@pytest.mark.parametrize(
    "selection_args",
    [
        ["--selector", "date:year:2024"],
        ["--strategy", "date"],
    ],
)
def test_strategy_and_selector_must_be_supplied_together(
    tree_query_workspace,
    selection_args,
):
    workspace, config_path, _ = tree_query_workspace

    result, payload = run_json(
        "--config",
        str(config_path),
        *selection_args,
        cwd=workspace,
    )

    assert result.returncode == 2
    assert payload["error"]["code"] == "INVALID_ARGUMENTS"


def make_boundary_workspace(tmp_path):
    database_path = tmp_path / "boundary.db"
    create_database(
        database_path,
        [
            (1, "private/jan10.jpg", "2024-01-10", "family"),
            (2, "private/jan11.jpg", "2024-01-11", "trip"),
            (3, "private/feb01.jpg", "2024-02-01", "family"),
            (4, "private/feb29a.jpg", "2024-02-29", "trip"),
            (5, "private/feb29b.jpg", "2024-02-29", "family"),
            (6, "private/dec31.jpg", "2023-12-31", "family"),
            (7, "private/empty-date.jpg", "", None),
            (8, "private/space-date.jpg", "   ", None),
            (9, "private/impossible-date.jpg", "2023-02-29", None),
            (10, "private/month13.jpg", "2024-13-01", None),
            (11, "private/noncanonical.jpg", "2024-1-01", None),
            (12, "private/null-date.jpg", None, None),
        ],
    )
    with closing(sqlite3.connect(database_path)) as connection, connection:
        connection.execute(
            "INSERT INTO images (id, path, creation_date, tags) "
            "VALUES (?, ?, ?, ?)",
            (13, "private/blob-date.jpg", sqlite3.Binary(b"2024-01-05"), None),
        )
    config_path = write_config(tmp_path, database_path)
    return tmp_path, config_path, database_path


@pytest.mark.parametrize(
    ("selector", "expected_ids"),
    [
        ("date:year:2024", [1, 2, 3, 4, 5]),
        ("date:year:2023", [6]),
        ("date:month:2024-01", [1, 2]),
        ("date:month:2024-02", [3, 4, 5]),
        ("date:month:2023-12", [6]),
        ("date:day:2024-02-29", [4, 5]),
        ("date:day:2024-01-10", [1]),
        ("date:day:2023-12-31", [6]),
        ("date:undated", [7, 8, 9, 10, 11, 12, 13]),
    ],
)
def test_year_month_day_descendant_selectors_return_exact_ids(
    tmp_path,
    selector,
    expected_ids,
):
    workspace, config_path, _ = make_boundary_workspace(tmp_path)

    result, payload = run_json(
        "--config",
        str(config_path),
        "--strategy",
        "date",
        "--selector",
        selector,
        cwd=workspace,
    )

    assert result.returncode == 0
    assert [item["id"] for item in payload["data"]["items"]] == expected_ids
    assert payload["data"]["pagination"]["total_items"] == len(expected_ids)
    assert payload["data"]["pagination"]["total_pages"] == 1


def test_pagination_boundaries_respect_total_and_overshoot(tmp_path):
    workspace, config_path, _ = make_boundary_workspace(tmp_path)

    exact_fit = run_json(
        "--config",
        str(config_path),
        "--strategy",
        "date",
        "--selector",
        "date:year:2024",
        "--tags",
        "family",
        "--page",
        "1",
        "--page-size",
        "3",
        cwd=workspace,
    )
    assert exact_fit[0].returncode == 0
    assert exact_fit[1]["data"]["items"] == [
        {
            "id": 1,
            "filename": "jan10.jpg",
            "creation_date": "2024-01-10",
            "tags": ["family"],
        },
        {
            "id": 3,
            "filename": "feb01.jpg",
            "creation_date": "2024-02-01",
            "tags": ["family"],
        },
        {
            "id": 5,
            "filename": "feb29b.jpg",
            "creation_date": "2024-02-29",
            "tags": ["family"],
        },
    ]
    assert exact_fit[1]["data"]["pagination"] == {
        "page": 1,
        "page_size": 3,
        "total_items": 3,
        "total_pages": 1,
        "has_previous": False,
        "has_next": False,
    }

    last_page = run_json(
        "--config",
        str(config_path),
        "--strategy",
        "date",
        "--selector",
        "date:month:2024-02",
        "--page",
        "2",
        "--page-size",
        "2",
        cwd=workspace,
    )
    assert last_page[0].returncode == 0
    assert [item["id"] for item in last_page[1]["data"]["items"]] == [5]
    assert last_page[1]["data"]["pagination"]["has_previous"] is True
    assert last_page[1]["data"]["pagination"]["has_next"] is False

    overshoot = run_json(
        "--config",
        str(config_path),
        "--strategy",
        "date",
        "--selector",
        "date:month:2024-02",
        "--page",
        "3",
        "--page-size",
        "2",
        cwd=workspace,
    )
    assert overshoot[0].returncode == 0
    assert overshoot[1]["data"]["items"] == []
    assert overshoot[1]["data"]["pagination"]["total_items"] == 3
    assert overshoot[1]["data"]["pagination"]["total_pages"] == 2
    assert overshoot[1]["data"]["pagination"]["page"] == 3


def test_undated_node_is_empty_when_database_has_only_dated_rows(tmp_path):
    database_path = tmp_path / "only-dated.db"
    create_database(
        database_path,
        [
            (1, "private/only.jpg", "2024-01-10", "family"),
        ],
    )
    config_path = write_config(tmp_path, database_path)

    result, payload = run_json(
        "--config",
        str(config_path),
        "--strategy",
        "date",
        "--selector",
        "date:undated",
        cwd=tmp_path,
    )

    assert result.returncode == 0
    assert payload["data"]["items"] == []
    assert payload["data"]["pagination"]["total_items"] == 0
    assert payload["data"]["pagination"]["total_pages"] == 0


def test_dated_nodes_are_empty_when_database_has_only_undated_rows(tmp_path):
    database_path = tmp_path / "only-undated.db"
    create_database(
        database_path,
        [
            (1, "private/null.jpg", None, "family"),
            (2, "private/empty.jpg", "", None),
        ],
    )
    config_path = write_config(tmp_path, database_path)

    for selector in ("date:year:2024", "date:month:2024-01", "date:day:2024-01-10"):
        result, payload = run_json(
            "--config",
            str(config_path),
            "--strategy",
            "date",
            "--selector",
            selector,
            cwd=tmp_path,
        )

        assert result.returncode == 0
        assert payload["data"]["items"] == []
        assert payload["data"]["pagination"]["total_items"] == 0
        assert payload["data"]["pagination"]["total_pages"] == 0


def test_missing_dates_are_classified_undated_and_returned_as_null_for_non_text(
    tmp_path,
):
    workspace, config_path, _ = make_boundary_workspace(tmp_path)

    result, payload = run_json(
        "--config",
        str(config_path),
        "--strategy",
        "date",
        "--selector",
        "date:undated",
        cwd=workspace,
    )

    assert result.returncode == 0
    by_id = {item["id"]: item for item in payload["data"]["items"]}
    assert set(by_id) == {7, 8, 9, 10, 11, 12, 13}
    assert by_id[12]["creation_date"] is None
    assert by_id[13]["creation_date"] is None
    # Raw string values are returned unchanged for display.
    assert by_id[7]["creation_date"] == ""
    assert by_id[8]["creation_date"] == "   "


def test_tree_node_counts_match_listing_totals(tmp_path):
    workspace, config_path, database_path = make_boundary_workspace(tmp_path)

    tree_result = run_script(
        "tree_tool.py",
        "--config",
        str(config_path),
        "--strategy",
        "date",
        "--output",
        "json",
        cwd=workspace,
    )
    assert tree_result.returncode == 0
    tree_payload = json.loads(tree_result.stdout)
    assert tree_payload["schema_version"] == 1

    def walk(nodes):
        for node in nodes:
            yield node
            yield from walk(node.get("children", []))

    for node in walk(tree_payload["data"]["nodes"]):
        result, payload = run_json(
            "--config",
            str(config_path),
            "--strategy",
            "date",
            "--selector",
            node["query_selector"],
            cwd=workspace,
        )

        assert result.returncode == 0
        assert payload["data"]["pagination"]["total_items"] == node["image_count"]


def test_selector_queries_do_not_modify_database(tmp_path):
    workspace, config_path, database_path = make_boundary_workspace(tmp_path)
    original_database = database_path.read_bytes()

    for selector in ("date:year:2024", "date:undated", "date:day:2024-02-29"):
        result = run_script(
            "list_images.py",
            "--config",
            str(config_path),
            "--strategy",
            "date",
            "--selector",
            selector,
            "--output",
            "json",
            cwd=workspace,
        )
        assert result.returncode == 0

    assert database_path.read_bytes() == original_database
    assert not database_path.with_name("boundary.db-journal").exists()
