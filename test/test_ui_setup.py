"""Tests for the P7-T01 setup assistant and profile selector (Flask test client)."""

import json
import sys
import textwrap
import uuid

import pytest

from websrv.app import create_app
from websrv.auth import SESSION_COOKIE
from websrv.csrf import issue_csrf_token
from websrv.profile_registry import ProfileRegistry
from websrv.profile_setup import ProfileSetupError
from websrv.runner import ToolRunner


# -------------------------------------------------------------------- helpers

class FakeMountChoice:
    def __init__(self, mount_id, kind):
        self.mount_id = mount_id
        self.kind = kind


class FakeSetupService:
    def __init__(self, mounts=None, result=None, error=None, list_error=None):
        self._mounts = mounts if mounts is not None else [
            FakeMountChoice("catalogs", "catalog"),
            FakeMountChoice("photos", "photos"),
        ]
        self._result = result
        self._error = error
        self._list_error = list_error
        self.submit_calls = 0

    def list_mount_choices(self, principal):
        if self._list_error is not None:
            raise self._list_error
        return tuple(self._mounts)

    def submit(self, principal, request):
        self.submit_calls += 1
        if self._error is not None:
            raise self._error
        return self._result


class FakeSetupError(Exception):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class FakeResult:
    def __init__(self, profile_id="new-profile-id"):
        self.mode = "create-new"
        self.profile_id = profile_id
        self.display_name = "New"


def _write_profile(registry_dir, profile_id=None, owner_uid=1000, allowed=(1000,)):
    registry_dir.mkdir(parents=True, exist_ok=True)
    registry = ProfileRegistry(registry_dir)
    if profile_id is None:
        profile_id = str(uuid.uuid4())
    registry.registry_path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "display_name": "Test Profile",
        "owner_uid": owner_uid,
        "allowed_uids": list(allowed),
        "catalog_mount_id": "catalogs",
        "database_relative_path": "family/library.db",
        "photo_mount_id": "photos",
        "photo_root_relative_path": "family",
        "config_path": str(registry.config_directory / f"{profile_id}.json"),
    }
    path = registry.registry_path
    snapshot = {"schema_version": 1, "profiles": {}}
    if path.exists():
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    snapshot["profiles"][profile_id] = record
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot, sort_keys=True), encoding="utf-8")
    import os
    os.replace(tmp, path)
    os.chmod(path, 0o600)
    return profile_id


def _build_app(tmp_path, setup_service=None, profiles=None, allowed=(1000,)):
    registry_dir = tmp_path / "registry"
    profile_id = _write_profile(registry_dir, allowed=allowed)
    registry = ProfileRegistry(registry_dir)

    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    for name in ("tree_tool.py", "list_images.py", "collections_tool.py",
                 "set_tags.py", "add_image.py", "export_tool.py"):
        (scripts_dir / name).write_text(
            'import json\nprint(json.dumps({"schema_version": 1, "ok": True, "data": {"stub": True}}))\n'
        )

    for d in ("collections", "jobs", "exports", "staging"):
        (tmp_path / d).mkdir()

    runner = ToolRunner(scripts_dir=scripts_dir, python_executable=sys.executable)
    secret = "s" * 32
    routes = {
        "profile_registry": registry,
        "runner": runner,
        "collections_root": str(tmp_path / "collections"),
        "profile_root": str(tmp_path / "profiles"),
        "jobs_dir": str(tmp_path / "jobs"),
        "export_dir": str(tmp_path / "exports"),
        "staging_root": str(tmp_path / "staging"),
    }
    if setup_service is not None:
        routes["setup_service"] = setup_service
    routes["admin_group_check"] = lambda uid, _group: uid == 1000
    app = create_app(
        {"secret_key": secret, "secure_cookies": False, "max_content_length": 10 * 1024 * 1024},
        auth={"verifier": lambda username, password: 1000 if username == "alice" and password == "pw" else None},
        routes=routes,
    )
    return app, profile_id


def _login(client):
    response = client.post("/login", data={"username": "alice", "password": "pw"}, follow_redirects=False)
    assert response.status_code == 302


def _csrf_token(client, app):
    cookie = client.get_cookie(SESSION_COOKIE)
    return issue_csrf_token(app.config["SECRET_KEY"], cookie.value)


def _setup_form(client, app, **overrides):
    form = {
        "csrf_token": _csrf_token(client, app),
        "mode": "create-new",
        "display_name": "Family photos",
        "catalog_mount_id": "catalogs",
        "database_relative_path": "family/library.db",
        "photo_mount_id": "photos",
        "photo_root_relative_path": "family",
        "owner_username": "alice",
        "allowed_usernames": "alice",
        "confirmed": "yes",
    }
    form.update(overrides)
    return form


