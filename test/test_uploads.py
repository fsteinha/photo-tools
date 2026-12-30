"""Phase 8 regression tests for the upload endpoint (P8-T05/T06).

Black-box via the Flask test client; throwaway tmp workspace; no real photo
library access.
"""

import io
import json
import os
import sys
import textwrap
import uuid

import pytest

from websrv.app import create_app
from websrv.auth import SESSION_COOKIE
from websrv.csrf import issue_csrf_token
from websrv.profile_registry import ProfileRegistry
from websrv.runner import ToolRunner


def _write_profile(registry_dir, profile_id=None, allowed=(1000,)):
    registry_dir.mkdir(parents=True, exist_ok=True)
    registry = ProfileRegistry(registry_dir)
    if profile_id is None:
        profile_id = str(uuid.uuid4())
    config_path = registry.config_directory / f"{profile_id}.json"
    data = {
        "display_name": "Test Profile",
        "owner_uid": 1000,
        "allowed_uids": list(allowed),
        "catalog_mount_id": "mount-1",
        "database_relative_path": "test.db",
        "photo_mount_id": "mount-2",
        "photo_root_relative_path": "photos",
        "config_path": str(config_path),
    }
    record_path = registry.registry_path
    if record_path.exists():
        snapshot = json.loads(record_path.read_text(encoding="utf-8"))
    else:
        snapshot = {"schema_version": 1, "profiles": {}}
    snapshot["profiles"][profile_id] = data
    tmp = record_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot, sort_keys=True), encoding="utf-8")
    os.replace(tmp, record_path)
    os.chmod(record_path, 0o600)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    return profile_id


def _build_app(tmp_path, scripts=None):
    registry_dir = tmp_path / "registry"
    profile_id = _write_profile(registry_dir, allowed=(1000,))
    registry = ProfileRegistry(registry_dir)

    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    for name in ("add_image.py",):
        script = scripts_dir / name
        script.write_text(textwrap.dedent('''
            import json
            print(json.dumps({"schema_version": 1, "ok": True, "data": {"scanned": 1, "added": 1, "skipped": 0, "dry_run": False}}))
        '''))
    if scripts:
        for name, body in scripts.items():
            (scripts_dir / name).write_text(textwrap.dedent(body))

    staging_root = tmp_path / "staging"
    staging_root.mkdir()
    collections_root = tmp_path / "collections"
    jobs_dir = tmp_path / "jobs"
    export_dir = tmp_path / "exports"
    for path in (collections_root, jobs_dir, export_dir):
        path.mkdir(parents=True)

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
    return app, profile_id, staging_root


def _login(client, app):
    response = client.post("/login", data={"username": "alice", "password": "pw"}, follow_redirects=False)
    assert response.status_code == 302


def _auth_headers(client, app):
    cookie = client.get_cookie(SESSION_COOKIE)
    token = issue_csrf_token(app.config["SECRET_KEY"], cookie.value)
    return {"X-CSRF-Token": token}


PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 50


def test_cleanup_on_success(tmp_path):
    app, profile_id, staging_root = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.post(
        "/api/uploads",
        data={"profile_id": profile_id, "file": (io.BytesIO(PNG), "a.png")},
        headers=_auth_headers(client, app),
        content_type="multipart/form-data",
    )
    assert response.status_code == 200
    assert list(staging_root.iterdir()) == []


def test_cleanup_on_tool_timeout(tmp_path):
    app, profile_id, staging_root = _build_app(tmp_path, scripts={
        "add_image.py": 'import time\ntime.sleep(10)\nprint("{}")\n',
    })
    # Shrink the runner timeout for this test.
    app.extensions["runner"] = ToolRunner(
        scripts_dir=tmp_path / "scripts",
        python_executable=sys.executable,
        timeout=0.2,
    )
    client = app.test_client()
    _login(client, app)
    response = client.post(
        "/api/uploads",
        data={"profile_id": profile_id, "file": (io.BytesIO(PNG), "a.png")},
        headers=_auth_headers(client, app),
        content_type="multipart/form-data",
    )
    assert response.status_code in (502, 503)
    assert list(staging_root.iterdir()) == []


def test_cleanup_on_tool_failure_keeps_error_body(tmp_path):
    app, profile_id, staging_root = _build_app(tmp_path, scripts={
        "add_image.py": 'import json\nprint(json.dumps({"schema_version": 1, "ok": False, "error": {"code": "TOOL_ERROR", "message": "boom"}}))\n',
    })
    client = app.test_client()
    _login(client, app)
    response = client.post(
        "/api/uploads",
        data={"profile_id": profile_id, "file": (io.BytesIO(PNG), "a.png")},
        headers=_auth_headers(client, app),
        content_type="multipart/form-data",
    )
    assert response.status_code == 502
    assert response.get_json()["ok"] is False
    assert list(staging_root.iterdir()) == []


