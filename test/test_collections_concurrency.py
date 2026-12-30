"""Concurrency tests for the collections tool (P4-T06).

These exercise the real file locking and atomic-write path across two live
subprocesses on the same collection file.
"""

import json
import os
import threading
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
    path.write_text(document if isinstance(document, str) else json.dumps(document), encoding="utf-8")
    os.chmod(path, mode)


def common_args(tmp_path, profile_root, record, uid=1000):
    return (
        "--collections-root", str(tmp_path / "collections"),
        "--profile-root", str(profile_root),
        "--uid", str(uid),
        "--profile-id", record.profile_id,
    )


def run_add_members(tmp_path, profile_root, record, collection_id, image_ids, uid=1000):
    return run_script(
        "collections_tool.py",
        "add-members",
        *common_args(tmp_path, profile_root, record, uid),
        "--id", collection_id,
        *[item for image_id in image_ids for item in ("--image-id", str(image_id))],
        "--output", "json",
        cwd=tmp_path,
    )


def test_two_threads_interleaved_add_members_produce_consistent_union(tmp_path):
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    file_path = collections_root / "1000" / f"{record.profile_id}.json"
    write_collection_file(file_path, {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": record.profile_id,
        "collections": [{"id": "favorites", "name": "Favorites", "image_ids": []}],
    })

    results = {}
    errors = {}

    def worker(label, image_ids):
        try:
            results[label] = run_add_members(tmp_path, profile_root, record, "favorites", image_ids)
        except Exception as error:  # surfaced on join
            errors[label] = error

    thread_a = threading.Thread(target=worker, args=("a", [2, 5, 8]))
    thread_b = threading.Thread(target=worker, args=("b", [7, 9, 12]))
    thread_a.start()
    thread_b.start()
    thread_a.join()
    thread_b.join()

    assert not errors, f"concurrent workers failed: {errors}"
    assert results["a"].returncode == 0, results["a"].stdout
    assert results["b"].returncode == 0, results["b"].stdout

    document = json.loads(file_path.read_text())
    images = document["collections"][0]["image_ids"]
    assert images == [2, 5, 7, 8, 9, 12], images
    assert len(images) == len(set(images))


def test_stale_lock_file_never_corrupts_canonical_path(tmp_path):
    """A garbage lock file and stray temp files in the directory are not
    confused with the canonical path and do not block or corrupt mutations."""
    profile_root, record = create_registry(tmp_path)
    collections_root = tmp_path / "collections"
    dir_path = collections_root / "1000"
    file_path = dir_path / f"{record.profile_id}.json"
    lock_path = dir_path / f"{record.profile_id}.json.lock"
    write_collection_file(file_path, {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": record.profile_id,
        "collections": [{"id": "favorites", "name": "Favorites", "image_ids": [3]}],
    })
    # Stale/garbage artifacts left in the directory by a crashed writer.
    lock_path.write_bytes(b"garbage-lock-contents")
    (dir_path / ".favorites.json.tmp.abandoned").write_text("partial")
    os.chmod(lock_path, 0o600)

    result = run_add_members(tmp_path, profile_root, record, "favorites", [8, 13])
    assert result.returncode == 0, result.stdout

    document = json.loads(file_path.read_text())
    assert document["collections"][0]["image_ids"] == [3, 8, 13]
    assert not [p for p in dir_path.iterdir() if p.name.endswith(".tmp")]
