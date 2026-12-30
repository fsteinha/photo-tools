"""P8-T04 tests: job persistence, owner-only reads, bounded diagnostics."""

import json
import os
import stat
import sys
import textwrap
import time
import uuid

import pytest

from websrv.app import create_app
from websrv.auth import SESSION_COOKIE
from websrv.csrf import issue_csrf_token
from websrv.jobs import JobRunner
from websrv.profile_registry import ProfileRegistry
from websrv.runner import ToolRunner


def _write_profile(registry_dir, profile_id=None):
    registry_dir.mkdir(parents=True, exist_ok=True)
    registry = ProfileRegistry(registry_dir)
    if profile_id is None:
        profile_id = str(uuid.uuid4())
    registry.config_directory.mkdir(parents=True, exist_ok=True)
    config_path = registry.config_directory / f"{profile_id}.json"
    data = {
        "display_name": "Test Profile",
        "owner_uid": 1000,
        "allowed_uids": [1000],
        "catalog_mount_id": "mount-1",
        "database_relative_path": "test.db",
        "photo_mount_id": "mount-2",
        "photo_root_relative_path": "photos",
        "config_path": str(config_path),
    }
    record_path = registry.registry_path
    tmp = record_path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"schema_version": 1, "profiles": {profile_id: data}}, sort_keys=True), encoding="utf-8")
    os.replace(tmp, record_path)
    os.chmod(record_path, 0o600)
    config_path.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    return profile_id


def _build_app(tmp_path, runner=None):
    profile_id = _write_profile(tmp_path / "registry")
    registry = ProfileRegistry(tmp_path / "registry")
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    (scripts_dir / "add_image.py").write_text(textwrap.dedent('''
        import json
        print(json.dumps({"schema_version": 1, "ok": True, "data": {"stub": True}}))
    '''))
    collections_root = tmp_path / "collections"
    jobs_dir = tmp_path / "jobs"
    export_dir = tmp_path / "exports"
    staging_root = tmp_path / "staging"
    for path in (collections_root, jobs_dir, export_dir, staging_root):
        path.mkdir(parents=True)
    if runner is None:
        runner = ToolRunner(scripts_dir=scripts_dir, python_executable=sys.executable)
    app = create_app(
        {"secret_key": "s" * 32, "secure_cookies": False, "max_content_length": 10 * 1024 * 1024},
        auth={"verifier": lambda username, password: 1000 if username == "alice" and password == "pw" else None},
        routes={
            "profile_registry": registry,
            "runner": runner,
            "collections_root": str(collections_root),
            "profile_root": str(tmp_path / "profiles"),
            "jobs_dir": str(jobs_dir),
            "export_dir": str(export_dir),
            "staging_root": str(staging_root),
        },
    )
    return app, profile_id, jobs_dir


def _login(client, app):
    response = client.post("/login", data={"username": "alice", "password": "pw"}, follow_redirects=False)
    assert response.status_code == 302


def _auth_headers(client, app):
    cookie = client.get_cookie(SESSION_COOKIE)
    return {"X-CSRF-Token": issue_csrf_token(app.config["SECRET_KEY"], cookie.value)}


def test_job_record_persists_owner_profile_and_bounded_diagnostics(tmp_path):
    app, profile_id, jobs_dir = _build_app(tmp_path)
    runner = JobRunner(jobs_dir, app.extensions["runner"], max_concurrent=1)

    class FakeResult:
        ok = True
        error = {"code": "X", "message": "z" * 20000}
        data = {"stub": True}
        duration_ms = 123

    class FakeRunner:
        def run(self, tool, args):
            return FakeResult()

    runner.runner = FakeRunner()
    record = runner.enqueue(owner_uid=1000, profile_id=profile_id, tool="add-image", args=["--config", "x"])
    import threading
    deadline = time.time() + 5
    while time.time() < deadline:
        status = json.loads((jobs_dir / f"{record['job_id']}.json").read_text())["status"]
        if status in ("completed", "failed"):
            break
        time.sleep(0.1)
    final = json.loads((jobs_dir / f"{record['job_id']}.json").read_text())
    assert final["status"] == "completed"
    assert final["owner_uid"] == 1000
    assert final["profile_id"] == profile_id
    assert final["duration_ms"] == 123
    assert final["created_at"] and final["updated_at"]
    assert len(final["diagnostics"]) <= 4096 + 8


