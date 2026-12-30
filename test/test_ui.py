"""End-to-end-ish UI regression suite over the public Flask interface."""

import json
import os
import sqlite3
import sys
import uuid
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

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


def _list_stub(items):
    body = json.dumps({"schema_version": 1, "ok": True, "data": {
        "items": items,
        "pagination": {"page": 1, "page_size": 20, "total_items": len(items), "total_pages": 1},
    }})
    return f"import json\nprint({body!r})\n"


def _default_items():
    return [
        {"id": 1, "filename": "img0.jpg", "creation_date": "2023-05-17", "tags": ["vacation"]},
        {"id": 2, "filename": "img1.jpg", "creation_date": "2023-05-17", "tags": []},
        {"id": 3, "filename": "img2.jpg", "creation_date": "2023-05-17", "tags": []},
    ]


def _build_app(tmp_path, collection_doc=None, tree_nodes=None, list_items=None):
    registry_dir = tmp_path / "registry"
    profile_id, record = _write_profile(registry_dir)
    registry = ProfileRegistry(registry_dir)

    db_path, photos_dir = _make_db(tmp_path, 3)
    config = {"db_path": str(db_path), "images_path": str(photos_dir)}
    Path(record["config_path"]).write_text(json.dumps(config), encoding="utf-8")

    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    nodes = tree_nodes if tree_nodes is not None else [
        {"id": "date:day:2023-05-17", "label": "2023-05-17", "image_count": 3,
         "query_selector": "date:day:2023-05-17", "children": []},
    ]
    tree_body = json.dumps({"schema_version": 1, "ok": True, "data": {"strategy": "date", "nodes": nodes}})
    (scripts_dir / "tree_tool.py").write_text(f"import json\nprint({tree_body!r})\n")
    (scripts_dir / "list_images.py").write_text(_list_stub(list_items if list_items is not None else _default_items()))
    for name in ("collections_tool.py", "set_tags.py", "add_image.py", "export_tool.py"):
        (scripts_dir / name).write_text(
            'import json\nprint(json.dumps({"schema_version": 1, "ok": True, "data": {"stub": True}}))\n'
        )

    for d in ("collections", "jobs", "exports", "staging"):
        (tmp_path / d).mkdir()

    if collection_doc:
        doc_dir = tmp_path / "collections" / "1000"
        doc_dir.mkdir(parents=True, exist_ok=True)
        (doc_dir / f"{profile_id}.json").write_text(json.dumps(collection_doc(profile_id)), encoding="utf-8")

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


def _csrf(client, app):
    cookie = client.get_cookie(SESSION_COOKIE)
    return issue_csrf_token(app.config["SECRET_KEY"], cookie.value)


def _doc(profile_id):
    return {"schema_version": 1, "uid": 1000, "profile_id": profile_id,
            "collections": [{"id": "c1", "name": "Favorites", "image_ids": [1, 2]}]}


# --- navigation ---

def test_navigation_tree_renders_nodes(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}")
    assert response.status_code == 200
    assert "2023-05-17" in response.data.decode()


def test_tree_page_renders_photo_upload_control(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}")
    html = response.data.decode()

    assert response.status_code == 200
    assert 'id="photo-upload-form"' in html
    assert 'action="/api/uploads"' in html
    assert 'id="photo-upload-trigger"' in html
    assert html.count('id="photo-upload-trigger"') == 1
    assert 'id="photo-upload-files" type="file" name="file" accept="image/*" multiple hidden' in html
    assert 'id="photo-upload-folder" type="file" name="file" accept="image/*" multiple' in html
    assert "webkitdirectory directory hidden" in html
    assert 'id="photo-upload-source-dialog"' in html
    assert "Selected files" in html
    assert "Folder, including subfolders" in html
    assert f'name="profile_id" value="{profile_id}"' in html
    assert 'name="csrf_token"' in html
    assert "photo-upload.js" in html
    assert 'id="photo-upload-errors"' in html
    assert 'class="topbar-actions"' in html
    assert 'id="selection-controls"' in html and 'hidden' in html
    assert 'name="tags"' in html
    assert 'name="tags" placeholder="Tags (comma separated)" maxlength="255" required' in html
    assert "photo-upload-trigger" in html.split('class="topbar-actions"')[1].split("</header>")[0]
    script_response = client.get("/static/js/photo-upload.js")
    assert script_response.status_code == 200


def test_search_controls_filter_photos_by_date_and_tags(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)

    response = client.get(
        f"/tree?profile={profile_id}&date=2023-05-17&tags=vacation"
    )

    html = response.data.decode()
    assert response.status_code == 200
    assert 'id="photo-search-form"' in html
    assert 'id="photo-search-submit"' in html
    assert 'value="2023-05-17"' in html
    assert 'value="vacation"' in html
    assert "Search results" in html
    assert "img0.jpg" in html


def test_search_rejects_invalid_date_without_unfiltered_results(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)

    response = client.get(f"/tree?profile={profile_id}&date=2023-02-29")

    html = response.data.decode()
    assert response.status_code == 200
    assert "valid calendar date" in html
    assert "img0.jpg" not in html


