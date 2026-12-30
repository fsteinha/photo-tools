"""Tests for the P7-T02 main layout shell (Flask test client)."""

import json
import sys
import uuid

import pytest

from websrv.app import create_app
from websrv.profile_registry import ProfileRegistry
from websrv.runner import ToolRunner


def _write_profile(registry_dir, profile_id=None, allowed=(1000,)):
    registry_dir.mkdir(parents=True, exist_ok=True)
    registry = ProfileRegistry(registry_dir)
    if profile_id is None:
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


def _build_app(tmp_path, allowed=(1000,)):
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
    app = create_app(
        {"secret_key": "s" * 32, "secure_cookies": False, "max_content_length": 10 * 1024 * 1024},
        auth={"verifier": lambda u, p: 1000 if u == "alice" and p == "pw" else None},
        routes={
            "profile_registry": registry,
            "runner": runner,
            "collections_root": str(tmp_path / "collections"),
            "profile_root": str(tmp_path / "profiles"),
            "jobs_dir": str(tmp_path / "jobs"),
            "export_dir": str(tmp_path / "exports"),
            "staging_root": str(tmp_path / "staging"),
        },
    )
    return app, profile_id


def _login(client):
    assert client.post("/login", data={"username": "alice", "password": "pw"}).status_code == 302


def test_tree_renders_full_shell(tmp_path):
    app, profile_id = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}")
    assert response.status_code == 200
    html = response.data.decode()
    assert "Photo tree" in html
    assert "Date tree" not in html
    assert "class=\"shell\"" in html
    assert "left-nav" in html
    assert 'href="/tree?profile=' + profile_id + '"' in html
    assert 'active' in html
    assert "topbar-actions" in html
    assert html.index("topbar-actions") < html.index("sidebar-content")
    assert html.index("topbar-actions") < html.index("</header>")
    assert "tree-layout" not in html


def test_collections_renders_shell_with_active_collections(tmp_path):
    app, profile_id = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get(f"/collections?profile={profile_id}")
    assert response.status_code == 200
    html = response.data.decode()
    assert "Collections" in html
    # Collections nav link is active, tree nav is not.
    assert "href=\"/collections?profile=" in html
    assert "active" in html


def test_tree_unauthenticated_redirects_to_login(tmp_path):
    app, _ = _build_app(tmp_path)
    client = app.test_client()
    response = client.get("/tree")
    assert response.status_code == 302
    assert response.location.endswith("/login")


def test_collections_unauthenticated_redirects_to_login(tmp_path):
    app, _ = _build_app(tmp_path)
    client = app.test_client()
    response = client.get("/collections")
    assert response.status_code == 302
    assert response.location.endswith("/login")


def test_tree_page_defaults_to_first_accessible_profile(tmp_path):
    app, profile_id = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get("/tree")
    html = response.data.decode()
    assert f'value="{profile_id}"' in html
