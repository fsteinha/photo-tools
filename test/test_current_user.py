"""Tests for the signed-in user identity in the top bar (CR-0003)."""

import json
import os
import sqlite3
import sys
import uuid
from pathlib import Path

import pytest

from conftest import make_jpeg

from websrv.app import create_app
from websrv.profile_registry import ProfileRegistry
from websrv.runner import ToolRunner

SESSION_COOKIE = "photo_tools_session"


def _write_profile(registry_dir, *, allowed=(1000,)):
    registry_dir.mkdir(parents=True, exist_ok=True)
    registry = ProfileRegistry(registry_dir)
    profile_id = str(uuid.uuid4())
    record = {
        "display_name": "Test Profile",
        "owner_uid": 1000,
        "allowed_uids": list(allowed),
        "catalog_mount_id": "catalogs",
        "database_relative_path": "family/library.db",
        "photo_mount_id": "photos",
        "photo_root_relative_path": "family",
        "config_path": str(registry.config_directory / f"{profile_id}.json"),
    }
    registry.config_directory.mkdir(parents=True, exist_ok=True)
    path = registry.registry_path
    snapshot = {"schema_version": 1, "profiles": {}}
    if path.exists():
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    snapshot["profiles"][profile_id] = record
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)
    os.chmod(path, 0o600)
    return profile_id, record


def _make_db(tmp_path):
    db_path = tmp_path / "images.db"
    photos_dir = tmp_path / "photos"
    photos_dir.mkdir()
    from lib.cpigdb import CPigDb
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "CREATE TABLE images (id INTEGER PRIMARY KEY AUTOINCREMENT, md5_hash TEXT, "
            "image_hash TEXT, path TEXT UNIQUE, creation_date TEXT, tags TEXT)"
        )
    db = CPigDb(str(db_path), str(photos_dir))
    photo = photos_dir / "img0.jpg"
    make_jpeg(photo, "2023:05:17 10:30:00", "red")
    db.insert_image(str(photo))
    return db_path, photos_dir


def _tree_body():
    body = json.dumps({"schema_version": 1, "ok": True, "data": {"strategy": "date", "nodes": []}})
    return f"import json\nprint({body!r})\n"


def _ok_list_script():
    body = json.dumps({"schema_version": 1, "ok": True, "data": {
        "items": [{"id": 1, "filename": "img0.jpg", "creation_date": "2023-05-17", "tags": []}],
        "pagination": {"page": 1, "page_size": 20, "total_items": 1, "total_pages": 1},
    }})
    return f"import json\nprint({body!r})\n"


class _AccountManager:
    def __init__(self, accounts):
        self.accounts = accounts

    def list_accounts(self):
        return [dict(account) for account in self.accounts]


class _RaisingAccountManager:
    def list_accounts(self):
        raise RuntimeError("helper unavailable")


def _build_app(tmp_path, account_manager=None):
    registry_dir = tmp_path / "registry"
    profile_id, record = _write_profile(registry_dir)
    registry = ProfileRegistry(registry_dir)

    db_path, photos_dir = _make_db(tmp_path)
    Path(record["config_path"]).write_text(
        json.dumps({"db_path": str(db_path), "images_path": str(photos_dir)}),
        encoding="utf-8",
    )

    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    (scripts_dir / "tree_tool.py").write_text(_tree_body())
    (scripts_dir / "list_images.py").write_text(_ok_list_script())
    for name in ("collections_tool.py", "set_tags.py", "add_image.py", "export_tool.py"):
        (scripts_dir / name).write_text(
            'import json\nprint(json.dumps({"schema_version": 1, "ok": True, "data": {"stub": True}}))\n'
        )

    for d in ("collections", "jobs", "exports", "staging"):
        (tmp_path / d).mkdir()

    runner = ToolRunner(scripts_dir=scripts_dir, python_executable=sys.executable)
    routes = {
        "profile_registry": registry,
        "runner": runner,
        "collections_root": str(tmp_path / "collections"),
        "profile_root": str(tmp_path / "profiles"),
        "jobs_dir": str(tmp_path / "jobs"),
        "export_dir": str(tmp_path / "exports"),
        "staging_root": str(tmp_path / "staging"),
    }
    if account_manager is not None:
        routes["account_manager"] = account_manager

    app = create_app(
        {"secret_key": "s" * 32, "secure_cookies": False, "max_content_length": 10 * 1024 * 1024},
        auth={"verifier": lambda u, p: 1000 if u == "alice" and p == "pw" else None},
        routes=routes,
    )
    return app, profile_id


def _login(client):
    response = client.post("/login", data={"username": "alice", "password": "pw"}, follow_redirects=False)
    assert response.status_code == 302


def _topbar_html(client, profile_id):
    response = client.get(f"/tree?profile={profile_id}")
    assert response.status_code == 200
    return response.data.decode()


def test_signed_in_user_sees_linux_username(tmp_path):
    manager = _AccountManager([{"username": "alice", "uid": 1000, "administrator": True, "active": True}])
    app, profile_id = _build_app(tmp_path, manager)
    client = app.test_client()
    _login(client)
    html = _topbar_html(client, profile_id)
    assert "👤 alice" in html


def test_unknown_uid_renders_no_identity(tmp_path):
    manager = _AccountManager([{"username": "bob", "uid": 20000, "administrator": False, "active": True}])
    app, profile_id = _build_app(tmp_path, manager)
    client = app.test_client()
    _login(client)
    html = _topbar_html(client, profile_id)
    assert "👤" not in html


def test_raising_account_manager_fails_closed(tmp_path):
    app, profile_id = _build_app(tmp_path, _RaisingAccountManager())
    client = app.test_client()
    _login(client)
    html = _topbar_html(client, profile_id)
    assert "👤" not in html


def test_missing_account_manager_fails_closed(tmp_path):
    app, profile_id = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    html = _topbar_html(client, profile_id)
    assert "👤" not in html


def test_anonymous_context_processor_is_safe(tmp_path):
    manager = _AccountManager([{"username": "alice", "uid": 1000, "administrator": False, "active": True}])
    app, _profile_id = _build_app(tmp_path, manager)
    with app.test_request_context():
        from flask import render_template_string
        html = render_template_string("{{ current_username or 'NONE' }}")
    assert html == "NONE"
