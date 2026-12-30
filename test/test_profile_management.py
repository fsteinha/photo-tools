"""Tests for CR-0002 administrator profile management (service and routes)."""

import json
import uuid

import pytest

from websrv.app import create_app
from websrv.auth import SESSION_COOKIE
from websrv.csrf import issue_csrf_token
from websrv.profile_management import ProfileManagementError, ProfileManagementService
from websrv.profile_registry import ProfileRegistry
from websrv.runner import ToolRunner


class FakeAccountManager:
    def __init__(self, accounts=None):
        self.accounts = accounts or [
            {"username": "alice", "uid": 1000, "administrator": True, "active": True},
            {"username": "bob", "uid": 2000, "administrator": False, "active": True},
            {"username": "carol", "uid": 2001, "administrator": False, "active": False},
        ]

    def list_accounts(self):
        return [dict(account) for account in self.accounts]

    def is_active_uid(self, uid):
        return any(a["uid"] == uid and a["active"] for a in self.accounts)

    def session_epoch(self, uid):
        return 1

    def is_session_valid(self, uid, epoch):
        return self.is_active_uid(uid) and epoch == 1


def _write_profile(registry_dir, profile_id=None, owner_uid=1000, allowed=(1000,)):
    registry_dir.mkdir(parents=True, exist_ok=True)
    registry = ProfileRegistry(registry_dir)
    if profile_id is None:
        profile_id = str(uuid.uuid4())
    registry.registry_path.parent.mkdir(parents=True, exist_ok=True)
    registry.config_directory.mkdir(parents=True, exist_ok=True)
    record = {
        "display_name": "Family Library",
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
    tmp.replace(path)
    path.chmod(0o600)
    (registry.config_directory / f"{profile_id}.json").write_text(
        json.dumps({"db_path": "/tmp/x.db"}), encoding="utf-8"
    )
    return profile_id


class _FakeMountChoice:
    def __init__(self, mount_id, kind):
        self.mount_id = mount_id
        self.kind = kind


class _FakeSetupService:
    def list_mount_choices(self, principal):
        return (
            _FakeMountChoice("catalogs", "catalog"),
            _FakeMountChoice("photos", "photos"),
        )

    def submit(self, principal, request):
        raise AssertionError("not needed for this test")


def _build_app(tmp_path, with_profile=True, account_manager=None, setup_service=None):
    registry_dir = tmp_path / "registry"
    if with_profile:
        profile_id = _write_profile(registry_dir)
    else:
        registry_dir.mkdir(parents=True)
        (registry_dir / "registry.json").write_text(
            json.dumps({"schema_version": 1, "profiles": {}}), encoding="utf-8"
        )
        (registry_dir / "registry.json").chmod(0o600)
        profile_id = None
    registry = ProfileRegistry(registry_dir)

    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    for name in ("tree_tool.py", "list_images.py", "collections_tool.py"):
        (scripts_dir / name).write_text(
            'import json\nprint(json.dumps({"schema_version": 1, "ok": True, "data": {"stub": True}}))\n'
        )
    runner = ToolRunner(scripts_dir=scripts_dir, python_executable="python3")
    for name in ("collections", "jobs", "exports", "staging"):
        (tmp_path / name).mkdir()

    accounts = account_manager or FakeAccountManager()
    app = create_app(
        {"secret_key": "s" * 32, "secure_cookies": False, "max_content_length": 10 * 1024 * 1024},
        auth={
            "verifier": lambda username, password: {
                ("alice", "pw"): 1000,
                ("bob", "pw"): 2000,
                ("carol", "pw"): 2001,
            }.get((username, password)),
            "session_validator": accounts.is_session_valid,
            "session_epoch_provider": accounts.session_epoch,
        },
        routes={
            "profile_registry": registry,
            "runner": runner,
            "collections_root": str(tmp_path / "collections"),
            "profile_root": str(tmp_path / "profiles"),
            "jobs_dir": str(tmp_path / "jobs"),
            "export_dir": str(tmp_path / "exports"),
            "staging_root": str(tmp_path / "staging"),
            "admin_group_check": lambda uid, _group: uid == 1000,
            "account_manager": accounts,
            **({"setup_service": setup_service} if setup_service is not None else {}),
        },
    )
    return app, registry, profile_id


def _login(client, username="alice", password="pw"):
    response = client.post(
        "/login", data={"username": username, "password": password}, follow_redirects=False
    )
    assert response.status_code == 302


def _csrf(client, app):
    cookie = client.get_cookie(SESSION_COOKIE)
    return issue_csrf_token(app.config["SECRET_KEY"], cookie.value)


# --------------------------------------------------------------- service

def test_service_requires_administrator(tmp_path):
    _, registry, profile_id = _build_app(tmp_path)
    service = ProfileManagementService(registry, FakeAccountManager(), lambda uid: False)
    with pytest.raises(ProfileManagementError) as excinfo:
        service.list_profiles(1000)
    assert excinfo.value.status_code == 403


def test_service_set_access_grants_and_preserves_profile(tmp_path):
    _, registry, profile_id = _build_app(tmp_path)
    service = ProfileManagementService(registry, FakeAccountManager(), lambda uid: True)
    result = service.set_profile_access(1000, profile_id, ["alice", "bob"])
    assert result["granted"] == ["bob"]
    assert set(registry.list_accessible(2000)[0].profile_id for _ in [0]) == {profile_id}
    record = registry.get_accessible(profile_id, 2000)
    assert record.display_name == "Family Library"
    assert record.database_relative_path == "family/library.db"
    assert record.owner_uid == 1000
    assert record.photo_root_relative_path == "family"


def test_service_set_access_revokes(tmp_path):
    _, registry, profile_id = _build_app(tmp_path)
    service = ProfileManagementService(registry, FakeAccountManager(), lambda uid: True)
    service.set_profile_access(1000, profile_id, ["alice", "bob"])
    result = service.set_profile_access(1000, profile_id, ["alice"])
    assert result["revoked"] == ["bob"]
    with pytest.raises(Exception):
        registry.get_accessible(profile_id, 2000)


def test_service_rejects_unknown_and_inactive_accounts(tmp_path):
    _, registry, profile_id = _build_app(tmp_path)
    service = ProfileManagementService(registry, FakeAccountManager(), lambda uid: True)
    with pytest.raises(ProfileManagementError) as excinfo:
        service.set_profile_access(1000, profile_id, ["alice", "mallory"])
    assert excinfo.value.status_code == 400
    assert registry.get_accessible(profile_id, 1000).allowed_uids == (1000,)
    with pytest.raises(ProfileManagementError) as excinfo:
        service.set_profile_access(1000, profile_id, ["carol"])
    assert excinfo.value.status_code == 400
    assert registry.get_accessible(profile_id, 1000).allowed_uids == (1000,)


def test_service_rejects_unknown_profile(tmp_path):
    _, registry, _ = _build_app(tmp_path)
    service = ProfileManagementService(registry, FakeAccountManager(), lambda uid: True)
    with pytest.raises(ProfileManagementError) as excinfo:
        service.set_profile_access(1000, str(uuid.uuid4()), ["alice"])
    assert excinfo.value.status_code == 404


# ----------------------------------------------------------------- routes

def test_admin_profiles_page_requires_admin(tmp_path):
    app, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client, "bob")
    response = client.get("/admin/profiles")
    assert response.status_code == 403


