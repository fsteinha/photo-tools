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
