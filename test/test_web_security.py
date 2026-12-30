"""Security regression suite for the web layer (P6-T08).

Black-box via the Flask test client. All state is throwaway; PAM is stubbed;
no real accounts or real photo libraries.
"""

import io
import json
import os
import sys
import textwrap
import uuid

import pytest

from websrv.app import create_app
from websrv.auth import SESSION_COOKIE, SessionStore
from websrv.csrf import issue_csrf_token
from websrv.profile_registry import ProfileRegistry
from websrv.runner import ToolRunner


# ------------------------------------------------------------- helpers

def _write_stub_script(tmp_path, name, body):
    script = tmp_path / name
    script.write_text(textwrap.dedent(body))
    return script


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
    tmp = registry.registry_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot, sort_keys=True), encoding="utf-8")
    os.replace(tmp, registry.registry_path)
    os.chmod(registry.registry_path, 0o600)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    return profile_id


def _stub_body(envelope):
    return f'import json\nprint(json.dumps({envelope!r}))\n'


def _build_app(tmp_path, verifier=None, scripts=None, admin_group_check=None,
               idle_seconds=3600, absolute_seconds=86400):
    registry_dir = tmp_path / "registry"
    profile_id = _write_profile(registry_dir, allowed=(1000,))
    registry = ProfileRegistry(registry_dir)

    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    for name in ("tree_tool.py", "list_images.py", "collections_tool.py",
                 "set_tags.py", "add_image.py", "export_tool.py"):
        (scripts_dir / name).write_text(_stub_body({"schema_version": 1, "ok": True, "data": {"stub": True}}))
    if scripts:
        for name, body in scripts.items():
            (scripts_dir / name).write_text(textwrap.dedent(body))

    collections_root = tmp_path / "collections"
    jobs_dir = tmp_path / "jobs"
    export_dir = tmp_path / "exports"
    staging_root = tmp_path / "staging"
    for path in (collections_root, jobs_dir, export_dir, staging_root):
        path.mkdir(parents=True)

    runner = ToolRunner(scripts_dir=scripts_dir, python_executable=sys.executable)
    verifier = verifier or (lambda username, password: 1000 if username == "alice" and password == "pw" else None)

    secret = "s" * 32
    app = create_app(
        {"secret_key": secret, "secure_cookies": False, "max_content_length": 10 * 1024 * 1024},
        auth={"verifier": verifier, "idle_seconds": idle_seconds, "absolute_seconds": absolute_seconds},
        routes={
            "profile_registry": registry,
            "runner": runner,
            "collections_root": str(collections_root),
            "profile_root": str(tmp_path / "profiles"),
            "jobs_dir": str(jobs_dir),
            "export_dir": str(export_dir),
            "staging_root": str(staging_root),
            "admin_group_check": admin_group_check,
        },
    )
    return app, profile_id, collections_root, jobs_dir, staging_root


def _login(client):
    response = client.post("/login", data={"username": "alice", "password": "pw"})
    assert response.status_code == 302
    return response


def _token(client, app):
    cookie = client.get_cookie(SESSION_COOKIE)
    return issue_csrf_token(app.config["SECRET_KEY"], cookie.value)


def _headers(client, app):
    return {"X-CSRF-Token": _token(client, app)}


# ------------------------------------------------------------- scenarios

def test_unauthenticated_api_returns_401_json(tmp_path):
    app, profile_id, _, _, _ = _build_app(tmp_path)
    client = app.test_client()
    response = client.get("/api/profiles")
    assert response.status_code == 401
    body = response.get_json()
    assert body["ok"] is False and body["error"]["code"] == "UNAUTHORIZED"


def test_index_redirects_to_login_when_unauthenticated(tmp_path):
    app, _, _, _, _ = _build_app(tmp_path)
    client = app.test_client()
    response = client.get("/")
    assert response.status_code == 302
    assert "/login" in response.location


def test_unauthenticated_me_redirects_and_does_not_leak_paths(tmp_path):
    app, _, _, _, staging_root = _build_app(tmp_path)
    client = app.test_client()
    response = client.get("/me")
    assert response.status_code == 302
    assert "/login" in response.location
    body = response.get_data(as_text=True)
    assert str(tmp_path) not in body
    assert str(staging_root) not in body


