"""Tests for the per-user, per-profile collections storage tool."""

import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import run_script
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


def write_collection_file(path, document, mode=0o600, dir_mode=0o700):
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, dir_mode)
    path.write_text(
        document if isinstance(document, str) else json.dumps(document),
        encoding="utf-8",
    )
    os.chmod(path, mode)


def valid_document(profile_id, uid=1000):
    return {
        "schema_version": 1,
        "uid": uid,
        "profile_id": profile_id,
        "collections": [
            {"id": "favorites", "name": "Favorites", "image_ids": [2, 5]},
            {"id": "trip", "name": "Trip", "image_ids": []},
        ],
    }


def collection_args(tmp_path, profile_root, record, uid=1000, extra=()):
    collections_root = tmp_path / "collections"
    return (
        "--collections-root",
        str(collections_root),
        "--profile-root",
        str(profile_root),
        "--uid",
        str(uid),
        "--profile-id",
        record.profile_id,
        *extra,
    )


def run_list_json(tmp_path, profile_root, record, uid=1000, *extra_args):
    args = collection_args(tmp_path, profile_root, record, uid, extra_args)
    return run_script(
        "collections_tool.py",
        "list",
        *args,
        "--output",
        "json",
        cwd=tmp_path,
    )


def parse_json_output(result):
    return json.loads(result.stdout)


