"""Tests for environment-wired production Flask application construction."""

import importlib
import json
import sys

import pytest


def _deployment_environment(tmp_path):
    profile_root = tmp_path / "profiles"
    profile_root.mkdir()
    (profile_root / "configs").mkdir()
    catalogs = tmp_path / "catalogs"
    catalogs.mkdir()
    photos = tmp_path / "photos"
    photos.mkdir()
    collections = tmp_path / "collections"
    collections.mkdir()
    accounts = tmp_path / "accounts"
    accounts.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    (profile_root / "mounts.json").write_text(
        json.dumps({
            "schema_version": 1,
            "mounts": {
                "catalogs": {"kind": "catalog", "root": str(catalogs)},
                "photos": {"kind": "photos", "root": str(photos)},
            },
        }),
        encoding="utf-8",
    )
    return {
        "PHOTO_TOOLS_PROFILE_ROOT": str(profile_root),
        "PHOTO_TOOLS_COLLECTIONS_ROOT": str(collections),
        "PHOTO_TOOLS_ACCOUNT_ROOT": str(accounts),
        "PHOTO_TOOLS_HOME_ROOT": str(home),
        "PHOTO_TOOLS_CATALOG_ROOT": str(catalogs),
        "PHOTO_TOOLS_PHOTO_ROOT": str(photos),
        "PHOTO_TOOLS_STRICT_HTTPS": "false",
    }


def test_wsgi_creates_authenticated_routes_from_explicit_deployment_paths(
    tmp_path,
    monkeypatch,
):
    environment = _deployment_environment(tmp_path)
    for key, value in environment.items():
        monkeypatch.setenv(key, value)
    sys.modules.pop("websrv.wsgi", None)
    wsgi = importlib.import_module("websrv.wsgi")

    app = wsgi.create_deployment_app(environment)
    assert app.extensions["profile_registry"].directory == (
        tmp_path / "profiles"
    )
    assert app.extensions["setup_service"] is not None
    assert app.test_client().get("/healthz").get_json() == {"status": "ok"}


def test_wsgi_fails_closed_when_mount_inventory_disagrees_with_deployment(
    tmp_path,
    monkeypatch,
):
    environment = _deployment_environment(tmp_path)
    environment["PHOTO_TOOLS_PHOTO_ROOT"] = str(tmp_path / "other-photos")
    (tmp_path / "other-photos").mkdir()
    for key, value in environment.items():
        monkeypatch.setenv(key, value)
    sys.modules.pop("websrv.wsgi", None)

    with pytest.raises(RuntimeError, match="mount inventory"):
        importlib.import_module("websrv.wsgi")
