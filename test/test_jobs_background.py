"""P8-T03 tests: bounded background jobs for uploads and exports."""

import io
import json
from pathlib import Path
import os
import sys
import tempfile
import textwrap
import time
import uuid

import pytest

from websrv.app import create_app
from websrv.auth import SESSION_COOKIE
from websrv.csrf import issue_csrf_token
from websrv.jobs import JobRunner, JobBusyError
from websrv.profile_registry import ProfileRegistry
from websrv.runner import ToolRunner


def _write_stub_script(tmp_path, name, envelope):
    script = tmp_path / name
    script.write_text(textwrap.dedent(f'''
        import json
        print(json.dumps({json.dumps(envelope)}))
    '''))
    return script


def _write_profile(registry_dir, profile_id=None):
    registry_dir.mkdir(parents=True, exist_ok=True)
    registry = ProfileRegistry(registry_dir)
    if profile_id is None:
        profile_id = str(uuid.uuid4())
    config_path = registry.config_directory / f"{profile_id}.json"
    registry.config_directory.mkdir(parents=True, exist_ok=True)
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
    snapshot = {"schema_version": 1, "profiles": {profile_id: data}}
    record_path = registry.registry_path
    tmp = record_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot, sort_keys=True), encoding="utf-8")
    os.replace(tmp, record_path)
    os.chmod(record_path, 0o600)
    config_path.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    return profile_id


def _build_app(tmp_path, runner=None, max_concurrent=2, worker_scripts=None):
    registry_dir = tmp_path / "registry"
    profile_id = _write_profile(registry_dir)
    registry = ProfileRegistry(registry_dir)
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    for name in ("tree_tool.py", "list_images.py", "collections_tool.py",
                 "set_tags.py", "add_image.py", "export_tool.py"):
        script = scripts_dir / name
        script.write_text(textwrap.dedent('''
            import json
            print(json.dumps({"schema_version": 1, "ok": True, "data": {"stub": True}}))
        '''))
    if worker_scripts:
        for name, body in worker_scripts.items():
            (scripts_dir / name).write_text(textwrap.dedent(body))
    collections_root = tmp_path / "collections"
    jobs_dir = tmp_path / "jobs"
    export_dir = tmp_path / "exports"
    staging_root = tmp_path / "staging"
    for path in (collections_root, jobs_dir, export_dir, staging_root):
        path.mkdir(parents=True)
    if runner is None:
        runner = ToolRunner(scripts_dir=scripts_dir, python_executable=sys.executable)
    secret = "s" * 32
    app = create_app(
        {"secret_key": secret, "secure_cookies": False, "max_content_length": 10 * 1024 * 1024},
        auth={"verifier": lambda username, password: 1000 if username == "alice" and password == "pw" else None},
        routes={
            "profile_registry": registry,
            "runner": runner,
            "collections_root": str(collections_root),
            "profile_root": str(tmp_path / "profiles"),
            "jobs_dir": str(jobs_dir),
            "export_dir": str(export_dir),
            "staging_root": str(staging_root),
            "max_concurrent_jobs": max_concurrent,
        },
    )
    return app, profile_id, jobs_dir, staging_root


def _login(client, app):
    response = client.post("/login", data={"username": "alice", "password": "pw"}, follow_redirects=False)
    assert response.status_code == 302


def _auth_headers(client, app):
    cookie = client.get_cookie(SESSION_COOKIE)
    return {"X-CSRF-Token": issue_csrf_token(app.config["SECRET_KEY"], cookie.value)}


def _wait_for_status(client, app, job_id, statuses, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        response = client.get(f"/api/jobs/{job_id}", headers=_auth_headers(client, app))
        if response.status_code == 200:
            status = response.get_json()["data"]["status"]
            if status in statuses:
                return response.get_json()["data"]
        time.sleep(0.1)
    raise AssertionError(f"job {job_id} did not reach {statuses} in time")


def test_upload_defer_returns_job_and_completes(tmp_path):
    app, profile_id, jobs_dir, staging_root = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.post(
        "/api/uploads?defer=true",
        data={"profile_id": profile_id, "file": (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 32), "photo.png"), "defer": "true"},
        content_type="multipart/form-data",
        headers=_auth_headers(client, app),
    )
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["status"] == "queued"
    job_id = data["job_id"]
    final = _wait_for_status(client, app, job_id, {"completed", "failed"})
    assert final["status"] == "completed"
    # staging was cleaned up after the background job
    assert list(Path(staging_root).glob("upload-*")) == []


def test_export_defer_returns_job_and_completes(tmp_path):
    app, profile_id, jobs_dir, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.post(
        "/api/downloads",
        json={"profile_id": profile_id, "id": "42", "defer": True},
        headers=_auth_headers(client, app),
    )
    assert response.status_code == 200
    job_id = response.get_json()["data"]["job_id"]
    final = _wait_for_status(client, app, job_id, {"completed", "failed"})
    assert final["status"] == "completed"


def test_busy_worker_returns_503(tmp_path):
    slow_script = "import time\ntime.sleep(3)\nimport json\nprint(json.dumps({'schema_version': 1, 'ok': True, 'data': {'stub': True}}))\n"
    app, profile_id, jobs_dir, _ = _build_app(tmp_path, max_concurrent=1, worker_scripts={"add_image.py": "import time\ntime.sleep(3)\n"})
    app.extensions["jobs_manager"] = JobRunner(jobs_dir, app.extensions["runner"], max_concurrent=1)
    client = app.test_client()
    _login(client, app)
    # occupy the worker with a slow job
    response = client.post(
        "/api/uploads?defer=true",
        data={"profile_id": profile_id, "file": (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 32), "photo.png"), "defer": "true"},
        content_type="multipart/form-data",
        headers=_auth_headers(client, app),
    )
    assert response.status_code == 200
    # a second deferred upload must be rejected with JOB_BUSY
    response = client.post(
        "/api/uploads?defer=true",
        data={"profile_id": profile_id, "file": (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 32), "photo.png"), "defer": "true"},
        content_type="multipart/form-data",
        headers=_auth_headers(client, app),
    )
    assert response.status_code == 503
    assert response.get_json()["error"]["code"] == "JOB_BUSY"


def test_unrelated_endpoint_responsive_while_job_runs(tmp_path):
    app, profile_id, jobs_dir, _ = _build_app(tmp_path, worker_scripts={"add_image.py": "import time\ntime.sleep(3)\n"})
    client = app.test_client()
    _login(client, app)
    response = client.post(
        "/api/uploads?defer=true",
        data={"profile_id": profile_id, "file": (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 32), "photo.png"), "defer": "true"},
        content_type="multipart/form-data",
        headers=_auth_headers(client, app),
    )
    assert response.status_code == 200
    start = time.time()
    response = client.get("/api/profiles", headers=_auth_headers(client, app))
    elapsed = time.time() - start
    assert response.status_code == 200
    assert elapsed < 2.0


def test_job_record_is_owned_by_uid(tmp_path):
    app, profile_id, jobs_dir, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.post(
        "/api/uploads?defer=true",
        data={"profile_id": profile_id, "file": (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 32), "photo.png"), "defer": "true"},
        content_type="multipart/form-data",
        headers=_auth_headers(client, app),
    )
    job_id = response.get_json()["data"]["job_id"]
    record = json.loads((jobs_dir / f"{job_id}.json").read_text(encoding="utf-8"))
    assert record["owner_uid"] == 1000
    assert record["profile_id"] == profile_id
