"""Tests for the P7-T03 date tree browser and collections list (Flask test client)."""

import json
import os
import sys
import uuid

import pytest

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
    path = registry.registry_path
    snapshot = {"schema_version": 1, "profiles": {}}
    if path.exists():
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    snapshot["profiles"][profile_id] = record
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(snapshot, sort_keys=True), encoding="utf-8")
    os.replace(tmp, path)
    os.chmod(path, 0o600)
    return profile_id


TREE_NODES = [
    {
        "id": "date:year:2025",
        "label": "2025",
        "image_count": 4,
        "query_selector": "date:year:2025",
        "children": [
            {
                "id": "date:month:2025-03",
                "label": "March 2025",
                "image_count": 2,
                "query_selector": "date:month:2025-03",
                "children": [
                    {
                        "id": "date:day:2025-03-04",
                        "label": "2025-03-04",
                        "image_count": 1,
                        "query_selector": "date:day:2025-03-04",
                        "children": [],
                    }
                ],
            }
        ],
        "has_children": True,
        "child_count": 1,
    }
]


def _tree_stub(nodes, ok=True):
    if ok:
        body = json.dumps({"schema_version": 1, "ok": True, "data": {"strategy": "date", "nodes": nodes}})
    else:
        body = json.dumps({"schema_version": 1, "ok": False, "error": {"code": "TREE_FAILED", "message": "Tree tool exploded."}})
    return f"import json\nprint({body!r})\n"


def _build_app(tmp_path, allowed=(1000,), tree_script=None, collection_doc=None):
    registry_dir = tmp_path / "registry"
    profile_id = _write_profile(registry_dir, allowed=allowed)
    registry = ProfileRegistry(registry_dir)

    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    for name in ("list_images.py", "collections_tool.py", "set_tags.py", "add_image.py", "export_tool.py"):
        (scripts_dir / name).write_text(
            'import json\nprint(json.dumps({"schema_version": 1, "ok": True, "data": {"stub": True}}))\n'
        )
    tree_content = _tree_stub(TREE_NODES) if tree_script is None else tree_script
    (scripts_dir / "tree_tool.py").write_text(tree_content)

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
    return app, profile_id


def _login(client):
    assert client.post("/login", data={"username": "alice", "password": "pw"}).status_code == 302


def test_tree_renders_nodes(tmp_path):
    app, profile_id = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}")
    assert response.status_code == 200
    html = response.data.decode()
    assert "2025" in html
    # Year node starts collapsed; its children are not rendered until expanded.
    assert "March 2025" not in html


def test_tree_selecting_month_expands_ancestors(tmp_path):
    app, profile_id = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}&node=date:month:2025-03")
    assert response.status_code == 200
    html = response.data.decode()
    # Ancestor year expanded, month selected, day visible.
    assert "date:year:2025" in html
    assert "2025-03-04" in html
    assert "March 2025" in html


def test_tree_invalid_selector_fails_closed(tmp_path):
    app, profile_id = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}&node=date:year:2099")
    assert response.status_code == 400


def test_tree_bad_strategy_fails_closed(tmp_path):
    app, profile_id = _build_app(tmp_path)
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}&strategy=bogus")
    assert response.status_code == 400


def test_tree_tool_failure_renders_error_panel(tmp_path):
    app, profile_id = _build_app(tmp_path, tree_script=_tree_stub(None, ok=False))
    client = app.test_client()
    _login(client)
    response = client.get(f"/tree?profile={profile_id}")
    assert response.status_code == 200
    html = response.data.decode()
    assert "Tree unavailable" in html or "tree tool failed" in html.lower() or "Tree tool exploded" in html.lower()


def test_collections_page_lists_collections(tmp_path):
    doc = {
        "schema_version": 1,
        "collections": [
            {"id": "c1", "name": "Favorites", "image_ids": [1, 2, 3]},
            {"id": "c2", "name": "Empty", "image_ids": []},
        ],
    }
    app, profile_id = _build_app(tmp_path, collection_doc=doc)
    client = app.test_client()
    _login(client)
    response = client.get(f"/collections?profile={profile_id}")
    assert response.status_code == 200
    html = response.data.decode()
    assert "Favorites" in html
    assert "Empty" in html
    assert "3" in html  # member count


def test_collections_page_selects_collection(tmp_path):
    doc = {"schema_version": 1, "collections": [{"id": "c1", "name": "Favorites", "image_ids": [1, 2]}]}
    app, profile_id = _build_app(tmp_path, collection_doc=doc)
    client = app.test_client()
    _login(client)
    response = client.get(f"/collections?profile={profile_id}&collection=c1")
    assert response.status_code == 200
    html = response.data.decode()
    assert "Favorites" in html
    assert "2 photos" in html


def test_collections_page_unknown_collection_fails_closed(tmp_path):
    doc = {"schema_version": 1, "collections": [{"id": "c1", "name": "Favorites", "image_ids": []}]}
    app, profile_id = _build_app(tmp_path, collection_doc=doc)
    client = app.test_client()
    _login(client)
    response = client.get(f"/collections?profile={profile_id}&collection=nope")
    assert response.status_code == 400