# -------------------------------------------------------------------- tests

def test_setup_unauthenticated_redirects_to_login(tmp_path):
    app, _ = _build_app(tmp_path)
    client = app.test_client()
    response = client.get("/setup")
    assert response.status_code == 302
    assert response.location.endswith("/login")


def test_setup_renders_notice_when_service_missing(tmp_path):
    app, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get("/setup")
    assert response.status_code == 200
    assert b"not configured in this deployment" in response.data.lower()


def test_setup_shows_administrator_access_error_instead_of_missing_service(tmp_path):
    service = FakeSetupService(
        list_error=ProfileSetupError(
            "SETUP_FORBIDDEN",
            "Administrator access is required for profile setup.",
            403,
        )
    )
    app, _ = _build_app(tmp_path, setup_service=service)
    client = app.test_client()
    _login(client)

    response = client.get("/setup")

    assert response.status_code == 200
    assert b"Administrator access is required for profile setup." in response.data
    assert b"has not wired a setup service" not in response.data


def test_setup_logs_unexpected_mount_choice_failure_and_shows_safe_error(tmp_path, caplog):
    service = FakeSetupService(list_error=RuntimeError("private mount detail"))
    app, _ = _build_app(tmp_path, setup_service=service)
    client = app.test_client()
    _login(client)

    response = client.get("/setup")

    assert response.status_code == 200
    assert b"Configured storage mounts could not be loaded" in response.data
    assert b"private mount detail" not in response.data
    assert "private mount detail" in caplog.text


def test_setup_renders_modes_and_mounts_without_paths(tmp_path):
    service = FakeSetupService(mounts=[FakeMountChoice("catalogs", "catalog"), FakeMountChoice("photos", "photos")])
    app, _ = _build_app(tmp_path, setup_service=service)
    client = app.test_client()
    _login(client)
    response = client.get("/setup")
    assert response.status_code == 200
    html = response.data.decode()
    assert 'name="mode"' in html
    assert "create-new" in html
    assert "register-existing" in html
    assert "catalogs" in html
    assert "photos" in html
    photo_path_input = next(
        line for line in html.splitlines()
        if 'name="photo_root_relative_path"' in line
    )
    assert "required" not in photo_path_input
    assert "Leave empty for the mount root" in photo_path_input
    # No filesystem roots must appear anywhere in the page.
    assert str(tmp_path) not in html
    assert _str(tmp_path / "registry") not in html


def test_setup_post_success_redirects_to_tree(tmp_path):
    service = FakeSetupService(result=FakeResult("new-profile-id"))
    app, _ = _build_app(tmp_path, setup_service=service)
    client = app.test_client()
    _login(client)
    response = client.post("/setup", data=_setup_form(client, app), follow_redirects=False)
    assert response.status_code == 302
    assert "/tree?profile=new-profile-id" in response.location
    assert service.submit_calls == 1


def test_setup_post_failure_rerenders_with_safe_error(tmp_path):
    service = FakeSetupService(error=FakeSetupError("Select a valid configured storage mount.", 400))
    app, _ = _build_app(tmp_path, setup_service=service)
    client = app.test_client()
    _login(client)
    response = client.post("/setup", data=_setup_form(client, app), follow_redirects=False)
    assert response.status_code == 400
    html = response.data.decode()
    assert "Select a valid configured storage mount." in html
    assert str(tmp_path) not in html


def test_setup_post_without_csrf_token_is_rejected(tmp_path):
    service = FakeSetupService(result=FakeResult())
    app, _ = _build_app(tmp_path, setup_service=service)
    client = app.test_client()
    _login(client)
    form = _setup_form(client, app)
    del form["csrf_token"]
    response = client.post("/setup", data=form, follow_redirects=False)
    assert response.status_code == 400
    assert service.submit_calls == 0


def test_profile_selector_lists_only_accessible_profiles(tmp_path):
    app, profile_id = _build_app(tmp_path, allowed=(1000,))
    # Add a second profile not accessible to uid 1000.
    import uuid as _uuid
    foreign_id = str(_uuid.uuid4())
    _write_profile(tmp_path / "registry", profile_id=foreign_id, owner_uid=2000, allowed=(2000,))
    client = app.test_client()
    _login(client)
    response = client.get("/setup")
    html = response.data.decode()
    assert profile_id in html
    assert foreign_id not in html


def _str(path):
    return str(path)


def test_profile_selector_navigates_to_tree(tmp_path):
    app, profile_id = _build_app(tmp_path, allowed=(1000,))
    client = app.test_client()
    _login(client)
    response = client.get("/tree")
    html = response.data.decode()
    assert 'name="profile"' in html
    assert "action=\"/tree\"" in html
    assert f'value="{profile_id}"' in html