def test_profile_outside_allowed_uids_is_403(tmp_path):
    registry_dir = tmp_path / "registry"
    other_id = _write_profile(registry_dir, allowed=(2000,))
    # Write a second profile owned by a different UID into the same registry.
    data_path = registry_dir / "registry.json"
    snapshot = json.loads(data_path.read_text(encoding="utf-8"))
    snapshot["profiles"][other_id] = {
        "display_name": "Other",
        "owner_uid": 2000,
        "allowed_uids": [2000],
        "catalog_mount_id": "mount-1",
        "database_relative_path": "test.db",
        "photo_mount_id": "mount-2",
        "photo_root_relative_path": "photos",
        "config_path": str(registry_dir / "config" / f"{other_id}.json"),
    }
    os.makedirs(registry_dir / "config", exist_ok=True)
    data_path.write_text(json.dumps(snapshot, sort_keys=True), encoding="utf-8")

    app, profile_id, _, _, _ = _build_app(tmp_path)
    # Registry is replaced by the freshly-written one in the builder; rewrite ours
    # so the 2000-only profile is visible (builder uses its own fresh registry).
    # Simpler: build a second app whose registry has both profiles.
    client = app.test_client()
    _login(client)
    response = client.get(f"/api/tree?profile={other_id}")
    # The builder's registry only contains the 1000-allowed profile, so this must 403.
    assert response.status_code == 403


def test_profile_listing_is_uid_scoped(tmp_path):
    registry_dir = tmp_path / "registry"
    pid = _write_profile(registry_dir, allowed=(1000,))
    app, _, _, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get("/api/profiles")
    data = response.get_json()["data"]
    registry_ids = set(json.loads((registry_dir / "registry.json").read_text(encoding="utf-8"))["profiles"].keys())
    assert {p["id"] for p in data["profiles"]} <= registry_ids
    assert pid in {p["id"] for p in data["profiles"]}


def test_cross_user_collection_delete_denied(tmp_path):
    app, profile_id, collections_root, _, _ = _build_app(tmp_path)
    uid_dir = collections_root / "2000"
    uid_dir.mkdir(parents=True)
    (uid_dir / f"{profile_id}.json").write_text(json.dumps({
        "schema_version": 1, "uid": 2000, "profile_id": profile_id,
        "collections": [{"id": "c1", "name": "Others", "image_ids": ["1"]}],
    }), encoding="utf-8")
    client = app.test_client()
    _login(client)
    response = client.delete(f"/api/collections/c1?profile={profile_id}", headers=_headers(client, app))
    assert response.status_code == 403


def test_cross_user_job_status_denied(tmp_path):
    app, profile_id, _, jobs_dir, _ = _build_app(tmp_path)
    job_id = "20260826T000000Z-abcdef01"
    (jobs_dir / f"{job_id}.json").write_text(json.dumps({
        "schema_version": 1, "job_id": job_id, "status": "completed",
        "owner_uid": 2000, "profile_id": profile_id,
        "created_at": "2026-08-26T00:00:00Z", "updated_at": "2026-08-26T00:01:00Z",
    }), encoding="utf-8")
    client = app.test_client()
    _login(client)
    response = client.get(f"/api/jobs/{job_id}")
    assert response.status_code == 403


def test_csrf_missing_token_rejected(tmp_path):
    app, profile_id, _, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.post("/api/collections", json={"profile_id": profile_id, "name": "X"})
    assert response.status_code == 400


def test_csrf_mismatched_token_rejected(tmp_path):
    app, profile_id, _, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.post(
        "/api/collections",
        json={"profile_id": profile_id, "name": "X"},
        headers={"X-CSRF-Token": "0" * 64},
    )
    assert response.status_code == 400


def test_csrf_get_without_token_passes(tmp_path):
    app, profile_id, _, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get(f"/api/tree?profile={profile_id}")
    assert response.status_code == 200


def test_tool_failure_surfaced_as_error(tmp_path):
    app, profile_id, _, _, _ = _build_app(tmp_path, scripts={
        "tree_tool.py": 'import json\nprint(json.dumps({"schema_version": 1, "ok": False, "error": {"code": "TOOL_ERROR", "message": "boom"}}))\n',
    })
    client = app.test_client()
    _login(client)
    response = client.get(f"/api/tree?profile={profile_id}")
    body = response.get_json()
    assert body["ok"] is False
    assert body["error"]["code"] == "TOOL_ERROR"


