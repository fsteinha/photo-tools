"""Tests for the photo-export CLI (P5-T01)."""

import json
import os
import sqlite3
import zipfile
from contextlib import closing
from pathlib import Path

import pytest

from conftest import run_script, make_jpeg
from lib.version import CURRENT_VERSION, KEY_DB_VERSION
from websrv.profile_registry import ProfileRegistry


def create_registry(tmp_path, allowed_uids=(1000,), owner_uid=1000):
    profile_root = tmp_path / "profile-state"
    profile_root.mkdir()
    registry = ProfileRegistry(profile_root)
    record = registry.register_profile(
        display_name="Family photos",
        owner_uid=owner_uid,
        allowed_uids=allowed_uids,
        catalog_mount_id="catalogs",
        database_relative_path="family/library.db",
        photo_mount_id="photos",
        photo_root_relative_path="family",
    )
    return profile_root, record


def create_database(path, rows=()):
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "CREATE TABLE images (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "md5_hash TEXT, image_hash TEXT, path TEXT UNIQUE, creation_date TEXT, tags TEXT)"
        )
        connection.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)")
        connection.execute(
            "INSERT INTO metadata (key, value) VALUES (?, ?)", (KEY_DB_VERSION, CURRENT_VERSION)
        )
        connection.executemany(
            "INSERT INTO images (id, path, creation_date, tags) VALUES (?, ?, ?, ?)", rows
        )


def write_config(workspace, database_path):
    config_path = workspace / "config.json"
    config_path.write_text(json.dumps({
        "db_path": str(database_path),
        "images_path": str(workspace / "photos"),
        "image_extensions": [".jpg", ".jpeg", ".png"],
    }), encoding="utf-8")
    return config_path


def write_collection_file(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    path.write_text(json.dumps(document), encoding="utf-8")
    os.chmod(path, 0o600)


def run_export_json(tmp_path, record, config_path, *args, uid=1000):
    collections_root = tmp_path / "collections"
    export_dir = tmp_path / "exports"
    return run_script(
        "export_tool.py",
        *args,
        "--config", str(config_path),
        "--export-dir", str(export_dir),
        "--collections-root", str(collections_root),
        "--profile-root", str(tmp_path / "profile-state"),
        "--uid", str(uid),
        "--profile-id", record.profile_id,
        "--output", "json",
        cwd=tmp_path,
    )


def make_photo(workspace, stored_name, date="2023:05:17 10:30:45", color="red"):
    target = workspace / "photos" / stored_name
    target.parent.mkdir(parents=True, exist_ok=True)
    make_jpeg(target, date, color)
    return target


def parse_json_output(result):
    return json.loads(result.stdout)


def test_explicit_ids_produce_archive(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    make_photo(tmp_path, "b.jpg", color="blue")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(7, "a.jpg", "2024-01-01", None), (8, "b.jpg", "2024-01-02", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "7", "--id", "8")
    assert result.returncode == 0
    payload = parse_json_output(result)
    assert payload["ok"] is True
    data = payload["data"]
    assert data["status"] == "completed"
    assert data["entries_count"] == 2
    assert data["failed_count"] == 0
    assert data["failed"] == []
    archive_path = Path(data["archive_path"])
    assert archive_path.is_absolute()
    assert archive_path.parent == tmp_path / "exports"
    with zipfile.ZipFile(archive_path) as archive:
        assert sorted(archive.namelist()) == ["a.jpg", "b.jpg"]


def test_collection_id_expands_to_members(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    make_photo(tmp_path, "b.jpg", color="blue")
    make_photo(tmp_path, "c.jpg", color="green")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [
        (2, "a.jpg", "2024-01-01", None),
        (5, "b.jpg", "2024-01-02", None),
        (9, "c.jpg", "2024-01-03", None),
    ])
    config_path = write_config(tmp_path, db_path)
    collections_root = tmp_path / "collections"
    collection_path = collections_root / "1000" / f"{record.profile_id}.json"
    write_collection_file(collection_path, {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": record.profile_id,
        "collections": [{"id": "favorites", "name": "Favorites", "image_ids": [2, 5]}],
    })
    before_bytes = collection_path.read_bytes()

    result = run_export_json(tmp_path, record, config_path, "--collection-id", "favorites")
    assert result.returncode == 0
    data = parse_json_output(result)["data"]
    assert data["entries_count"] == 2
    assert data["failed_count"] == 0
    with zipfile.ZipFile(data["archive_path"]) as archive:
        assert sorted(archive.namelist()) == ["a.jpg", "b.jpg"]
    assert collection_path.read_bytes() == before_bytes


def test_collection_id_with_id_subset(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    make_photo(tmp_path, "b.jpg", color="blue")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None), (5, "b.jpg", "2024-01-02", None)])
    config_path = write_config(tmp_path, db_path)
    collections_root = tmp_path / "collections"
    write_collection_file(collections_root / "1000" / f"{record.profile_id}.json", {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": record.profile_id,
        "collections": [{"id": "favorites", "name": "Favorites", "image_ids": [2, 5]}],
    })

    result = run_export_json(tmp_path, record, config_path, "--collection-id", "favorites", "--id", "5")
    assert result.returncode == 0
    data = parse_json_output(result)["data"]
    assert data["entries_count"] == 1
    with zipfile.ZipFile(data["archive_path"]) as archive:
        assert archive.namelist() == ["b.jpg"]