def test_navigation_selecting_node_updates_right_panel(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17")
    assert response.status_code == 200
    html = response.data.decode()
    assert "img0.jpg" in html


def test_view_switching_tree_and_collections(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, collection_doc=_doc)
    client = app.test_client()
    _login(client)
    tree = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17")
    assert tree.status_code == 200
    collections = client.get(f"/collections?profile={profile_id}&collection=c1")
    assert collections.status_code == 200
    assert "Favorites" in collections.data.decode()


# --- selection ---

def test_selection_survives_pagination(tmp_path):
    items = [
        {"id": i, "filename": f"img{i}.jpg", "creation_date": "2023-05-17", "tags": []}
        for i in range(1, 21)
    ]
    page_2 = {"items": [], "total_items": 20, "total_pages": 2, "page": 2}
    app, profile_id, _, _ = _build_app(tmp_path, list_items=items)
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17&selected=3,7,11")
    assert response.status_code == 200
    assert "3 selected" in response.data.decode()


def test_selected_ids_drive_tag_form(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17&selected=1,2")
    assert response.status_code == 200
    assert 'value="1,2"' in response.data.decode()


# --- collection actions ---

def test_collection_create_returns_to_view(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, collection_doc=_doc)
    client = app.test_client()
    _login(client)
    response = client.post("/collections", data={
        "csrf_token": _csrf(client, app),
        "profile": profile_id,
        "name": "New Collection",
        "return_to": f"/collections?profile={profile_id}",
    }, follow_redirects=False)
    assert response.status_code == 302
    assert "notice=" in response.headers["Location"]


def test_collection_add_and_remove_members(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, collection_doc=_doc)
    client = app.test_client()
    _login(client)
    add = client.post("/collections/c1/members", data={
        "csrf_token": _csrf(client, app),
        "profile": profile_id,
        "action": "add",
        "image_ids": "1,2,3",
        "return_to": f"/collections?profile={profile_id}&collection=c1",
    }, follow_redirects=False)
    assert add.status_code == 302
    assert "notice=" in add.headers["Location"]
    remove = client.post("/collections/c1/members", data={
        "csrf_token": _csrf(client, app),
        "profile": profile_id,
        "action": "remove",
        "image_ids": "1",
        "return_to": f"/collections?profile={profile_id}&collection=c1",
    }, follow_redirects=False)
    assert remove.status_code == 302
    assert "notice=" in remove.headers["Location"]


def test_collection_rename_and_delete_with_confirmation(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, collection_doc=_doc)
    client = app.test_client()
    _login(client)
    rename = client.post("/collections/c1/rename", data={
        "csrf_token": _csrf(client, app),
        "profile": profile_id,
        "name": "Renamed",
        "return_to": f"/collections?profile={profile_id}&collection=c1",
    }, follow_redirects=False)
    assert rename.status_code == 302
    assert "notice=" in rename.headers["Location"]

    # missing confirmation → error, not deletion
    delete_no_confirm = client.post("/collections/c1/delete", data={
        "csrf_token": _csrf(client, app),
        "profile": profile_id,
        "return_to": f"/collections?profile={profile_id}&collection=c1",
    }, follow_redirects=False)
    assert delete_no_confirm.status_code == 302
    assert "confirmation" in delete_no_confirm.headers["Location"]

    # with confirmation → success
    delete = client.post("/collections/c1/delete", data={
        "csrf_token": _csrf(client, app),
        "profile": profile_id,
        "confirm": "yes",
        "return_to": f"/collections?profile={profile_id}",
    }, follow_redirects=False)
    assert delete.status_code == 302
    assert "notice=" in delete.headers["Location"]


# --- tag submission ---

def test_tag_submission_reports_outcome(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.post("/tags", data={
        "csrf_token": _csrf(client, app),
        "profile": profile_id,
        "image_ids": "1,2",
        "tags": "vacation,summer",
        "return_to": (
            f"/tree?profile={profile_id}&node=date:day:2023-05-17&selected=1,2"
            "&date=2023-05-17&tags=family%2Csummer"
        ),
    }, follow_redirects=False)
    assert response.status_code == 302
    assert "tag_result=ok" in response.headers["Location"]
    query = parse_qs(urlsplit(response.headers["Location"]).query)
    assert query["date"] == ["2023-05-17"]
    assert query["tags"] == ["family,summer"]


def test_tag_submission_requires_csrf(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.post("/tags", data={
        "profile": profile_id,
        "image_ids": "1",
        "tags": "vacation",
    })
    assert response.status_code == 400


# --- states ---

def test_empty_state_renders(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, list_items=[])
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17")
    assert response.status_code == 200
    assert "No photos yet" in response.data.decode()


def test_missing_image_badge_renders(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, list_items=[
        {"id": 1, "filename": "img0.jpg", "creation_date": "2023-05-17", "tags": []},
    ])
    client = app.test_client()
    _login(client)
    for f in (tmp_path / "photos").rglob("*"):
        if f.is_file():
            f.unlink()
    response = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17")
    assert response.status_code == 200
    assert "Missing" in response.data.decode()


def test_error_state_renders_banner(tmp_path):
    fail_script = 'import json\nprint(json.dumps({"schema_version": 1, "ok": False, "error": {"code": "X", "message": "boom"}}))\n'
    scripts_dir_stub = tmp_path / "scripts"
    app, profile_id, _, _ = _build_app(tmp_path)
    # overwrite list_images with failure script
    Path(scripts_dir_stub / "list_images.py").write_text(fail_script)
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17")
    assert response.status_code == 200
    html = response.data.decode()
    assert "Could not load images" in html
    assert "Try again" in html
