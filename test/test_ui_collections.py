"""Tests for the P7-T05 collection management + tag controls UI."""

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
from websrv.csrf import issue_csrf_token

SESSION_COOKIE = "photo_tools_session"


def _write_profile(registry_dir, allowed=(1000,)):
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


def _make_db(tmp_path, image_count=3):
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
    for i in range(image_count):
        photo = photos_dir / f"img{i}.jpg"
        make_jpeg(photo, f"2023:05:17 10:30:{i:02d}", "red")
        db.insert_image(str(photo))
    return db_path, photos_dir


def _list_stub():
    body = json.dumps({"schema_version": 1, "ok": True, "data": {
        "items": [
            {"id": 1, "filename": "img0.jpg", "creation_date": "2023-05-17", "tags": ["vacation"]},
            {"id": 2, "filename": "img1.jpg", "creation_date": "2023-05-17", "tags": []},
        ],
        "pagination": {"page": 1, "page_size": 20, "total_items": 2, "total_pages": 1},
    }})
    return f"import json\nprint({body!r})\n"


def _build_app(tmp_path, allowed=(1000,), make_doc=None):
    registry_dir = tmp_path / "registry"
    profile_id, record = _write_profile(registry_dir, allowed=allowed)
    registry = ProfileRegistry(registry_dir)

    db_path, photos_dir = _make_db(tmp_path, 3)
    config = {"db_path": str(db_path), "images_path": str(photos_dir)}
    Path(record["config_path"]).write_text(json.dumps(config), encoding="utf-8")

    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    tree_node = {
        "id": "date:day:2023-05-17",
        "label": "2023-05-17",
        "image_count": 2,
        "query_selector": "date:day:2023-05-17",
        "children": [],
    }
    tree_body = json.dumps({"schema_version": 1, "ok": True, "data": {"strategy": "date", "nodes": [tree_node]}})
    (scripts_dir / "tree_tool.py").write_text(f"import json\nprint({tree_body!r})\n")
    (scripts_dir / "list_images.py").write_text(_list_stub())
    for name in ("collections_tool.py", "set_tags.py", "add_image.py", "export_tool.py"):
        (scripts_dir / name).write_text(
            'import json\nprint(json.dumps({"schema_version": 1, "ok": True, "data": {"stub": True}}))\n'
        )

    for d in ("collections", "jobs", "exports", "staging"):
        (tmp_path / d).mkdir()

    if make_doc:
        doc = make_doc(profile_id)
        doc_dir = tmp_path / "collections" / "1000"
        doc_dir.mkdir(parents=True, exist_ok=True)
        (doc_dir / f"{profile_id}.json").write_text(json.dumps(doc), encoding="utf-8")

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
    return app, profile_id, db_path, photos_dir


def _login(client):
    response = client.post("/login", data={"username": "alice", "password": "pw"}, follow_redirects=False)
    assert response.status_code == 302


def _csrf_token(client, app):
    cookie = client.get_cookie(SESSION_COOKIE)
    return issue_csrf_token(app.config["SECRET_KEY"], cookie.value)


def _doc(profile_id):
    return {"schema_version": 1, "uid": 1000, "profile_id": profile_id, "collections": [{"id": "c1", "name": "Favorites", "image_ids": [1, 2]}]}


# --- create ---