def test_admin_profiles_page_lists_profiles_and_accounts(tmp_path):
    app, _, profile_id = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get("/admin/profiles")
    html = response.data.decode()
    assert response.status_code == 200
    assert "Family Library" in html
    assert 'value="alice"' in html
    assert 'value="bob"' in html


def test_admin_can_grant_and_revoke_access(tmp_path):
    app, registry, profile_id = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.post(
        f"/admin/profiles/{profile_id}/access",
        data={"csrf_token": _csrf(client, app), "allowed_usernames": ["alice", "bob"]},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert {r.profile_id for r in registry.list_accessible(2000)} == {profile_id}

    response = client.post(
        f"/admin/profiles/{profile_id}/access",
        data={"csrf_token": _csrf(client, app), "allowed_usernames": ["alice"]},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert registry.list_accessible(2000) == ()


def test_admin_access_requires_csrf(tmp_path):
    app, _, profile_id = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.post(
        f"/admin/profiles/{profile_id}/access",
        data={"allowed_usernames": ["alice", "bob"]},
    )
    assert response.status_code == 400


def test_admin_access_rejects_non_admin(tmp_path):
    app, registry, profile_id = _build_app(tmp_path)
    client = app.test_client()
    _login(client, "bob")
    response = client.post(
        f"/admin/profiles/{profile_id}/access",
        data={"csrf_token": _csrf(client, app), "allowed_usernames": ["bob"]},
        follow_redirects=False,
    )
    assert response.status_code == 403
    assert [r.allowed_uids for r in registry.list_for_management()] == [(1000,)]


def test_admin_access_rejects_unknown_account(tmp_path):
    app, registry, profile_id = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.post(
        f"/admin/profiles/{profile_id}/access",
        data={"csrf_token": _csrf(client, app), "allowed_usernames": ["mallory"]},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert "not+a+managed" in response.headers["Location"] or "not%20a%20managed" in response.headers["Location"] or "error=" in response.headers["Location"]
    assert [r.allowed_uids for r in registry.list_for_management()] == [(1000,)]


def test_regular_user_without_profile_sees_no_profile_state(tmp_path):
    app, _, _ = _build_app(tmp_path, with_profile=False)
    client = app.test_client()
    _login(client, "bob")
    response = client.get("/setup")
    html = response.data.decode()
    assert response.status_code == 200
    assert "No database profile assigned" in html
    assert 'name="allowed_usernames"' not in html
    assert url_has_no_setup_form(html)


def url_has_no_setup_form(html):
    return 'action="/setup"' not in html


def test_regular_user_index_redirects_to_setup(tmp_path):
    app, _, _ = _build_app(tmp_path, with_profile=False)
    client = app.test_client()
    _login(client, "bob")
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/setup")


def test_admin_without_profile_is_sent_to_profile_management(tmp_path):
    app, _, _ = _build_app(tmp_path, with_profile=False)
    client = app.test_client()
    _login(client)
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin/profiles")


def test_admin_sees_setup_form_on_setup_page(tmp_path):
    app, _, _ = _build_app(tmp_path, with_profile=False, setup_service=_FakeSetupService())
    client = app.test_client()
    _login(client)
    response = client.get("/setup")
    html = response.data.decode()
    assert response.status_code == 200
    assert 'name="allowed_usernames"' in html


def test_regular_user_post_to_setup_is_forbidden(tmp_path):
    app, _, _ = _build_app(tmp_path, with_profile=False)
    client = app.test_client()
    _login(client, "bob")
    response = client.post("/setup", data={"csrf_token": _csrf(client, app)})
    assert response.status_code == 403


def test_admin_profiles_link_visible_only_for_admins(tmp_path):
    app, _, _ = _build_app(tmp_path)
    admin_client = app.test_client()
    _login(admin_client)
    admin_html = admin_client.get("/collections").data.decode()
    assert "/admin/profiles" in admin_html
    user_client = app.test_client()
    _login(user_client, "bob")
    # bob has no access to any profile here; use tree page redirect handling:
    response = user_client.get("/collections")
    assert "/admin/profiles" not in response.data.decode()


class _OkSetupService(_FakeSetupService):
    def __init__(self):
        self.requests = []

    def submit(self, principal, request):
        self.requests.append((principal, request))

        class Result:
            mode = "create-new"
            profile_id = "new-profile-id"
            display_name = request.display_name

        return Result()


def test_admin_setup_from_profiles_page_redirects_back(tmp_path):
    service = _OkSetupService()
    app, _, _ = _build_app(tmp_path, with_profile=True, setup_service=service)
    client = app.test_client()
    _login(client)
    response = client.post(
        "/admin/profiles/setup",
        data={
            "csrf_token": _csrf(client, app),
            "mode": "create-new",
            "display_name": "New Library",
            "catalog_mount_id": "catalogs",
            "database_relative_path": "family/new.db",
            "photo_mount_id": "photos",
            "photo_root_relative_path": "family",
            "owner_username": "alice",
            "allowed_usernames": "alice",
            "confirmed": "yes",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["Location"].startswith("/admin/profiles")
    assert service.requests and service.requests[0][1].display_name == "New Library"