def test_list_collections_reads_valid_file_in_json_and_text(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"
    write_collection_file(file_path, valid_document(record.profile_id))

    json_result = run_list_json(tmp_path, profile_root, record)
    assert json_result.returncode == 0
    payload = parse_json_output(json_result)
    assert payload["schema_version"] == 1
    assert payload["ok"] is True
    assert payload["data"]["collection_count"] == 2
    assert payload["data"]["collections"] == [
        {"id": "favorites", "name": "Favorites", "image_count": 2},
        {"id": "trip", "name": "Trip", "image_count": 0},
    ]
    # Stable ordering and no raw image IDs or filesystem paths in the payload.
    assert "image_ids" not in json.dumps(payload["data"])
    assert str(collections_root) not in json.dumps(payload["data"])

    text_result = run_script(
        "collections_tool.py",
        "list",
        *collection_args(tmp_path, profile_root, record),
        cwd=tmp_path,
    )
    assert text_result.returncode == 0
    assert "Favorites" in text_result.stdout
    assert "Trip" in text_result.stdout


def test_missing_file_returns_empty_result_without_creating_anything(tmp_path):
    profile_root, record = create_registry(tmp_path)

    result = run_list_json(tmp_path, profile_root, record)

    assert result.returncode == 0
    assert parse_json_output(result)["data"] == {
        "collection_count": 0,
        "collections": [],
    }
    collections_root = tmp_path / "collections"
    assert not collections_root.exists()


def test_unauthorized_uid_and_unknown_profile_fail_closed(tmp_path):
    profile_root, record = create_registry(tmp_path, allowed_uids=(1000,))

    unauthorized = run_list_json(tmp_path, profile_root, record, uid=2000)
    assert unauthorized.returncode == 2
    assert parse_json_output(unauthorized)["error"]["code"] == "COLLECTIONS_UNAUTHORIZED"

    # Unknown profile bypasses the registry allowlist entirely.
    unknown_result = run_script(
        "collections_tool.py",
        "list",
        "--collections-root",
        str(tmp_path / "collections"),
        "--profile-root",
        str(profile_root),
        "--uid",
        "1000",
        "--profile-id",
        "not-a-profile-id",
        "--output",
        "json",
        cwd=tmp_path,
    )
    assert unknown_result.returncode == 2
    assert parse_json_output(unknown_result)["error"]["code"] == "INVALID_ARGUMENTS"


def test_missing_registry_or_directory_fails_closed(tmp_path):
    _, record = create_registry(tmp_path)
    missing_root = tmp_path / "absent-profile-root"

    absent_dir = run_script(
        "collections_tool.py",
        "list",
        "--collections-root",
        str(tmp_path / "collections"),
        "--profile-root",
        str(missing_root),
        "--uid",
        "1000",
        "--profile-id",
        record.profile_id,
        "--output",
        "json",
        cwd=tmp_path,
    )
    assert absent_dir.returncode == 4
    assert parse_json_output(absent_dir)["error"]["code"] == "COLLECTIONS_UNAVAILABLE"

    empty_root = tmp_path / "empty-profile-root"
    empty_root.mkdir()
    empty_registry = run_script(
        "collections_tool.py",
        "list",
        "--collections-root",
        str(tmp_path / "collections"),
        "--profile-root",
        str(empty_root),
        "--uid",
        "1000",
        "--profile-id",
        record.profile_id,
        "--output",
        "json",
        cwd=tmp_path,
    )
    assert empty_registry.returncode == 4
    assert parse_json_output(empty_registry)["error"]["code"] == "COLLECTIONS_UNAVAILABLE"


def test_malformed_json_and_duplicate_keys_are_rejected(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"

    write_collection_file(file_path, "{")
    broken = run_list_json(tmp_path, profile_root, record)
    assert broken.returncode == 4
    assert parse_json_output(broken)["error"]["code"] == "COLLECTIONS_FILE_INVALID"

    write_collection_file(
        file_path,
        '{"schema_version":1,"schema_version":1,"uid":1000,"profile_id":"%s","collections":[]}'
        % record.profile_id,
    )
    duplicated = run_list_json(tmp_path, profile_root, record)
    assert duplicated.returncode == 4
    assert parse_json_output(duplicated)["error"]["code"] == "COLLECTIONS_FILE_INVALID"


def test_uid_and_profile_id_mismatch_are_rejected(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"

    write_collection_file(
        file_path,
        valid_document(record.profile_id, uid=1001),
    )
    uid_mismatch = run_list_json(tmp_path, profile_root, record)
    assert uid_mismatch.returncode == 4
    assert parse_json_output(uid_mismatch)["error"]["code"] == "COLLECTIONS_FILE_INVALID"

    write_collection_file(
        file_path,
        valid_document("other-profile-id", uid=1000),
    )
    profile_mismatch = run_list_json(tmp_path, profile_root, record)
    assert profile_mismatch.returncode == 4
    assert parse_json_output(profile_mismatch)["error"]["code"] == "COLLECTIONS_FILE_INVALID"


def test_extra_and_missing_fields_are_rejected(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"

    document = valid_document(record.profile_id)
    document["extra"] = 42
    write_collection_file(file_path, document)
    extra = run_list_json(tmp_path, profile_root, record)
    assert extra.returncode == 4
    assert parse_json_output(extra)["error"]["code"] == "COLLECTIONS_FILE_INVALID"

    document = valid_document(record.profile_id)
    del document["collections"]
    write_collection_file(file_path, document)
    missing = run_list_json(tmp_path, profile_root, record)
    assert missing.returncode == 4

    document = valid_document(record.profile_id)
    document["collections"][0]["extra"] = True
    write_collection_file(file_path, document)
    nested_extra = run_list_json(tmp_path, profile_root, record)
    assert nested_extra.returncode == 4


def test_image_id_validation_rejects_nonpositive_and_unsorted(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"

    for bad_ids in ([0], [-1], ["2"], [True], [2, 1], [2, 2], [3, 1, 2]):
        document = valid_document(record.profile_id)
        document["collections"] = [
            {"id": "bad", "name": "Bad", "image_ids": bad_ids},
        ]
        write_collection_file(file_path, document)
        result = run_list_json(tmp_path, profile_root, record)
        assert result.returncode == 4, bad_ids
        assert parse_json_output(result)["error"]["code"] == "COLLECTIONS_FILE_INVALID"


def test_duplicate_collection_ids_are_rejected(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"

    document = valid_document(record.profile_id)
    document["collections"].append(
        {"id": "favorites", "name": "Duplicate", "image_ids": [7]},
    )
    write_collection_file(file_path, document)

    result = run_list_json(tmp_path, profile_root, record)
    assert result.returncode == 4
    assert parse_json_output(result)["error"]["code"] == "COLLECTIONS_FILE_INVALID"


def test_oversized_or_empty_names_and_ids_are_rejected(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"

    for bad_id, bad_name in (
        ("", "Name"),
        ("id", "   "),
        ("x" * 129, "Name"),
        ("id", "x" * 201),
    ):
        document = valid_document(record.profile_id)
        document["collections"] = [
            {"id": bad_id, "name": bad_name, "image_ids": []},
        ]
        write_collection_file(file_path, document)
        result = run_list_json(tmp_path, profile_root, record)
        assert result.returncode == 4


def test_symlink_file_is_rejected(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"
    file_path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(file_path.parent, 0o700)

    outside = tmp_path / "outside.json"
    outside.write_text(
        json.dumps(valid_document(record.profile_id)), encoding="utf-8"
    )
    file_path.symlink_to(outside)

    result = run_list_json(tmp_path, profile_root, record)
    assert result.returncode == 4
    assert parse_json_output(result)["error"]["code"] == "COLLECTIONS_FILE_INVALID"


def test_permissive_permissions_are_rejected(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"

    write_collection_file(file_path, valid_document(record.profile_id), mode=0o644)
    result = run_list_json(tmp_path, profile_root, record)
    assert result.returncode == 4
    assert parse_json_output(result)["error"]["code"] == "COLLECTIONS_FILE_INVALID"


def test_symlink_directory_escaping_root_is_rejected(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    collections_root.mkdir()
    os.chmod(collections_root, 0o700)

    real_dir = tmp_path / "real-uid-dir"
    real_dir.mkdir()
    os.chmod(real_dir, 0o700)
    (collections_root / "1000").symlink_to(real_dir)

    file_path = real_dir / f"{record.profile_id}.json"
    write_collection_file(file_path, valid_document(record.profile_id))

    result = run_list_json(tmp_path, profile_root, record)
    assert result.returncode == 4
    assert parse_json_output(result)["error"]["code"] in (
        "COLLECTIONS_FILE_INVALID",
        "COLLECTIONS_UNAVAILABLE",
    )


def test_unsupported_schema_version_is_rejected(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"

    document = valid_document(record.profile_id)
    document["schema_version"] = 99
    write_collection_file(file_path, document)

    result = run_list_json(tmp_path, profile_root, record)
    assert result.returncode == 4
    assert parse_json_output(result)["error"]["code"] == "COLLECTIONS_FILE_INVALID"


def test_store_rejects_non_absolute_root_and_non_integer_uid():
    from websrv.collections import CollectionsStore

    with pytest.raises(Exception) as exc_info:
        CollectionsStore(
            Path("relative/collections"),
            Path("/tmp"),
            "00000000-0000-4000-8000-000000000000",
            1000,
        )
    assert getattr(exc_info.value, "code", None) == "COLLECTIONS_UNAVAILABLE"

    with pytest.raises(Exception) as exc_info:
        CollectionsStore(
            Path("/var/lib/photo-tools/collections"),
            Path("/tmp"),
            "profile-id",
            "1000",
        )
    assert getattr(exc_info.value, "code", None) == "COLLECTIONS_FILE_INVALID"


def run_mutation_json(tmp_path, profile_root, record, command, *extra_args, uid=1000):
    args = collection_args(tmp_path, profile_root, record, uid)
    return run_script(
        "collections_tool.py",
        command,
        *args,
        *extra_args,
        "--output",
        "json",
        cwd=tmp_path,
    )


def test_create_then_list_and_rename_and_delete(tmp_path):
    profile_root, record = create_registry(tmp_path)

    created = run_mutation_json(tmp_path, profile_root, record, "create", "--name", "Favorites")
    assert created.returncode == 0
    created_payload = parse_json_output(created)
    new_id = created_payload["data"]["collection"]["id"]
    assert created_payload["data"]["collection"]["name"] == "Favorites"
    assert created_payload["data"]["collection"]["image_count"] == 0

    listed = run_list_json(tmp_path, profile_root, record)
    assert parse_json_output(listed)["data"]["collection_count"] == 1

    renamed = run_mutation_json(
        tmp_path, profile_root, record, "rename", "--id", new_id, "--name", "Renamed"
    )
    assert renamed.returncode == 0
    assert parse_json_output(renamed)["data"]["collection"]["name"] == "Renamed"

    deleted = run_mutation_json(tmp_path, profile_root, record, "delete", "--id", new_id)
    assert deleted.returncode == 0
    assert parse_json_output(deleted)["data"]["collection"]["id"] == new_id
    assert parse_json_output(run_list_json(tmp_path, profile_root, record))["data"] == {
        "collection_count": 0,
        "collections": [],
    }


def test_create_rejects_empty_or_oversized_name(tmp_path):
    profile_root, record = create_registry(tmp_path)

    empty = run_mutation_json(tmp_path, profile_root, record, "create", "--name", "   ")
    assert empty.returncode == 2
    assert parse_json_output(empty)["error"]["code"] == "INVALID_ARGUMENTS"

    long_name = run_mutation_json(
        tmp_path, profile_root, record, "create", "--name", "x" * 201
    )
    assert long_name.returncode == 2


def test_rename_missing_collection_fails_closed(tmp_path):
    profile_root, record = create_registry(tmp_path)

    result = run_mutation_json(
        tmp_path, profile_root, record, "rename", "--id", "no-such-id", "--name", "X"
    )
    assert result.returncode == 4
    assert parse_json_output(result)["error"]["code"] == "COLLECTIONS_NOT_FOUND"


def test_delete_missing_collection_fails_closed(tmp_path):
    profile_root, record = create_registry(tmp_path)

    result = run_mutation_json(tmp_path, profile_root, record, "delete", "--id", "no-such-id")
    assert result.returncode == 4
    assert parse_json_output(result)["error"]["code"] == "COLLECTIONS_NOT_FOUND"


def test_add_and_remove_members_with_dedupe_and_ascending_sort(tmp_path):
    profile_root, record = create_registry(tmp_path)
    created = run_mutation_json(tmp_path, profile_root, record, "create", "--name", "Trip")
    new_id = parse_json_output(created)["data"]["collection"]["id"]

    added = run_mutation_json(
        tmp_path, profile_root, record, "add-members",
        "--id", new_id,
        "--image-id", "5",
        "--image-id", "2",
        "--image-id", "4",
    )
    assert added.returncode == 0
    assert parse_json_output(added)["data"]["collection"]["image_count"] == 3

    # Adding a repeated ID is a deduplication, not an error.
    added_again = run_mutation_json(
        tmp_path, profile_root, record, "add-members",
        "--id", new_id,
        "--image-id", "2",
        "--image-id", "7",
    )
    assert added_again.returncode == 0
    payload = parse_json_output(added_again)["data"]["collection"]
    assert payload["image_count"] == 4

    # Verify ascending + persisted order.
    file_path = tmp_path / "collections" / "1000" / f"{record.profile_id}.json"
    document = json.loads(file_path.read_text())
    images = document["collections"][0]["image_ids"]
    assert images == sorted(set(images))

    removed = run_mutation_json(
        tmp_path, profile_root, record, "remove-members",
        "--id", new_id,
        "--image-id", "2",
        "--image-id", "7",
        "--image-id", "999",
    )
    assert removed.returncode == 0
    assert parse_json_output(removed)["data"]["collection"]["image_count"] == 2

    document = json.loads(file_path.read_text())
    images = document["collections"][0]["image_ids"]
    assert images == [4, 5]


def test_add_members_rejects_nonpositive_and_missing_collection(tmp_path):
    profile_root, record = create_registry(tmp_path)
    created = run_mutation_json(tmp_path, profile_root, record, "create", "--name", "Trip")
    new_id = parse_json_output(created)["data"]["collection"]["id"]

    # CLI rejects non-positive IDs before reaching the store.
    bad = run_mutation_json(
        tmp_path, profile_root, record, "add-members",
        "--id", new_id,
        "--image-id", "0",
    )
    assert bad.returncode == 2

    missing = run_mutation_json(
        tmp_path, profile_root, record, "add-members",
        "--id", "no-such-id",
        "--image-id", "1",
    )
    assert missing.returncode == 4
    assert parse_json_output(missing)["error"]["code"] == "COLLECTIONS_NOT_FOUND"


def test_mutations_fail_closed_on_malformed_file_without_overwriting(tmp_path):
    profile_root, record = create_registry(tmp_path)
    file_path = tmp_path / "collections" / "1000" / f"{record.profile_id}.json"
    write_collection_file(file_path, "{")
    before = file_path.read_text()

    result = run_mutation_json(tmp_path, profile_root, record, "create", "--name", "X")
    assert result.returncode == 4
    assert parse_json_output(result)["error"]["code"] == "COLLECTIONS_FILE_INVALID"
    assert file_path.read_text() == before


def test_read_does_not_create_files_on_mutation_free_paths(tmp_path):
    profile_root, record = create_registry(tmp_path)

    listed = run_list_json(tmp_path, profile_root, record)
    assert listed.returncode == 0
    assert not (tmp_path / "collections").exists()


def test_unauthorized_mutation_fails_closed(tmp_path):
    profile_root, record = create_registry(tmp_path, allowed_uids=(1000,))

    result = run_mutation_json(
        tmp_path, profile_root, record, "create", "--name", "Favorites", uid=2000
    )
    assert result.returncode == 2
    assert parse_json_output(result)["error"]["code"] == "COLLECTIONS_UNAUTHORIZED"


def test_mutation_creates_lock_file_with_restrictive_permissions(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    lock_path = collections_root / "1000" / f"{record.profile_id}.json.lock"

    result = run_mutation_json(tmp_path, profile_root, record, "create", "--name", "Favorites")
    assert result.returncode == 0
    assert lock_path.exists()
    mode = stat.S_IMODE(lock_path.stat().st_mode)
    assert mode & 0o077 == 0


def test_successful_mutation_leaves_no_temp_files(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"

    result = run_mutation_json(tmp_path, profile_root, record, "create", "--name", "Favorites")
    assert result.returncode == 0
    leftover = [p for p in (collections_root / "1000").iterdir() if p.name.endswith(".tmp")]
    assert leftover == []


def test_failed_mutation_leaves_no_temp_files_and_preserves_file(tmp_path):
    profile_root, record = create_registry(tmp_path)
    file_path = tmp_path / "collections" / "1000" / f"{record.profile_id}.json"
    write_collection_file(file_path, "{")
    before = file_path.read_bytes()

    result = run_mutation_json(tmp_path, profile_root, record, "create", "--name", "X")
    assert result.returncode == 4
    assert file_path.read_bytes() == before
    leftover = [p for p in file_path.parent.iterdir() if p.name.endswith(".tmp")]
    assert leftover == []


def test_read_only_list_does_not_create_lock_file(tmp_path):
    profile_root, record = create_registry(tmp_path)

    listed = run_list_json(tmp_path, profile_root, record)
    assert listed.returncode == 0
    assert not (tmp_path / "collections" / "1000" / f"{record.profile_id}.json.lock").exists()


def create_database(path, rows=()):
    import sqlite3
    from contextlib import closing
    from lib.version import CURRENT_VERSION, KEY_DB_VERSION
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "CREATE TABLE images (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "md5_hash TEXT, image_hash TEXT, path TEXT UNIQUE, creation_date TEXT, tags TEXT)"
        )
        connection.execute(
            "CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)"
        )
        connection.execute(
            "INSERT INTO metadata (key, value) VALUES (?, ?)",
            (KEY_DB_VERSION, CURRENT_VERSION),
        )
        connection.executemany(
            "INSERT INTO images (id, path, creation_date, tags) VALUES (?, ?, ?, ?)",
            rows,
        )


def write_config(tmp_path, database_path):
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps({
            "db_path": str(database_path),
            "images_path": str(tmp_path / "photos"),
            "image_extensions": [".jpg", ".jpeg", ".png"],
        }),
        encoding="utf-8",
    )
    return config_path


def run_stale_json(tmp_path, profile_root, record, config_path, command, *extra_args, uid=1000):
    args = collection_args(tmp_path, profile_root, record, uid)
    return run_script(
        "collections_tool.py",
        command,
        *args,
        "--config",
        str(config_path),
        *extra_args,
        "--output",
        "json",
        cwd=tmp_path,
    )


def test_stale_reports_exactly_missing_ids(tmp_path):
    profile_root, record = create_registry(tmp_path)
    file_path = tmp_path / "collections" / "1000" / f"{record.profile_id}.json"
    write_collection_file(file_path, {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": record.profile_id,
        "collections": [{"id": "favorites", "name": "Favorites", "image_ids": [2, 5, 7]}],
    })
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "private/a.jpg", "2024-01-01", "family")])
    config_path = write_config(tmp_path, db_path)
    before_bytes = file_path.read_bytes()

    result = run_stale_json(tmp_path, profile_root, record, config_path, "stale", "--id", "favorites")
    assert result.returncode == 0
    payload = parse_json_output(result)
    assert payload["data"]["stale_image_ids"] == [5, 7]
    assert payload["data"]["missing_count"] == 2
    assert payload["data"]["collection"]["image_count"] == 3
    # Read-only: file untouched, no lock/temp files created.
    assert file_path.read_bytes() == before_bytes
    leftover = [p for p in file_path.parent.iterdir() if p.name.endswith(".tmp")]
    assert leftover == []
    assert not (file_path.parent / f"{record.profile_id}.json.lock").exists()


def test_stale_with_no_missing_ids_is_valid_success(tmp_path):
    profile_root, record = create_registry(tmp_path)
    file_path = tmp_path / "collections" / "1000" / f"{record.profile_id}.json"
    write_collection_file(file_path, {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": record.profile_id,
        "collections": [{"id": "favorites", "name": "Favorites", "image_ids": [2]}],
    })
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "private/a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_stale_json(tmp_path, profile_root, record, config_path, "stale", "--id", "favorites")
    assert result.returncode == 0
    assert parse_json_output(result)["data"]["stale_image_ids"] == []


def test_remove_stale_removes_missing_ids_and_keeps_present(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"
    write_collection_file(file_path, {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": record.profile_id,
        "collections": [{"id": "favorites", "name": "Favorites", "image_ids": [2, 5, 7]}],
    })
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "private/a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)
    before_db = db_path.read_bytes()

    result = run_stale_json(tmp_path, profile_root, record, config_path, "remove-stale", "--id", "favorites")
    assert result.returncode == 0
    payload = parse_json_output(result)
    assert payload["data"]["removed_image_ids"] == [5, 7]
    assert payload["data"]["collection"]["image_count"] == 1

    listed = json.loads(file_path.read_text())
    assert listed["collections"][0]["image_ids"] == [2]
    assert db_path.read_bytes() == before_db
    leftover = [p for p in file_path.parent.iterdir() if p.name.endswith(".tmp")]
    assert leftover == []


def test_remove_stale_is_noop_when_nothing_stale(tmp_path):
    profile_root, record = create_registry(tmp_path)
    file_path = tmp_path / "collections" / "1000" / f"{record.profile_id}.json"
    write_collection_file(file_path, {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": record.profile_id,
        "collections": [{"id": "favorites", "name": "Favorites", "image_ids": [2]}],
    })
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "private/a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)
    before = file_path.read_bytes()

    result = run_stale_json(tmp_path, profile_root, record, config_path, "remove-stale", "--id", "favorites")
    assert result.returncode == 0
    assert parse_json_output(result)["data"]["removed_image_ids"] == []
    assert file_path.read_bytes() == before


def test_stale_unauthorized_uid_fails_closed(tmp_path):
    profile_root, record = create_registry(tmp_path, allowed_uids=(1000,))
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "private/a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_stale_json(tmp_path, profile_root, record, config_path, "stale", "--id", "favorites", uid=2000)
    assert result.returncode == 2
    assert parse_json_output(result)["error"]["code"] == "COLLECTIONS_UNAUTHORIZED"


def test_stale_missing_config_fails_closed(tmp_path):
    profile_root, record = create_registry(tmp_path)
    file_path = tmp_path / "collections" / "1000" / f"{record.profile_id}.json"
    write_collection_file(file_path, valid_document(record.profile_id))

    result = run_stale_json(tmp_path, profile_root, record, tmp_path / "absent.json", "stale", "--id", "favorites")
    assert result.returncode == 2
    assert parse_json_output(result)["error"]["code"] == "CONFIG_NOT_FOUND"


# --- P4-T06: isolation, concurrency, regression ---


def _make_second_profile(tmp_path, owner_uid=1001, allowed_uids=(1001,)):
    profile_root = tmp_path / "profile-state"
    registry = ProfileRegistry(profile_root)
    record = registry.register_profile(
        display_name="Other",
        owner_uid=owner_uid,
        allowed_uids=allowed_uids,
        catalog_mount_id="catalogs",
        database_relative_path="other/library.db",
        photo_mount_id="photos",
        photo_root_relative_path="other",
    )
    return record


def test_two_uids_and_two_profiles_stay_isolated(tmp_path):
    profile_root, record = create_registry(tmp_path, allowed_uids=(1000,), owner_uid=1000)
    other = _make_second_profile(tmp_path, owner_uid=1001, allowed_uids=(1001,))

    own = run_list_json(tmp_path, profile_root, record, uid=1000)
    assert own.returncode == 0
    assert parse_json_output(own)["data"]["collection_count"] == 0

    # UID 1001 may not read UID 1000's profile file.
    foreign = run_list_json(tmp_path, profile_root, record, uid=1001)
    assert foreign.returncode == 2
    assert parse_json_output(foreign)["error"]["code"] == "COLLECTIONS_UNAUTHORIZED"

    # UID 1000 may not read UID 1001's profile file.
    foreign2 = run_list_json(tmp_path, profile_root, other, uid=1000)
    assert foreign2.returncode == 2
    assert parse_json_output(foreign2)["error"]["code"] == "COLLECTIONS_UNAUTHORIZED"


def test_same_uid_different_profiles_have_independent_files(tmp_path):
    profile_root, record_a = create_registry(tmp_path, allowed_uids=(1000,), owner_uid=1000)
    # Register a second profile with the same owner UID.
    registry = ProfileRegistry(tmp_path / "profile-state")
    record_b = registry.register_profile(
        display_name="Second",
        owner_uid=1000,
        allowed_uids=(1000,),
        catalog_mount_id="catalogs",
        database_relative_path="second/library.db",
        photo_mount_id="photos",
        photo_root_relative_path="second",
    )

    file_a = tmp_path / "collections" / "1000" / f"{record_a.profile_id}.json"
    file_b = tmp_path / "collections" / "1000" / f"{record_b.profile_id}.json"
    write_collection_file(file_a, {
        "schema_version": 1, "uid": 1000, "profile_id": record_a.profile_id,
        "collections": [{"id": "favorites", "name": "Fav", "image_ids": [1]}],
    })

    listed_b = run_list_json(tmp_path, profile_root, record_b, uid=1000)
    assert listed_b.returncode == 0
    assert parse_json_output(listed_b)["data"]["collection_count"] == 0
    assert not file_b.exists()

    # Mutating profile A never touches profile B's path.
    run_mutation_json(tmp_path, profile_root, record_a, "create", "--name", "Trip")
    assert file_b.exists() is False


def test_add_members_with_duplicate_ids_deduplicates(tmp_path):
    profile_root, record = create_registry(tmp_path)
    created = run_mutation_json(tmp_path, profile_root, record, "create", "--name", "Trip")
    new_id = parse_json_output(created)["data"]["collection"]["id"]

    added = run_mutation_json(
        tmp_path, profile_root, record, "add-members",
        "--id", new_id,
        "--image-id", "5",
        "--image-id", "5",
        "--image-id", "2",
        "--image-id", "5",
    )
    assert added.returncode == 0

    file_path = tmp_path / "collections" / "1000" / f"{record.profile_id}.json"
    images = json.loads(file_path.read_text())["collections"][0]["image_ids"]
    assert images == [2, 5]


def test_delete_leaves_remaining_entries_and_never_recreates(tmp_path):
    profile_root, record = create_registry(tmp_path)
    file_path = tmp_path / "collections" / "1000" / f"{record.profile_id}.json"
    write_collection_file(file_path, {
        "schema_version": 1, "uid": 1000, "profile_id": record.profile_id,
        "collections": [
            {"id": "favorites", "name": "Fav", "image_ids": [1]},
            {"id": "trip", "name": "Trip", "image_ids": []},
        ],
    })

    deleted = run_mutation_json(tmp_path, profile_root, record, "delete", "--id", "favorites")
    assert deleted.returncode == 0
    assert parse_json_output(deleted)["data"]["collection"]["id"] == "favorites"

    document = json.loads(file_path.read_text())
    assert [c["id"] for c in document["collections"]] == ["trip"]

    # Deleting the only remaining collection leaves an empty list, valid file.
    deleted_trip = run_mutation_json(tmp_path, profile_root, record, "delete", "--id", "trip")
    assert deleted_trip.returncode == 0
    document = json.loads(file_path.read_text())
    assert document["collections"] == []


def test_batch_tag_failures_capture_missing_and_report_present(tmp_path):
    profile_root, record = create_registry(tmp_path)
    file_path = tmp_path / "collections" / "1000" / f"{record.profile_id}.json"
    write_collection_file(file_path, {
        "schema_version": 1, "uid": 1000, "profile_id": record.profile_id,
        "collections": [{"id": "favorites", "name": "Fav", "image_ids": [2, 5]}],
    })
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "private/a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)
    before_bytes = file_path.read_bytes()

    result = run_script(
        "set_tags.py",
        "--id", "2",
        "--id", "5",
        "--tags", "family",
        "--config", str(config_path),
        "--collections-root", str(tmp_path / "collections"),
        "--profile-root", str(profile_root),
        "--uid", "1000",
        "--profile-id", record.profile_id,
        "--output", "json",
        cwd=tmp_path,
    )
    assert result.returncode == 3
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["data"]["updated"] == [2]
    assert [f["id"] for f in payload["data"]["failed"]] == [5]
    assert payload["data"]["failed"][0]["error"] == "IMAGE_NOT_FOUND"
    assert payload["data"]["updated_count"] == 1
    assert payload["data"]["failed_count"] == 1
    # Collection file untouched by batch tagging.
    assert file_path.read_bytes() == before_bytes
