"""Tests for the batch mode of set_tags.py (P4-T05)."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from conftest import run_script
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


def write_collection_file(path, document, mode=0o600, dir_mode=0o700):
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, dir_mode)
    path.write_text(document if isinstance(document, str) else json.dumps(document), encoding="utf-8")
    os.chmod(path, mode)


def run_set_tags_json(tmp_path, record, config_path, *args, uid=1000):
    collections_root = tmp_path / "collections"
    return run_script(
        "set_tags.py",
        *args,
        "--config",
        str(config_path),
        "--collections-root",
        str(collections_root),
        "--profile-root",
        str(tmp_path / "profile-state"),
        "--uid",
        str(uid),
        "--profile-id",
        record.profile_id,
        "--output",
        "json",
        cwd=tmp_path,
    )


def parse_json_output(result):
    return json.loads(result.stdout)


def test_single_id_legacy_envelope_is_preserved(tmp_path):
    profile_root, record = create_registry(tmp_path)
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(7, "private/a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_set_tags_json(tmp_path, record, config_path, "--id", "7", "--tags", "family")
    assert result.returncode == 0
    assert parse_json_output(result)["data"] == {"updated": True}


def test_batch_updates_all_present_images(tmp_path):
    profile_root, record = create_registry(tmp_path)
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(1, "a.jpg", "2024-01-01", None), (2, "b.jpg", "2024-01-02", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_set_tags_json(tmp_path, record, config_path, "--id", "1", "--id", "2", "--tags", "family")
    assert result.returncode == 0
    payload = parse_json_output(result)
    assert payload["ok"] is True
    assert payload["data"] == {
        "updated": [1, 2],
        "failed": [],
        "updated_count": 2,
        "failed_count": 0,
    }


def test_batch_captures_per_image_failures(tmp_path):
    profile_root, record = create_registry(tmp_path)
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(1, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_set_tags_json(tmp_path, record, config_path, "--id", "1", "--id", "99", "--tags", "family")
    assert result.returncode == 3
    payload = parse_json_output(result)
    assert payload["ok"] is True
    assert payload["data"]["updated"] == [1]
    assert payload["data"]["updated_count"] == 1
    assert payload["data"]["failed_count"] == 1
    assert payload["data"]["failed"] == [{"id": 99, "error": "IMAGE_NOT_FOUND",
                                          "message": "The requested image was not found."}]


def test_collection_id_expands_to_members_and_leaves_file_unchanged(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"
    document = {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": record.profile_id,
        "collections": [{"id": "favorites", "name": "Favorites", "image_ids": [2, 5]}],
    }
    write_collection_file(file_path, document)
    before_bytes = file_path.read_bytes()

    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None), (5, "b.jpg", "2024-01-02", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_set_tags_json(
        tmp_path, record, config_path, "--collection-id", "favorites", "--tags", "family"
    )
    assert result.returncode == 0
    payload = parse_json_output(result)
    assert payload["data"]["updated"] == [2, 5]
    assert payload["data"]["failed"] == []
    assert file_path.read_bytes() == before_bytes


def test_collection_id_and_id_are_mutually_exclusive(tmp_path):
    profile_root, record = create_registry(tmp_path)
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(1, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_set_tags_json(
        tmp_path, record, config_path, "--id", "1", "--collection-id", "favorites", "--tags", "family"
    )
    assert result.returncode == 2
    assert parse_json_output(result)["error"]["code"] == "INVALID_ARGUMENTS"


def test_collection_id_requires_uid_and_profile_id(tmp_path):
    profile_root, record = create_registry(tmp_path)
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(1, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    collections_root = tmp_path / "collections"
    result = run_script(
        "set_tags.py",
        "--collection-id", "favorites",
        "--tags", "family",
        "--config", str(config_path),
        "--collections-root", str(collections_root),
        "--profile-root", str(tmp_path / "profile-state"),
        "--output", "json",
        cwd=tmp_path,
    )
    assert result.returncode == 2
    assert parse_json_output(result)["error"]["code"] == "INVALID_ARGUMENTS"


def test_collection_id_unauthorized_uid_fails_closed(tmp_path):
    profile_root, record = create_registry(tmp_path, allowed_uids=(1000,))
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"
    write_collection_file(file_path, {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": record.profile_id,
        "collections": [{"id": "favorites", "name": "Favorites", "image_ids": [2]}],
    })
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_set_tags_json(
        tmp_path, record, config_path, "--collection-id", "favorites", "--tags", "family", uid=2000
    )
    assert result.returncode == 2
    assert parse_json_output(result)["error"]["code"] == "COLLECTIONS_UNAUTHORIZED"


def test_collection_id_missing_collection_fails_closed(tmp_path):
    profile_root, record = create_registry(tmp_path)
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_set_tags_json(
        tmp_path, record, config_path, "--collection-id", "absent", "--tags", "family"
    )
    assert result.returncode == 4
    assert parse_json_output(result)["error"]["code"] == "COLLECTIONS_NOT_FOUND"


def test_missing_config_fails_closed(tmp_path):
    profile_root, record = create_registry(tmp_path)

    result = run_set_tags_json(tmp_path, record, tmp_path / "absent.json", "--id", "1", "--tags", "family")
    assert result.returncode == 2
    assert parse_json_output(result)["error"]["code"] == "CONFIG_NOT_FOUND"


def test_text_mode_batch_output(tmp_path):
    profile_root, record = create_registry(tmp_path)
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(1, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_script(
        "set_tags.py",
        "--id", "1",
        "--id", "99",
        "--tags", "family",
        "--config", str(config_path),
        "--collections-root", str(tmp_path / "collections"),
        "--profile-root", str(tmp_path / "profile-state"),
        "--uid", "1000",
        "--profile-id", record.profile_id,
        cwd=tmp_path,
    )
    assert result.returncode == 3
    assert "Updated 1 image(s): 1" in result.stdout
    assert "Failed 99: The requested image was not found." in result.stdout


def test_collection_id_ignores_unknown_members_in_batch_failures(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"
    write_collection_file(file_path, {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": record.profile_id,
        "collections": [{"id": "favorites", "name": "Favorites", "image_ids": [2, 5]}],
    })
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_set_tags_json(
        tmp_path, record, config_path, "--collection-id", "favorites", "--tags", "family"
    )
    assert result.returncode == 3
    payload = parse_json_output(result)
    assert payload["data"]["updated"] == [2]
    assert payload["data"]["failed"] == [{"id": 5, "error": "IMAGE_NOT_FOUND",
                                           "message": "The requested image was not found."}]
