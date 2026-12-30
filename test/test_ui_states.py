"""Tests for the P7-T06 loading/empty/missing/error states."""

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


def _tree_body(nodes):
    body = json.dumps({"schema_version": 1, "ok": True, "data": {"strategy": "date", "nodes": nodes}})
    return f"import json\nprint({body!r})\n"


def _fail_list_script():
    body = json.dumps({"schema_version": 1, "ok": False, "error": {"code": "LIST_FAILED", "message": "The image list could not be loaded."}})
    return f"import json\nprint({body!r})\n"


def _empty_list_script():
    body = json.dumps({"schema_version": 1, "ok": True, "data": {
        "items": [],
        "pagination": {"page": 1, "page_size": 20, "total_items": 0, "total_pages": 1},
    }})
    return f"import json\nprint({body!r})\n"


def _ok_list_script():
    body = json.dumps({"schema_version": 1, "ok": True, "data": {
        "items": [{"id": 1, "filename": "img0.jpg", "creation_date": "2023-05-17", "tags": []}],
        "pagination": {"page": 1, "page_size": 20, "total_items": 1, "total_pages": 1},
    }})
    return f"import json\nprint({body!r})\n"


def _build_app(tmp_path, tree_script=None, list_script=None, collection_doc=None):
    registry_dir = tmp_path / "registry"
    profile_id, record = _write_profile(registry_dir)
    registry = ProfileRegistry(registry_dir)

    db_path, photos_dir = _make_db(tmp_path, 3)
    config = {"db_path": str(db_path), "images_path": str(photos_dir)}
    Path(record["config_path"]).write_text(json.dumps(config), encoding="utf-8")

    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    if tree_script is None:
        node = {"id": "date:day:2023-05-17", "label": "2023-05-17", "image_count": 2,
                "query_selector": "date:day:2023-05-17", "children": []}
        tree_script = _tree_body([node])
    (scripts_dir / "tree_tool.py").write_text(tree_script)
    (scripts_dir / "list_images.py").write_text(list_script or _ok_list_script())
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


def test_empty_grid_shows_actionable_message(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, list_script=_empty_list_script())
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17")
    assert response.status_code == 200
    html = response.data.decode()
    assert "No photos yet" in html or "This selection is empty" in html


def test_tree_error_renders_retry_banner(tmp_path):
    app, profile_id, _, _ = _build_app(
        tmp_path,
        list_script=_fail_list_script(),
    )
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17")
    assert response.status_code == 200
    html = response.data.decode()
    assert "Could not load images" in html
    assert "Try again" in html


def test_missing_image_renders_badge_instead_of_broken_img(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    # delete the photo file to make it missing
    photos = tmp_path / "photos"
    for f in photos.rglob("*"):
        if f.is_file():
            f.unlink()
    response = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17")
    assert response.status_code == 200
    html = response.data.decode()
    assert "Missing" in html
    assert '<img src="/images/' not in html


def test_collections_empty_list_shows_hint(tmp_path):
    doc = lambda profile_id: {"schema_version": 1, "uid": 1000, "profile_id": profile_id, "collections": []}
    app, profile_id, _, _ = _build_app(tmp_path, collection_doc=doc)
    client = app.test_client()
    _login(client)
    response = client.get(f"/collections?profile={profile_id}")
    assert response.status_code == 200
    html = response.data.decode()
    assert "No collections yet" in html


def test_grid_loading_overlay_markup_present_on_submit_forms(tmp_path):
    doc = lambda profile_id: {
        "schema_version": 1, "uid": 1000, "profile_id": profile_id,
        "collections": [{"id": "c1", "name": "Favorites", "image_ids": [1, 2]}],
    }
    app, profile_id, _, _ = _build_app(tmp_path, collection_doc=doc)
    client = app.test_client()
    _login(client)
    response = client.get(f"/collections?profile={profile_id}&collection=c1&selected=1,2")
    assert response.status_code == 200
    html = response.data.decode()
    assert "submitting" in html


def test_tree_empty_state_shows_hint(tmp_path):
    empty_tree_script = _tree_body([])
    app, profile_id, _, _ = _build_app(tmp_path, tree_script=empty_tree_script)
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}")
    assert response.status_code == 200
    html = response.data.decode()
    assert "No tree yet" in html