def test_collection_id_with_non_member_id_rejected(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    make_photo(tmp_path, "b.jpg", color="blue")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None), (5, "b.jpg", "2024-01-02", None)])
    config_path = write_config(tmp_path, db_path)
    collections_root = tmp_path / "collections"
    write_collection_file(collections_root / "1000" / f"{record.profile_id}.json", {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": record.profile_id,
        "collections": [{"id": "favorites", "name": "Favorites", "image_ids": [2]}],
    })

    result = run_export_json(tmp_path, record, config_path, "--collection-id", "favorites", "--id", "5")
    assert result.returncode == 2
    assert parse_json_output(result)["error"]["code"] == "INVALID_ARGUMENTS"


def test_partial_failure_captures_missing_images(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2", "--id", "99")
    assert result.returncode == 3
    data = parse_json_output(result)["data"]
    assert data["entries_count"] == 1
    assert data["failed_count"] == 1
    assert data["failed"] == [{"id": 99, "error": "IMAGE_NOT_FOUND",
                                "message": "The requested image was not found."}]
    assert Path(data["archive_path"]).is_absolute()


def test_missing_file_is_reported_per_image(tmp_path):
    profile_root, record = create_registry(tmp_path)
    # Register a path that does not exist on disk
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "absent.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2")
    assert result.returncode == 4
    payload = parse_json_output(result)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "EXPORT_EMPTY"
    assert not list(tmp_path.rglob("*.zip"))


def test_empty_collection_fails_without_archive(tmp_path):
    profile_root, record = create_registry(tmp_path)
    config_path = write_config(tmp_path, tmp_path / "catalog.db")
    create_database(tmp_path / "catalog.db", [])
    collections_root = tmp_path / "collections"
    write_collection_file(collections_root / "1000" / f"{record.profile_id}.json", {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": record.profile_id,
        "collections": [{"id": "empty", "name": "Empty", "image_ids": []}],
    })

    result = run_export_json(tmp_path, record, config_path, "--collection-id", "empty")
    assert result.returncode == 4
    assert parse_json_output(result)["error"]["code"] == "EXPORT_EMPTY"


def test_collection_id_requires_uid_and_profile_id(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    collections_root = tmp_path / "collections"
    result = run_script(
        "export_tool.py",
        "--collection-id", "favorites",
        "--config", str(config_path),
        "--export-dir", str(tmp_path / "exports"),
        "--collections-root", str(collections_root),
        "--profile-root", str(tmp_path / "profile-state"),
        "--output", "json",
        cwd=tmp_path,
    )
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "INVALID_ARGUMENTS"


def test_unauthorized_uid_is_refused(tmp_path):
    profile_root, record = create_registry(tmp_path, allowed_uids=(1000,), owner_uid=1000)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)
    collections_root = tmp_path / "collections"
    write_collection_file(collections_root / "2000" / f"{record.profile_id}.json", {
        "schema_version": 1,
        "uid": 2000,
        "profile_id": record.profile_id,
        "collections": [{"id": "favorites", "name": "Favorites", "image_ids": [2]}],
    })

    # uid 2000 passes uid/profile flag check but is not allowed by the registry
    result = run_export_json(tmp_path, record, config_path, "--collection-id", "favorites", uid=2000)
    assert result.returncode == 2
    payload = parse_json_output(result)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "COLLECTIONS_UNAUTHORIZED"


