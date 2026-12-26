"""Tests for the photo-export job lifecycle (P5-T04)."""

import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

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


def make_photo(workspace, stored_name, date="2023:05:17 10:30:45", color="red"):
    target = workspace / "photos" / stored_name
    target.parent.mkdir(parents=True, exist_ok=True)
    make_jpeg(target, date, color)
    return target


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


def run_defer_json(tmp_path, *args):
    export_dir = tmp_path / "exports"
    return run_script(
        "export_tool.py",
        "--defer",
        "--export-dir", str(export_dir),
        "--output", "json",
        *args,
        cwd=tmp_path,
    )


def run_status_json(tmp_path, job_id):
    export_dir = tmp_path / "exports"
    return run_script(
        "export_tool.py",
        "--status-id", job_id,
        "--export-dir", str(export_dir),
        "--output", "json",
        cwd=tmp_path,
    )


def parse_json_output(result):
    return json.loads(result.stdout)


def test_normal_run_persists_completed_job_record(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2")
    assert result.returncode == 0
    payload = parse_json_output(result)
    data = payload["data"]
    assert data["status"] == "completed"
    job_id = data["job_id"]
    assert re.match(r"^\d{8}T\d{6}Z-[0-9a-f]{8}$", job_id)

    jobs_dir = tmp_path / "exports" / "jobs"
    job_path = jobs_dir / f"{job_id}.json"
    assert job_path.is_file()
    assert (job_path.stat().st_mode & 0o777) == 0o600
    assert (jobs_dir.stat().st_mode & 0o777) == 0o700
    record_data = json.loads(job_path.read_text(encoding="utf-8"))
    assert record_data["status"] == "completed"
    assert record_data["job_id"] == job_id
    assert record_data["archive_path"] == data["archive_path"]

    status = run_status_json(tmp_path, job_id)
    assert status.returncode == 0
    status_payload = parse_json_output(status)
    assert status_payload["data"]["status"] == "completed"
    assert status_payload["data"]["job_id"] == job_id
    assert status_payload["data"]["archive_path"] == data["archive_path"]


def test_defer_records_queued_job_without_work(tmp_path):
    profile_root, record = create_registry(tmp_path)
    result = run_defer_json(tmp_path)
    assert result.returncode == 0
    payload = parse_json_output(result)["data"]
    assert payload["status"] == "queued"
    assert re.match(r"^\d{8}T\d{6}Z-[0-9a-f]{8}$", payload["job_id"])

    jobs_dir = tmp_path / "exports" / "jobs"
    record_path = jobs_dir / f"{payload['job_id']}.json"
    assert record_path.is_file()
    record_data = json.loads(record_path.read_text(encoding="utf-8"))
    assert record_data["status"] == "queued"

    # No archive produced; job status readable.
    assert list((tmp_path / "exports").glob("*.zip")) == []
    status = run_status_json(tmp_path, payload["job_id"])
    assert status.returncode == 0
    assert parse_json_output(status)["data"]["status"] == "queued"


def test_status_id_unknown_job_fails(tmp_path):
    result = run_status_json(tmp_path, "20261226T101500Z-ab12cd34")
    assert result.returncode == 4
    payload = parse_json_output(result)
    assert payload["error"]["code"] == "JOB_NOT_FOUND"


def test_status_id_invalid_format_fails(tmp_path):
    result = run_status_json(tmp_path, "not-a-job-id")
    assert result.returncode == 4
    payload = parse_json_output(result)
    assert payload["error"]["code"] == "JOB_INVALID"


def test_status_id_malformed_record_fails(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "a.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)
    result = run_export_json(tmp_path, record, config_path, "--id", "2")
    assert result.returncode == 0
    job_id = parse_json_output(result)["data"]["job_id"]

    jobs_dir = tmp_path / "exports" / "jobs"
    job_path = jobs_dir / f"{job_id}.json"
    job_path.write_text("not json", encoding="utf-8")

    status = run_status_json(tmp_path, job_id)
    assert status.returncode == 4
    assert parse_json_output(status)["error"]["code"] == "JOB_INVALID"


def test_status_id_and_defer_are_mutually_exclusive(tmp_path):
    result = run_script(
        "export_tool.py",
        "--defer", "--status-id", "20261226T101500Z-ab12cd34",
        "--export-dir", str(tmp_path / "exports"),
        "--output", "json",
        cwd=tmp_path,
    )
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "INVALID_ARGUMENTS"


def test_failed_export_records_failed_job(tmp_path):
    profile_root, record = create_registry(tmp_path)
    make_photo(tmp_path, "a.jpg")
    db_path = tmp_path / "catalog.db"
    create_database(db_path, [(2, "missing.jpg", "2024-01-01", None)])
    config_path = write_config(tmp_path, db_path)

    result = run_export_json(tmp_path, record, config_path, "--id", "2")
    assert result.returncode == 4
    payload = parse_json_output(result)
    assert payload["error"]["code"] == "EXPORT_EMPTY"

    jobs_dir = tmp_path / "exports" / "jobs"
    records = [json.loads(path.read_text(encoding="utf-8")) for path in jobs_dir.glob("*.json")]
    assert len(records) == 1
    assert records[0]["status"] == "failed"
    assert records[0]["error"] == "EXPORT_EMPTY"


def test_defer_ignores_config_and_collection_args(tmp_path):
    result = run_script(
        "export_tool.py",
        "--defer",
        "--export-dir", str(tmp_path / "exports"),
        "--output", "json",
        "--uid", "1000",
        cwd=tmp_path,
    )
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["data"]["status"] == "queued"
