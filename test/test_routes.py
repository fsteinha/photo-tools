"""Tests for the P6-T06 web routes (Flask test client, throwaway workspace)."""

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


# ---------------------------------------------------------------- helpers

def _write_stub_script(tmp_path, name, envelope):
    script = tmp_path / name
    script.write_text(textwrap.dedent(f'''
        import json
        print(json.dumps({json.dumps(envelope)}))
    '''))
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
    registry.directory.mkdir(parents=True, exist_ok=True)
    registry.config_directory.mkdir(parents=True, exist_ok=True)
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
    # Ensure config file exists so tools don't fail on missing config.
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps({"schema_version": 1}), encoding="utf-8")
    return profile_id


def _build_app(
    tmp_path,
    verifier=None,
    scripts=None,
    account_manager=None,
    admin_group_check=None,
    session_validator=None,
    session_epoch_provider=None,
):
    registry_dir = tmp_path / "registry"
    profile_id = _write_profile(registry_dir, allowed=(1000,))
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

    secret = "s" * 32
    app = create_app(
        {"secret_key": secret, "secure_cookies": False, "max_content_length": 10 * 1024 * 1024},
        auth={
            "verifier": verifier or (
                lambda username, password: 1000
                if username == "alice" and password == "pw"
                else None
            ),
            **(
                {"session_validator": session_validator}
                if session_validator is not None
                else {}
            ),
            **(
                {"session_epoch_provider": session_epoch_provider}
                if session_epoch_provider is not None
                else {}
            ),
        },
        routes={
            "profile_registry": registry,
            "runner": runner,
            "collections_root": str(collections_root),
            "profile_root": str(tmp_path / "profiles"),
            "jobs_dir": str(jobs_dir),
            "export_dir": str(export_dir),
            "staging_root": str(staging_root),
            "account_manager": account_manager,
            "admin_group_check": admin_group_check or (lambda uid, _group: uid == 1000),
        },
    )
    return app, profile_id, collections_root, jobs_dir


def _login(client, app):
    response = client.post("/login", data={"username": "alice", "password": "pw"}, follow_redirects=False)
    assert response.status_code == 302
    return response


def _csrf_token(client, app):
    cookie = client.get_cookie(SESSION_COOKIE)
    assert cookie is not None and cookie.value, "session cookie missing"
    return issue_csrf_token(app.config["SECRET_KEY"], cookie.value)


def _auth_headers(client, app):
    return {"X-CSRF-Token": _csrf_token(client, app)}


class _FakeAccountManager:
    def __init__(self):
        self.accounts = [
            {"username": "alice", "uid": 1000, "administrator": True, "active": True},
            {"username": "bob", "uid": 20000, "administrator": False, "active": True},
        ]
        self.mutations = []

    def list_accounts(self):
        return [dict(account) for account in self.accounts]

    def is_active_uid(self, uid):
        return any(account["uid"] == uid and account["active"] for account in self.accounts)

    def session_epoch(self, uid):
        if not self.is_active_uid(uid):
            raise RuntimeError("Account is inactive.")
        return 1

    def is_session_valid(self, uid, epoch):
        return self.is_active_uid(uid) and epoch == 1

    def create_account(self, username, administrator, password):
        self.mutations.append(("create", username, administrator, password))

    def reset_password(self, username, password):
        self.mutations.append(("reset-password", username, password))

    def set_administrator(self, username, enabled):
        self.mutations.append(("set-administrator", username, enabled))

    def enable_account(self, username):
        self.mutations.append(("enable", username))
        self._set_active(username, True)

    def disable_account(self, username):
        self.mutations.append(("disable", username))
        self._set_active(username, False)

    def remove_account(self, username):
        self.mutations.append(("remove", username))
        self._set_active(username, False)

    def _set_active(self, username, active):
        for account in self.accounts:
            if account["username"] == username:
                account["active"] = active


# ---------------------------------------------------------------- tests