def test_cleanup_on_invalid_request_creates_no_staging(tmp_path):
    app, profile_id, staging_root = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.post(
        "/api/uploads",
        data={"profile_id": profile_id},
        headers=_auth_headers(client, app),
        content_type="multipart/form-data",
    )
    assert response.status_code == 400
    assert list(staging_root.iterdir()) == []


def test_exif_less_image_reported_explicitly(tmp_path):
    app, profile_id, staging_root = _build_app(tmp_path, scripts={
        "add_image.py": 'import json\nprint(json.dumps({"schema_version": 1, "ok": True, "data": {"scanned": 1, "added": 0, "skipped": 1, "dry_run": False}}))\n',
    })
    client = app.test_client()
    _login(client, app)
    response = client.post(
        "/api/uploads",
        data={"profile_id": profile_id, "file": (io.BytesIO(PNG), "a.png")},
        headers=_auth_headers(client, app),
        content_type="multipart/form-data",
    )
    assert response.status_code == 422
    body = response.get_json()
    assert body["ok"] is False
    assert body["error"]["code"] == "EXIF_MISSING"
    assert list(staging_root.iterdir()) == []


def test_success_case_still_returns_200_when_added(tmp_path):
    app, profile_id, staging_root = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.post(
        "/api/uploads",
        data={"profile_id": profile_id, "file": (io.BytesIO(PNG), "a.png")},
        headers=_auth_headers(client, app),
        content_type="multipart/form-data",
    )
    assert response.status_code == 200
    assert response.get_json()["ok"] is True
    assert response.get_json()["data"]["added"] == 1


def test_independent_photo_requests_keep_processing_after_a_rejection(tmp_path):
    app, profile_id, staging_root = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)

    responses = [
        _upload(client, app, profile_id, "first.png", PNG),
        _upload(client, app, profile_id, "notes.txt", PNG),
        _upload(client, app, profile_id, "last.png", PNG),
    ]

    assert [response.status_code for response in responses] == [200, 400, 200]
    assert responses[0].get_json()["data"]["added"] == 1
    assert responses[1].get_json()["ok"] is False
    assert responses[2].get_json()["data"]["added"] == 1
    assert list(staging_root.iterdir()) == []


# ---------------------------------------------------------------------- P8-T07 regression suite

def _upload(client, app, profile_id, filename, data):
    return client.post(
        "/api/uploads",
        data={"profile_id": profile_id, "file": (io.BytesIO(data), filename)},
        content_type="multipart/form-data",
        headers=_auth_headers(client, app),
    )


def test_regression_wrong_extension_rejected(tmp_path):
    app, profile_id, staging_root = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = _upload(client, app, profile_id, "photo.txt", PNG)
    assert response.status_code == 400
    assert list(staging_root.glob("upload-*")) == []


def test_regression_empty_file_rejected(tmp_path):
    app, profile_id, staging_root = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = _upload(client, app, profile_id, "photo.png", b"")
    assert response.status_code == 400
    assert list(staging_root.glob("upload-*")) == []


def test_regression_malformed_png_rejected(tmp_path):
    app, profile_id, staging_root = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = _upload(client, app, profile_id, "photo.png", b"not-a-png-at-all")
    assert response.status_code == 400
    assert list(staging_root.glob("upload-*")) == []


def test_regression_binary_garbage_rejected(tmp_path):
    app, profile_id, staging_root = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = _upload(client, app, profile_id, "photo.png", b"\xff\xfe\x00\x01binarygarbage\x7f" * 8)
    assert response.status_code == 400
    assert list(staging_root.glob("upload-*")) == []


def test_regression_oversized_rejected_without_staging_leak(tmp_path):
    app, profile_id, staging_root = _build_app(tmp_path)
    app.extensions["max_upload_bytes"] = 64
    client = app.test_client()
    _login(client, app)
    response = _upload(client, app, profile_id, "photo.png", b"\x89PNG\r\n\x1a\n" + b"0" * 200)
    assert response.status_code == 413
    assert list(staging_root.glob("upload-*")) == []


def test_regression_unauthenticated_upload_rejected(tmp_path):
    app, profile_id, staging_root = _build_app(tmp_path)
    client = app.test_client()
    response = client.post(
        "/api/uploads",
        data={"profile_id": profile_id, "file": (io.BytesIO(PNG), "photo.png")},
        content_type="multipart/form-data",
    )
    assert response.status_code in (400, 401, 403)
    assert list(staging_root.glob("upload-*")) == []
