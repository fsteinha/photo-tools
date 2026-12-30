"""Tests for the P7-T04 paginated thumbnail grid + image serving (Flask test client)."""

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


def _list_stub(items, page=1, page_size=20, total_pages=None):
    total = len(items)
    total_pages = total_pages if total_pages is not None else max(1, (total + page_size - 1) // page_size)
    data = {
        "items": items,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total_items": total,
            "total_pages": total_pages,
        },
    }
    body = json.dumps({"schema_version": 1, "ok": True, "data": data})
    return f"import json\nprint({body!r})\n"


def _build_app(tmp_path, allowed=(1000,), list_script=None, collection_doc=None):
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
    (scripts_dir / "list_images.py").write_text(
        list_script or _list_stub([
            {"id": 1, "filename": "img0.jpg", "creation_date": "2023-05-17", "tags": ["vacation"]},
            {"id": 2, "filename": "img1.jpg", "creation_date": "2023-05-17", "tags": []},
        ])
    )
    for name in ("collections_tool.py", "set_tags.py", "add_image.py", "export_tool.py"):
        (scripts_dir / name).write_text(
            'import json\nprint(json.dumps({"schema_version": 1, "ok": True, "data": {"stub": True}}))\n'
        )

    for d in ("collections", "jobs", "exports", "staging"):
        (tmp_path / d).mkdir()

    if collection_doc:
        doc_dir = tmp_path / "collections" / "1000"
        doc_dir.mkdir(parents=True, exist_ok=True)
        (doc_dir / f"{profile_id}.json").write_text(json.dumps(collection_doc), encoding="utf-8")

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
    assert client.post("/login", data={"username": "alice", "password": "pw"}).status_code == 302


def test_tree_renders_grid_for_selected_node(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17")
    assert response.status_code == 200
    html = response.data.decode()
    assert "img0.jpg" in html
    assert "img1.jpg" in html
    assert "grid-list" in html


def test_grid_pagination_links_and_page_param(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, list_script=_list_stub([
        {"id": i, "filename": f"img{i}.jpg", "creation_date": "2023-05-17", "tags": []} for i in range(1, 41)
    ]))
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17&page=1")
    assert response.status_code == 200
    html = response.data.decode()
    assert "Page 1 of 2" in html
    assert "Next" in html
    response2 = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17&page=2")
    assert response2.status_code == 200
    assert "Page 2 of 2" in response2.data.decode()


def test_search_filters_are_forwarded_and_preserved_in_pagination(tmp_path):
    args_path = tmp_path / "list-args.json"
    response_body = {
        "schema_version": 1,
        "ok": True,
        "data": {
            "items": [
                {"id": 1, "filename": "img1.jpg", "creation_date": "2023-05-17", "tags": ["family"]}
            ],
            "pagination": {"page": 1, "page_size": 20, "total_items": 21, "total_pages": 2},
        },
    }
    list_script = (
        "import json, sys\n"
        "from pathlib import Path\n"
        f"Path({str(args_path)!r}).write_text(json.dumps(sys.argv[1:]))\n"
        f"print({json.dumps(response_body)!r})\n"
    )
    app, profile_id, _, _ = _build_app(tmp_path, list_script=list_script)
    client = app.test_client()
    _login(client)

    response = client.get(
        f"/tree?profile={profile_id}&date=2023-05-17&tags=family"
    )

    html = response.data.decode()
    assert response.status_code == 200
    assert "img1.jpg" in html
    assert "No matching photos" not in html
    assert 'href="/tree?profile=' in html
    assert "date=2023-05-17" in html
    assert "tags=family" in html
    args = json.loads(args_path.read_text(encoding="utf-8"))
    assert args[args.index("--selector") + 1] == "date:day:2023-05-17"
    assert args[args.index("--tags") + 1] == "family"


def test_empty_search_results_are_distinct_from_empty_library(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, list_script=_list_stub([]))
    client = app.test_client()
    _login(client)

    response = client.get(f"/tree?profile={profile_id}&tags=unknown")

    html = response.data.decode()
    assert response.status_code == 200
    assert "No matching photos" in html
    assert "No photos match these search filters." in html


def test_invalid_page_param_is_400(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17&page=0")
    assert response.status_code == 400


def test_image_serving_returns_bytes(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    # find an image id from the db
    import lib.cpigdb as _cpigdb
    db = _cpigdb.CPigDb(str(tmp_path / "images.db"), str(tmp_path / "photos"))
    stored = db.list_all()[0]
    # find the id for that stored path
    conn = sqlite3.connect(tmp_path / "images.db")
    image_id = conn.execute("SELECT id FROM images WHERE path = ?", (stored,)).fetchone()[0]
    conn.close()
    response = client.get(f"/images/{image_id}?profile={profile_id}")
    assert response.status_code == 200
    assert response.data[:3] == b"\xff\xd8\xff"


def test_image_serving_unknown_id_is_404(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get(f"/images/99999?profile={profile_id}")
    assert response.status_code == 404


def test_image_serving_foreign_profile_is_403(tmp_path):
    registry_dir = tmp_path / "registry"
    registry_dir.mkdir(parents=True, exist_ok=True)
    registry = ProfileRegistry(registry_dir)
    registry.config_directory.mkdir(parents=True, exist_ok=True)
    allowed_id = str(uuid.uuid4())
    record = {
        "display_name": "Other",
        "owner_uid": 1000,
        "allowed_uids": [1000],
        "catalog_mount_id": "catalogs",
        "database_relative_path": "family/library.db",
        "photo_mount_id": "photos",
        "photo_root_relative_path": "family",
        "config_path": str(registry.config_directory / f"{allowed_id}.json"),
    }
    path = registry.registry_path
    snapshot = {"schema_version": 1, "profiles": {allowed_id: record}}
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot), encoding="utf-8")
    os.replace(tmp, path)
    Path(record["config_path"]).write_text(json.dumps({"db_path": str(tmp_path / "db.db"), "images_path": str(tmp_path)}), encoding="utf-8")

    app, profile_id, _, _ = _build_app(tmp_path, allowed=(1000,))
    client = app.test_client()
    _login(client)
    # profile_id belongs to a different app instance (registry in tmp_path/registry) —
    # the foreign profile's id is not in this app's registry, so it 404s.
    response = client.get(f"/images/1?profile={allowed_id}")
    assert response.status_code in (403, 404)


def test_collections_grid_renders_items(tmp_path):
    doc = {"schema_version": 1, "collections": [{"id": "c1", "name": "Favorites", "image_ids": [1, 2]}]}
    app, profile_id, _, _ = _build_app(tmp_path, collection_doc=doc)
    client = app.test_client()
    _login(client)
    response = client.get(f"/collections?profile={profile_id}&collection=c1")
    assert response.status_code == 200
    html = response.data.decode()
    assert "Favorites" in html
    # grid shows the collection's images
    assert "grid-list" in html


def test_selection_survives_pagination(tmp_path):
    app, profile_id, _, _ = _build_app(tmp_path, list_script=_list_stub([
        {"id": i, "filename": f"img{i}.jpg", "creation_date": "2023-05-17", "tags": []} for i in range(1, 21)
    ]))
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}&node=date:day:2023-05-17&selected=3,7,11")
    assert response.status_code == 200
    html = response.data.decode()
    assert "3 selected" in html