def test_index_redirects_to_setup_when_no_profile(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    response = client.get("/")
    assert response.status_code == 302
    assert response.location.endswith("/login") or response.location.endswith("/setup")


def test_authenticated_admin_index_opens_profile_management_when_registry_is_missing(tmp_path):
    app, _, _, _ = _build_app(tmp_path)
    (tmp_path / "registry" / "registry.json").unlink()
    client = app.test_client()
    _login(client, app)

    response = client.get("/")
    assert response.status_code == 302
    assert response.location.endswith("/admin/profiles")

    admin_response = client.get(response.location)
    assert admin_response.status_code == 200
    assert b"Profiles" in admin_response.data


def test_unauthenticated_api_returns_401(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    response = client.get("/api/profiles")
    assert response.status_code == 401
    assert response.get_json()["ok"] is False


def test_account_admin_page_shows_safe_metadata_and_admin_navigation(tmp_path):
    manager = _FakeAccountManager()
    app, _, _, _ = _build_app(
        tmp_path,
        account_manager=manager,
        admin_group_check=lambda uid, _group: uid == 1000,
    )
    client = app.test_client()
    _login(client, app)

    response = client.get("/admin/users")

    assert response.status_code == 200
    assert b"Managed accounts" in response.data
    assert b"alice" in response.data and b"bob" in response.data
    assert b"password_hash" not in response.data
    assert b"Users" in response.data
    assert b'name="csrf_token"' in response.data


def test_non_admin_cannot_read_or_mutate_account_management(tmp_path):
    manager = _FakeAccountManager()
    app, _, _, _ = _build_app(
        tmp_path,
        verifier=lambda username, password: (
            20000 if username == "bob" and password == "pw" else None
        ),
        account_manager=manager,
        admin_group_check=lambda uid, _group: uid == 1000,
    )
    client = app.test_client()
    assert client.post("/login", data={"username": "bob", "password": "pw"}).status_code == 302

    page_response = client.get("/admin/users")
    mutation_response = client.post(
        "/admin/users/disable",
        data={"username": "alice", "confirm": "yes"},
        headers=_auth_headers(client, app),
    )

    assert page_response.status_code == 403
    assert mutation_response.status_code == 403
    assert manager.mutations == []


def test_account_mutations_require_csrf_before_reaching_manager(tmp_path):
    manager = _FakeAccountManager()
    app, _, _, _ = _build_app(
        tmp_path,
        account_manager=manager,
        admin_group_check=lambda uid, _group: uid == 1000,
    )
    client = app.test_client()
    _login(client, app)

    response = client.post(
        "/admin/users/create",
        data={
            "username": "new-user",
            "role": "regular",
            "password": "private-password",
            "password_confirmation": "private-password",
        },
    )

    assert response.status_code == 400
    assert manager.mutations == []


def test_admin_sees_outcome_after_changing_own_role(tmp_path):
    manager = _FakeAccountManager()
    manager.accounts.append({
        "username": "carol",
        "uid": 20001,
        "administrator": True,
        "active": True,
    })
    app, _, _, _ = _build_app(
        tmp_path,
        account_manager=manager,
        admin_group_check=lambda uid, _group: uid == 1000,
    )
    client = app.test_client()
    _login(client, app)

    response = client.post(
        "/admin/users/set-administrator",
        data={
            "username": "alice",
            "role": "regular",
            "confirm": "yes",
        },
        headers=_auth_headers(client, app),
    )
    result_page = client.get(response.location)

    assert response.status_code == 303
    assert result_page.status_code == 200
    assert b"Administrator role updated." in result_page.data
    assert manager.mutations == [("set-administrator", "alice", False)]


def test_disabling_user_invalidates_existing_sessions_without_logging_secrets(
    tmp_path, caplog
):
    manager = _FakeAccountManager()
    app, _, _, _ = _build_app(
        tmp_path,
        verifier=lambda username, password: (
            {"alice": 1000, "bob": 20000}.get(username)
            if password == "pw"
            else None
        ),
        account_manager=manager,
        admin_group_check=lambda uid, _group: uid == 1000,
        session_validator=manager.is_session_valid,
        session_epoch_provider=manager.session_epoch,
    )
    admin_client = app.test_client()
    bob_client = app.test_client()
    assert admin_client.post("/login", data={"username": "alice", "password": "pw"}).status_code == 302
    assert bob_client.post("/login", data={"username": "bob", "password": "pw"}).status_code == 302
    assert bob_client.get("/me").json == {"uid": 20000}

    response = admin_client.post(
        "/admin/users/disable",
        data={"username": "bob", "confirm": "yes"},
        headers=_auth_headers(admin_client, app),
    )

    assert response.status_code == 303
    assert bob_client.get("/me").status_code == 302
    assert manager.mutations == [("disable", "bob")]
    assert "private-password" not in response.location
    assert "pw" not in caplog.text
    audit_record = next(
        record for record in caplog.records
        if "account_admin actor_uid=" in record.getMessage()
    )
    assert "actor_uid=1000" in audit_record.getMessage()
    assert "target_username=bob" in audit_record.getMessage()
    assert "action=disable outcome=success" in audit_record.getMessage()
    assert audit_record.created > 0


def test_profiles_lists_accessible(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.get("/api/profiles")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["profiles"][0]["id"] == profile_id


def test_tree_via_runner(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.get(f"/api/tree?profile={profile_id}")
    assert response.status_code == 200
    assert response.get_json()["data"] == {"stub": True}


def test_tree_unknown_profile_is_403(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.get(f"/api/tree?profile={uuid.uuid4()}")
    assert response.status_code == 403


def test_images_via_runner(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.get(f"/api/images?profile={profile_id}")
    assert response.status_code == 200
    assert response.get_json()["data"] == {"stub": True}


def test_images_forwards_date_and_tags_to_list_tool(tmp_path):
    args_path = tmp_path / "list-args.json"
    app, profile_id, _, _ = _build_app(tmp_path, scripts={
        "list_images.py": f'''
            import json, sys
            from pathlib import Path
            Path({str(args_path)!r}).write_text(json.dumps(sys.argv[1:]))
            print(json.dumps({{"schema_version": 1, "ok": True, "data": {{"items": []}}}}))
        ''',
    })
    client = app.test_client()
    _login(client, app)

    response = client.get(
        f"/api/images?profile={profile_id}&date=2024-02-29&tags=family%2C+summer"
    )

    assert response.status_code == 200
    args = json.loads(args_path.read_text(encoding="utf-8"))
    assert args[args.index("--selector") + 1] == "date:day:2024-02-29"
    assert args[args.index("--tags") + 1] == "family,summer"


@pytest.mark.parametrize("query", ["date=2023-02-29", "tags=invalid%2Ftag"])
def test_images_rejects_invalid_search_filters(tmp_path, query):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)

    response = client.get(f"/api/images?profile={profile_id}&{query}")

    assert response.status_code == 400
    assert response.get_json()["ok"] is False


def test_list_collections_empty(tmp_path):
    app, profile_id, collections_root, _ = _build_app(tmp_path)
    uid_dir = collections_root / "1000"
    uid_dir.mkdir(parents=True)
    (uid_dir / f"{profile_id}.json").write_text(json.dumps({
        "schema_version": 1, "uid": 1000, "profile_id": profile_id,
        "collections": [{"id": "c1", "name": "Test", "image_ids": ["1"]}],
    }), encoding="utf-8")
    client = app.test_client()
    _login(client, app)
    response = client.get(f"/api/collections?profile={profile_id}")
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["collections"][0]["id"] == "c1"


def test_delete_collection_not_found_is_403(tmp_path):
    app, profile_id, collections_root, _ = _build_app(tmp_path)
    uid_dir = collections_root / "1000"
    uid_dir.mkdir(parents=True)
    (uid_dir / f"{profile_id}.json").write_text(json.dumps({
        "schema_version": 1, "uid": 1000, "profile_id": profile_id, "collections": [],
    }), encoding="utf-8")
    client = app.test_client()
    _login(client, app)
    response = client.delete(f"/api/collections/nope?profile={profile_id}", headers=_auth_headers(client, app))
    assert response.status_code == 403


def test_tags_via_runner(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.post(
        "/api/tags",
        json={"profile_id": profile_id, "image_ids": ["1", "2"], "tags": "a,b"},
        headers=_auth_headers(client, app),
    )
    assert response.status_code == 200
    assert response.get_json()["data"]["updated"] == [{"image_id": 1, "ok": True}, {"image_id": 2, "ok": True}]


def test_upload_rejects_invalid_image(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.post(
        "/api/uploads",
        data={"profile_id": profile_id, "file": (io.BytesIO(b"not!!!binary"), "x.png")},
        headers=_auth_headers(client, app),
        content_type="multipart/form-data",
    )
    assert response.status_code == 400


def test_upload_rejects_oversize(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    big = b"\x89PNG\r\n\x1a\n" + b"\x00" * (11 * 1024 * 1024)
    response = client.post(
        "/api/uploads",
        data={"profile_id": profile_id, "file": (io.BytesIO(big), "big.png")},
        headers=_auth_headers(client, app),
        content_type="multipart/form-data",
    )
    assert response.status_code == 413


def test_upload_success_invokes_add_image_tool(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
    response = client.post(
        "/api/uploads",
        data={"profile_id": profile_id, "file": (io.BytesIO(png), "a.png")},
        headers=_auth_headers(client, app),
        content_type="multipart/form-data",
    )
    assert response.status_code == 200
    assert response.get_json()["data"] == {"stub": True}


def test_download_start_and_job_status(tmp_path):
    app, profile_id, _, jobs_dir = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.post(
        "/api/downloads",
        json={"profile_id": profile_id, "id": "42"},
        headers=_auth_headers(client, app),
    )
    assert response.status_code == 200
    job_id = "20260826T000000Z-abcdef01"
    (jobs_dir / f"{job_id}.json").write_text(json.dumps({
        "schema_version": 1, "job_id": job_id, "status": "completed",
        "owner_uid": 1000, "profile_id": profile_id,
        "created_at": "2026-08-26T00:00:00Z", "updated_at": "2026-08-26T00:01:00Z",
    }), encoding="utf-8")
    response = client.get(f"/api/jobs/{job_id}")
    assert response.status_code == 200
    assert response.get_json()["data"]["status"] == "completed"


def test_job_status_unknown_returns_404(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client, app)
    response = client.get("/api/jobs/20260826T000000Z-00000000")
    assert response.status_code == 404