def test_archive_entries_are_relative_posix_paths(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "nested/photo.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "nested/photo.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2")
    assert result.returncode == 0
    data = parse_json_output(result)["data"]
    with zipfile.ZipFile(data["archive_path"]) as archive:
        assert archive.namelist() == ["nested/photo.jpg"]


def test_text_mode_prints_archive_summary(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_script(
        "export_tool.py",
        "--id", "2",
        "--config", str(config_path),
        "--export-dir", str(tmp_path / "exports"),
        "--output", "text",
        cwd=tmp_path,
    )
    assert result.returncode == 0
    assert "Archive created:" in result.stdout


def test_traversal_stored_path_is_rejected(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "../escape.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2")
    assert result.returncode == 4
    payload = parse_json_output(result)
    assert payload["error"]["code"] == "EXPORT_EMPTY"


def test_absolute_stored_path_is_rejected(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "/etc/passwd", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2")
    assert result.returncode == 4


def test_symlink_escape_is_rejected(tmp_path):
    profile_root, record = create_registry(tmp_path)
    photos = tmp_path / "photos"
    photos.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    (photos / "link.jpg").symlink_to(outside)
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "link.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2")
    assert result.returncode == 4
    payload = parse_json_output(result)
    assert payload["error"]["code"] == "EXPORT_EMPTY"


def test_symlink_escape_is_reported_per_image_with_mixed_batch(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    photos = tmp_path / "photos"
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    (photos / "link.jpg").symlink_to(outside)
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [
        (2, "a.jpg", "2024-01-01", None),
        (3, "link.jpg", "2024-01-02", None),
    ])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2", "--id", "3")
    assert result.returncode == 3
    data = parse_json_output(result)["data"]
    assert data["entries_count"] == 1
    assert data["failed"][0]["id"] == 3
    assert data["failed"][0]["error"] == "IMAGE_PATH_SYMLINK"


def test_traversal_is_reported_per_image_with_mixed_batch(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [
        (2, "a.jpg", "2024-01-01", None),
        (3, "../escape.jpg", "2024-01-02", None),
    ])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2", "--id", "3")
    assert result.returncode == 3
    data = parse_json_output(result)["data"]
    assert data["entries_count"] == 1
    assert data["failed"][0]["error"] == "IMAGE_PATH_TRAVERSAL"


def test_directory_entry_is_rejected(tmp_path):
    profile_root, record = create_registry(tmp_path)
    photos = tmp_path / "photos"
    photos.mkdir()
    (photos / "subdir").mkdir()
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "subdir", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2")
    assert result.returncode == 4


def test_partial_archive_is_not_left_behind_on_unsafe_entry(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [
        (2, "a.jpg", "2024-01-01", None),
        (3, "../escape.jpg", "2024-01-02", None),
    ])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2", "--id", "3")
    assert result.returncode == 3
    exports = tmp_path / "exports"
    # The valid entry archive exists; no partial temp file is left behind.
    assert exports.exists()
    assert list(exports.glob(".tmp-*")) == []


def _create_duplicate_path_database(db_path, rows):
    """Create a fresh database whose images table allows duplicate paths."""
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute(
            "CREATE TABLE images (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "md5_hash TEXT, image_hash TEXT, path TEXT, creation_date TEXT, tags TEXT)"
        )
        connection.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)")
        connection.execute(
            "INSERT INTO metadata (key, value) VALUES (?, ?)", (KEY_DB_VERSION, CURRENT_VERSION)
        )
        connection.executemany(
            "INSERT INTO images (id, path, creation_date, tags) VALUES (?, ?, ?, ?)", rows
        )


def test_duplicate_names_get_deterministic_suffix(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    _create_duplicate_path_database(db_path, [(2, "a.jpg", "2024-01-01", None), (3, "a.jpg", "2024-01-02", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2", "--id", "3")
    assert result.returncode == 0
    data = parse_json_output(result)["data"]
    assert data["entries_count"] == 2
    with zipfile.ZipFile(data["archive_path"]) as archive:
        assert sorted(archive.namelist()) == ["a.jpg", "a_2.jpg"]


def test_size_limit_fails_before_building_archive(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2", "--max-size-bytes", "10")
    assert result.returncode == 4
    payload = parse_json_output(result)
    assert payload["error"]["code"] == "EXPORT_SIZE_LIMIT"
    assert not list((tmp_path / "exports").rglob("*.zip")) if (tmp_path / "exports").exists() else True


def test_archive_name_is_deterministic_and_never_overwrites(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    first = run_export_json(tmp_path, record, config_path, "--id", "2")
    assert first.returncode == 0
    first_path = Path(parse_json_output(first)["data"]["archive_path"])
    assert first_path.name.endswith(".zip")
    assert first_path.name.startswith(f"{record.profile_id}-subset-")
    assert "Z" in first_path.name

    second = run_export_json(tmp_path, record, config_path, "--id", "2")
    assert second.returncode == 0
    second_path = Path(parse_json_output(second)["data"]["archive_path"])
    assert second_path != first_path
    assert first_path.exists()