def test_create_collection_form_redirects_with_notice(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post(
        "/collections",
        data={
            "csrf_token": _csrf_token(client, app),
            "profile": profile_id,
            "name": "New Collection",
            "return_to": f"/collections?profile={profile_id}",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert "notice=" in response.headers["Location"]


def test_create_collection_without_csrf_is_rejected(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post("/collections", data={
        "profile": profile_id,
        "name": "New Collection",
    })
    assert response.status_code == 400


def test_create_collection_invalid_name_redirects_with_error(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post("/collections", data={
        "csrf_token": _csrf_token(client, app),
        "profile": profile_id,
        "name": "   ",
        "return_to": f"/collections?profile={profile_id}",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert "error=" in response.headers["Location"]


# --- rename ---

def test_rename_collection_form_redirects_with_notice(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post(
        "/collections/c1/rename",
        data={
            "csrf_token": _csrf_token(client, app),
            "profile": profile_id,
            "name": "Renamed",
            "return_to": f"/collections?profile={profile_id}&collection=c1",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert "notice=" in response.headers["Location"]


def test_rename_collection_unknown_id_redirects_with_error(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post("/collections/cX/rename", data={
        "csrf_token": _csrf_token(client, app),
        "profile": profile_id,
        "name": "Renamed",
        "return_to": f"/collections?profile={profile_id}",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert "error=" in response.headers["Location"]


# --- delete ---

def test_delete_collection_requires_confirmation(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post("/collections/c1/delete", data={
        "csrf_token": _csrf_token(client, app),
        "profile": profile_id,
        "return_to": f"/collections?profile={profile_id}&collection=c1",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert "confirmation" in response.headers["Location"]


def test_delete_collection_with_confirmation_redirects_with_notice(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post("/collections/c1/delete", data={
        "csrf_token": _csrf_token(client, app),
        "profile": profile_id,
        "confirm": "yes",
        "return_to": f"/collections?profile={profile_id}",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert "notice=" in response.headers["Location"]


# --- members ---

def test_members_add_redirects_with_notice(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post("/collections/c1/members", data={
        "csrf_token": _csrf_token(client, app),
        "profile": profile_id,
        "action": "add",
        "image_ids": "1,2",
        "return_to": f"/collections?profile={profile_id}&collection=c1",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert "notice=" in response.headers["Location"]


def test_members_remove_redirects_with_notice(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post("/collections/c1/members", data={
        "csrf_token": _csrf_token(client, app),
        "profile": profile_id,
        "action": "remove",
        "image_ids": "1",
        "return_to": f"/collections?profile={profile_id}&collection=c1",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert "notice=" in response.headers["Location"]


def test_members_invalid_action_redirects_with_error(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post("/collections/c1/members", data={
        "csrf_token": _csrf_token(client, app),
        "profile": profile_id,
        "action": "bogus",
        "image_ids": "1",
        "return_to": f"/collections?profile={profile_id}&collection=c1",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert "error=" in response.headers["Location"]


# --- tags ---

def test_tags_form_redirects_with_ok_result(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post("/tags", data={
        "csrf_token": _csrf_token(client, app),
        "profile": profile_id,
        "image_ids": "1,2",
        "tags": "vacation,summer",
        "return_to": f"/tree?profile={profile_id}&node=date:day:2023-05-17&selected=1,2",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert "tag_result=ok" in response.headers["Location"]


def test_tags_form_without_csrf_is_rejected(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post("/tags", data={
        "profile": profile_id,
        "image_ids": "1",
        "tags": "vacation",
    })
    assert response.status_code == 400


def test_tags_form_invalid_tags_redirects_with_error(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post("/tags", data={
        "csrf_token": _csrf_token(client, app),
        "profile": profile_id,
        "image_ids": "1",
        "tags": "!!! invalid !!!",
        "return_to": f"/tree?profile={profile_id}&node=date:day:2023-05-17&selected=1",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert "tag_result=error" in response.headers["Location"]


# --- security: return_to ---

def test_return_to_rejects_external_url(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post("/tags", data={
        "csrf_token": _csrf_token(client, app),
        "profile": profile_id,
        "image_ids": "1",
        "tags": "vacation",
        "return_to": "https://evil.example/phish",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["Location"].startswith("/")
    assert "evil.example" not in response.headers["Location"]


# --- collection page renders bars ---

def test_collections_page_renders_collection_bar_and_tag_bar(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, make_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.get(f"/collections?profile={profile_id}&collection=c1&selected=1,2")
    assert response.status_code == 200
    html = response.data.decode()
    assert "Create" in html
    assert "Rename" in html
    assert "Delete collection" in html
    assert "Apply tags" in html
    assert "Add selected to collection" in html
    assert 'class="topbar-actions"' in html
    assert 'name="image_ids" value="1,2" class="js-selected-image-ids"' in html
