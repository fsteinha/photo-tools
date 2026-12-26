"""Black-box regression suite for the export tool (P5-T05).

No production code changes; every scenario runs through the CLI as a subprocess
in a throwaway tmp_path workspace.
"""

import json
import os
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

from conftest import run_script, make_jpeg
from lib.version import CURRENT_VERSION, KEY_DB_VERSION

from test_export_tool import (
    create_registry,
    create_database,
    write_config,
    make_photo,
    run_export_json,
    parse_json_output,
    write_collection_file,
)


def make_collection(tmp_path, profile_root, record, image_ids, collection_id="col-1"):
    collections_root = tmp_path / "collections"
    collection_file = collections_root / str(1000) / f"{record.profile_id}.json"
    document = {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": record.profile_id,
        "collections": [{"id": collection_id, "name": "Regression", "image_ids": sorted(image_ids)}],
    }
    write_collection_file(collection_file, document)
    return collection_file


def test_empty_collection_fails_with_no_archive(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    collection_file = make_collection(tmp_path, profile_root, record, [])
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path,
                             "--collection-id", "col-1")
    assert result.returncode == 4
    payload = parse_json_output(result)
    assert payload["error"]["code"] == "EXPORT_EMPTY"
    assert not list((tmp_path / "exports").glob("*.zip")) if (tmp_path / "exports").exists() else True


def test_missing_collection_fails_explicitly(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    collection_file = make_collection(tmp_path, profile_root, record, [2])
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path,
                             "--collection-id", "missing-col")
    assert result.returncode == 4
    payload = parse_json_output(result)
    assert payload["error"]["code"] == "COLLECTIONS_NOT_FOUND"


def test_missing_file_partial_success_and_collection_untouched(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    collection_file = make_collection(tmp_path, profile_root, record, [2, 3])
    before = collection_file.read_bytes()
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None), (3, "missing.jpg", "2024-01-02", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2", "--id", "3")
    assert result.returncode == 3
    data = parse_json_output(result)["data"]
    assert data["entries_count"] == 1
    assert data["failed"][0]["id"] == 3
    assert data["failed"][0]["error"] == "IMAGE_MISSING"
    assert collection_file.read_bytes() == before


def test_duplicate_filenames_in_different_subdirectories_are_unique(tmp_path):
    profile_root, record = create_registry(tmp_path)
    photos = tmp_path / "photos"
    (photos / "sub-a").mkdir(parents=True)
    (photos / "sub-b").mkdir(parents=True)
    make_jpeg(photos / "sub-a" / "a.jpg", "2023:05:17 10:30:45", "red")
    make_jpeg(photos / "sub-b" / "a.jpg", "2023:05:17 11:30:45", "blue")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [
        (2, "sub-a/a.jpg", "2024-01-01", None),
        (3, "sub-b/a.jpg", "2024-01-02", None),
    ])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2", "--id", "3")
    assert result.returncode == 0
    data = parse_json_output(result)["data"]
    with zipfile.ZipFile(data["archive_path"]) as archive:
        names = archive.namelist()
    assert set(names) == {"sub-a/a.jpg", "sub-b/a.jpg"}


def test_unsafe_paths_fail_explicitly(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    photos = tmp_path / "photos"
    outside = tmp_path / "outside.jpg"
    outside.write_text("secret", encoding="utf-8")
    (photos / "link.jpg").symlink_to(outside)
    db_path = tmp_path / "catalog.db"
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute("CREATE TABLE images (id INTEGER PRIMARY KEY AUTOINCREMENT, md5_hash TEXT, image_hash TEXT, path TEXT, creation_date TEXT, tags TEXT)")
        connection.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)")
        connection.execute("INSERT INTO metadata (key, value) VALUES (?, ?)", (KEY_DB_VERSION, CURRENT_VERSION))
        connection.executemany(
            "INSERT INTO images (id, path, creation_date, tags) VALUES (?, ?, ?, ?)",
            [(2, "../escape.jpg", "2024-01-01", None),
             (3, "link.jpg", "2024-01-02", None),
             (4, "a.jpg", "2024-01-03", None)],
        )
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2", "--id", "3", "--id", "4")
    assert result.returncode == 3
    data = parse_json_output(result)["data"]
    failed_errors = {entry["id"]: entry["error"] for entry in data["failed"]}
    assert failed_errors[2] == "IMAGE_PATH_TRAVERSAL"
    assert failed_errors[3] == "IMAGE_PATH_SYMLINK"
    assert data["entries_count"] == 1


def test_size_limit_leaves_no_archive(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2", "--max-size-bytes", "10")
    assert result.returncode == 4
    assert parse_json_output(result)["error"]["code"] == "EXPORT_SIZE_LIMIT"
    exports = tmp_path / "exports"
    assert not exports.exists() or not list(exports.rglob("*.zip"))


def test_successful_export_leaves_no_temp_files(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2")
    assert result.returncode == 0
    exports = tmp_path / "exports"
    assert list(exports.glob(".tmp-*")) == []
    assert list(exports.glob(".job-*")) == []
    jobs_dir = exports / "jobs"
    assert list(jobs_dir.glob(".job-*")) == []
    assert [path.name for path in exports.glob("*.zip")] != []


def test_failed_export_leaves_no_temp_files(tmp_path):
    profile_root, record = create_registry(tmp_path)
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "nothing.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2")
    assert result.returncode == 4
    exports = tmp_path / "exports"
    assert not exports.exists() or not list(exports.rglob(".tmp-*"))
    jobs_dir = exports / "jobs"
    if jobs_dir.exists():
        assert list(jobs_dir.glob(".job-*")) == []


def test_job_lifecycle_defer_then_status(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    defer = run_script(
        "export_tool.py",
        "--defer",
        "--export-dir", str(tmp_path / "exports"),
        "--output", "json",
        cwd=tmp_path,
    )
    assert defer.returncode == 0
    deferred = json.loads(defer.stdout)["data"]
    assert deferred["status"] == "queued"

    status = run_script(
        "export_tool.py",
        "--status-id", deferred["job_id"],
        "--export-dir", str(tmp_path / "exports"),
        "--output", "json",
        cwd=tmp_path,
    )
    assert status.returncode == 0
    assert json.loads(status.stdout)["data"]["status"] == "queued"

    completed = run_export_json(tmp_path, record, config_path, "--id", "2")
    assert completed.returncode == 0
    completed_data = parse_json_output(completed)["data"]
    assert completed_data["status"] == "completed"
    completed_status = run_script(
        "export_tool.py",
        "--status-id", completed_data["job_id"],
        "--export-dir", str(tmp_path / "exports"),
        "--output", "json",
        cwd=tmp_path,
    )
    assert json.loads(completed_status.stdout)["data"]["archive_path"] == completed_data["archive_path"]


def test_profile_isolation_refuses_export(tmp_path):
    profile_root, record = create_registry(tmp_path, allowed_uids=(1000,))
    make_photo(tmp_path, "a.jpg")
    collection_file = make_collection(tmp_path, profile_root, record, [2])
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path,
                             "--collection-id", "col-1", uid=2000)
    assert result.returncode == 2
    assert parse_json_output(result)["error"]["code"] == "COLLECTIONS_UNAUTHORIZED"
    assert not (tmp_path / "exports").exists()


def test_collection_file_is_never_modified(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    collection_file = make_collection(tmp_path, profile_root, record, [2])
    before = collection_file.read_bytes()
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path,
                             "--collection-id", "col-1")
    assert result.returncode == 0
    assert collection_file.read_bytes() == before