def test_tool_timeout_is_bounded(tmp_path):
    app, profile_id, _, _, _ = _build_app(tmp_path, scripts={
        "tree_tool.py": 'import time\ntime.sleep(30)\nprint("{}")\n',
    })
    # Shrink the runner's timeout via app extensions? ToolRunner was constructed with default.
    runner = app.extensions["runner"]
    runner.timeout = 1
    client = app.test_client()
    _login(client)
    response = client.get(f"/api/tree?profile={profile_id}")
    body = response.get_json()
    assert body["ok"] is False
    assert body["error"]["code"] == "TOOL_TIMEOUT"


def test_shell_metacharacters_are_not_shell_out(tmp_path):
    app, _, _, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get("/api/tree?profile=../../etc/passwd")
    assert response.status_code in (400, 403, 404)
    response = client.get("/api/tags?profile=$(touch /tmp/pwned)")  # no such route; just sanity
    # tag route is POST; ensure metachar profile id rejected by validation
    response = client.post(
        "/api/tags",
        json={"profile_id": "$(touch /tmp/pwned)", "image_ids": [1], "tags": "a"},
        headers=_headers(client, app),
    )
    assert response.status_code in (400, 403)
    assert not os.path.exists("/tmp/pwned")


def test_admin_gate_denies_non_admin(tmp_path):
    app, profile_id, _, _, _ = _build_app(tmp_path, admin_group_check=lambda uid, group: False)
    client = app.test_client()
    _login(client)
    response = client.post(
        "/api/profiles/setup",
        json={"profile_id": profile_id},
        headers=_headers(client, app),
    )
    assert response.status_code == 403


def test_admin_gate_allows_admin(tmp_path):
    app, profile_id, _, _, _ = _build_app(tmp_path, admin_group_check=lambda uid, group: uid == 1000)
    client = app.test_client()
    _login(client)
    response = client.post(
        "/api/profiles/setup",
        json={"profile_id": profile_id},
        headers=_headers(client, app),
    )
    assert response.status_code == 200
    assert response.get_json()["data"]["id"] == profile_id


def test_expired_session_is_unauthenticated(tmp_path):
    # 1s idle TTL; sleep past expiry.
    import time
    app, _, _, _, _ = _build_app(tmp_path, idle_seconds=1, absolute_seconds=3600)
    client = app.test_client()
    _login(client)
    time.sleep(2)
    response = client.get("/api/profiles")
    assert response.status_code == 401


def test_logout_invalidates_session(tmp_path):
    app, _, _, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    client.get("/api/profiles")  # sanity
    client.post("/logout", data={})
    response = client.get("/api/profiles")
    assert response.status_code == 401


def test_upload_to_unowned_profile_rejected(tmp_path):
    # profile_id of a profile whose allowed_uids excludes 1000 (2000 only).
    registry_dir = tmp_path / "registry"
    other_id = _write_profile(registry_dir, allowed=(2000,))
    data_path = registry_dir / "registry.json"
    snapshot = json.loads(data_path.read_text(encoding="utf-8"))
    snapshot["profiles"][other_id] = {
        "display_name": "Other",
        "owner_uid": 2000,
        "allowed_uids": [2000],
        "catalog_mount_id": "mount-1",
        "database_relative_path": "test.db",
        "photo_mount_id": "mount-2",
        "photo_root_relative_path": "photos",
        "config_path": str(registry_dir / "config" / f"{other_id}.json"),
    }
    os.makedirs(registry_dir / "config", exist_ok=True)
    data_path.write_text(json.dumps(snapshot, sort_keys=True), encoding="utf-8")

    app, profile_id, _, _, staging_root = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 50
    response = client.post(
        "/api/uploads",
        data={"profile_id": other_id, "file": (io.BytesIO(png), "a.png")},
        content_type="multipart/form-data",
        headers=_headers(client, app),
    )
    assert response.status_code == 403
    assert list(staging_root.iterdir()) == []


def test_upload_staging_cleaned_up_on_tool_failure(tmp_path):
    app, profile_id, _, _, staging_root = _build_app(tmp_path, scripts={
        "add_image.py": 'import json\nprint(json.dumps({"schema_version": 1, "ok": False, "error": {"code": "TOOL_ERROR", "message": "boom"}}))\n',
    })
    client = app.test_client()
    _login(client)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 50
    response = client.post(
        "/api/uploads",
        data={"profile_id": profile_id, "file": (io.BytesIO(png), "a.png")},
        content_type="multipart/form-data",
        headers=_headers(client, app),
    )
    assert response.get_json()["ok"] is False
    assert list(staging_root.iterdir()) == []