def test_job_record_file_permissions_are_owner_only(tmp_path):
    app, profile_id, jobs_dir = _build_app(tmp_path)
    record = app.extensions["jobs_manager"].registry.create("queued", owner_uid=1000, profile_id=profile_id, tool="export")
    job_path = jobs_dir / f"{record['job_id']}.json"
    mode = stat.S_IMODE(job_path.stat().st_mode)
    assert mode == 0o600
    dir_mode = stat.S_IMODE(jobs_dir.stat().st_mode)
    assert dir_mode == 0o700


def test_job_record_rejects_permissive_files(tmp_path):
    app, profile_id, jobs_dir = _build_app(tmp_path)
    record = app.extensions["jobs_manager"].registry.create("queued", owner_uid=1000, profile_id=profile_id)
    job_path = jobs_dir / f"{record['job_id']}.json"
    os.chmod(job_path, 0o644)
    with pytest.raises(Exception):
        app.extensions["jobs_manager"].registry.get(record["job_id"])


def test_status_endpoint_owner_match_and_diagnostics_bound(tmp_path):
    app, profile_id, jobs_dir = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    record = app.extensions["jobs_manager"].registry.create("queued", owner_uid=1000, profile_id=profile_id)
    # widen diagnostics beyond the 4 KiB response cap
    import json as _json
    record["diagnostics"] = "y" * 20000
    job_path = jobs_dir / f"{record['job_id']}.json"
    job_path.write_text(_json.dumps(record, sort_keys=True), encoding="utf-8")
    os.chmod(job_path, 0o600)
    response = client.get(f"/api/jobs/{record['job_id']}", headers=_auth_headers(client, app))
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["status"] == "queued"
    assert len(data["diagnostics"]) <= 4104
    assert data["profile_id"] == profile_id


def test_status_endpoint_denies_other_uid(tmp_path):
    app, profile_id, jobs_dir = _build_app(tmp_path)
    # fake a second owner by swapping the session's uid isn't possible; instead
    # write a job owned by a different uid directly
    from websrv.jobs import JobRunner
    record = app.extensions["jobs_manager"].registry.create("queued", owner_uid=4242, profile_id=profile_id)
    client = app.test_client()
    _login(client, app)
    response = client.get(f"/api/jobs/{record['job_id']}", headers=_auth_headers(client, app))
    assert response.status_code == 403


def test_status_endpoint_404_for_missing_job(tmp_path):
    app, profile_id, jobs_dir = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.get("/api/jobs/20260826T000000Z-00000000", headers=_auth_headers(client, app))
    assert response.status_code == 404


def test_symlink_job_record_rejected(tmp_path):
    app, profile_id, jobs_dir = _build_app(tmp_path)
    secret = tmp_path / "secret.json"
    secret.write_text(json.dumps({"owner_uid": 1000}), encoding="utf-8")
    job_id = "20260826T000000Z-deadbeef"
    os.symlink(secret, jobs_dir / f"{job_id}.json")
    client = app.test_client()
    _login(client, app)
    response = client.get(f"/api/jobs/{job_id}", headers=_auth_headers(client, app))
    assert response.status_code == 403


def test_regression_unauthenticated_job_status_rejected(tmp_path):
    app, profile_id, jobs_dir = _build_app(tmp_path)
    client = app.test_client()
    record = app.extensions["jobs_manager"].registry.create("queued", owner_uid=1000, profile_id=profile_id)
    response = client.get(f"/api/jobs/{record['job_id']}")
    assert response.status_code in (400, 401, 403)


def test_regression_unauthenticated_background_upload_rejected(tmp_path):
    app, profile_id, jobs_dir = _build_app(tmp_path)
    client = app.test_client()
    import io as _io
    response = client.post(
        "/api/uploads?defer=true",
        data={"profile_id": profile_id, "file": (_io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 32), "photo.png"), "defer": "true"},
        content_type="multipart/form-data",
    )
    assert response.status_code in (400, 401, 403)
