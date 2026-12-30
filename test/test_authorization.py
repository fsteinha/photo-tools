"""Tests for the P6-T05 authorization middleware."""

import json
import os
import sys
import time

import pytest

from websrv.auth import SESSION_COOKIE, SessionStore, create_auth_blueprint
from websrv.app import create_app
from websrv.authorization import (
    AuthorizationError,
    require_admin,
    require_auth,
    require_collection_access,
    require_job_access,
    require_profile_access,
)
from websrv.profile_registry import ProfileRegistry


def _write_minimal_profile(registry, profile_id=None, allowed=(1000,)):
    import uuid

    if profile_id is None:
        profile_id = str(uuid.uuid4())

    record = {
        "display_name": "test",
        "owner_uid": 1000,
        "allowed_uids": list(allowed),
        "catalog_mount_id": "mount-1",
        "database_relative_path": "test.db",
        "photo_mount_id": "mount-2",
        "photo_root_relative_path": "photos",
        "config_path": str(registry.config_directory / f"{profile_id}.json"),
    }
    registry_path = registry.registry_path
    registry_path.parent.mkdir(parents=True, exist_ok=True)
    if registry_path.exists():
        data = json.loads(registry_path.read_text(encoding="utf-8"))
    else:
        data = {"schema_version": 1, "profiles": {}}
    data["profiles"][profile_id] = record
    tmp = registry_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
    os.replace(tmp, registry_path)
    os.chmod(registry_path, 0o600)
    return profile_id


def _app_with_auth(accounts=None):
    accounts = accounts if accounts is not None else {"alice": (1000, "pw")}
    verifier = lambda username, password: (
        accounts[username][0]
        if username in accounts and accounts[username][1] == password
        else None
    )
    return create_app({"secret_key": "s" * 32}, auth={"verifier": verifier})


def test_require_auth_rejects_missing_session():
    from flask import Flask

    app = Flask(__name__)
    store = SessionStore()

    with app.test_request_context("/"):
        from flask import request

        # no cookie -> None
        assert store.get("nonexistent") is None
        with pytest.raises(AuthorizationError) as exc:
            require_auth(store)
        assert exc.value.code == "UNAUTHORIZED"
        assert exc.value.status == 401


def test_require_profile_access_allows_and_denies(tmp_path):
    registry_dir = tmp_path / "registry"
    registry_dir.mkdir()
    registry = ProfileRegistry(registry_dir)
    profile_id = _write_minimal_profile(registry, allowed=(1000,))

    # allowed
    profile = require_profile_access(registry, 1000, profile_id)
    assert profile.profile_id == profile_id

    # denied
    with pytest.raises(AuthorizationError) as exc:
        require_profile_access(registry, 2000, profile_id)
    assert exc.value.code == "PROFILE_ACCESS_DENIED"


def test_require_collection_access_uid_partition(tmp_path):
    collections_root = tmp_path / "collections"
    uid_dir = collections_root / "1000"
    uid_dir.mkdir(parents=True)
    doc = {
        "schema_version": 1,
        "uid": 1000,
        "profile_id": "p1",
        "collections": [{"id": "c1", "name": "Test", "image_ids": ["1"]}],
    }
    (uid_dir / "p1.json").write_text(json.dumps(doc), encoding="utf-8")

    match = require_collection_access(collections_root, 1000, "p1", "c1")
    assert match["id"] == "c1"

    # cross-user access denied
    with pytest.raises(AuthorizationError):
        require_collection_access(collections_root, 2000, "p1", "c1")

    # path traversal rejected
    with pytest.raises(AuthorizationError):
        require_collection_access(collections_root, 1000, "p1", "../x")

    # nonexistent collection
    with pytest.raises(AuthorizationError) as exc:
        require_collection_access(collections_root, 1000, "p1", "nope")
    assert exc.value.code == "COLLECTION_NOT_FOUND"


def test_require_job_access_matches_owner(tmp_path):
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir()
    job_id = "20260826T000000Z-abcdef01"
    (jobs_dir / f"{job_id}.json").write_text(
        json.dumps({
            "schema_version": 1,
            "job_id": job_id,
            "status": "completed",
            "owner_uid": 1000,
        }),
        encoding="utf-8",
    )

    record = require_job_access(jobs_dir, 1000, job_id)
    assert record["job_id"] == job_id

    # cross-user
    with pytest.raises(AuthorizationError) as exc:
        require_job_access(jobs_dir, 2000, job_id)
    assert exc.value.code == "JOB_ACCESS_DENIED"

    # invalid id
    with pytest.raises(AuthorizationError):
        require_job_access(jobs_dir, 1000, "not-a-job-id")

    # missing
    with pytest.raises(AuthorizationError) as exc:
        require_job_access(jobs_dir, 1000, "20260826T000000Z-00000000")
    assert exc.value.code == "JOB_NOT_FOUND"


def test_require_admin_uses_injected_group_lookup():
    admins = {1000, 1001}

    def group_check(uid, group):
        assert group == "photo-admin"
        return uid in admins

    assert require_admin(1000, group_check) is True

    with pytest.raises(AuthorizationError) as exc:
        require_admin(2000, group_check)
    assert exc.value.code == "ADMIN_REQUIRED"


def test_require_admin_fails_closed_on_lookup_error():
    def bad_lookup(uid, group):
        raise RuntimeError("boom")

    with pytest.raises(AuthorizationError):
        require_admin(1000, bad_lookup)


def test_web_routes_redirect_to_login_when_unauthenticated():
    app = _app_with_auth()
    client = app.test_client()
    response = client.get("/me")
    assert response.status_code == 302
    assert response.location.endswith("/login")


def test_web_routes_return_uid_when_authenticated():
    app = _app_with_auth()
    client = app.test_client()
    client.post("/login", data={"username": "alice", "password": "pw"})
    response = client.get("/me")
    assert response.status_code == 200
    assert response.get_json() == {"uid": 1000}
