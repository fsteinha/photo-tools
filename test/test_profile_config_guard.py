"""Tests for first-run and profile-config readiness checks."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from lib.config import Config
from lib.version import CURRENT_VERSION, KEY_DB_VERSION, TABLE_METADATA
from websrv.profile_config_guard import (
    ProfileConfigGuard,
    ProfileConfigGuardError,
    ProfileConfigState,
)
from websrv.profile_registry import ProfileRegistry
from websrv.profile_tool import ProfileTool


@pytest.fixture
def guard_workspace(tmp_path, monkeypatch):
    profile_root = tmp_path / "profile-state"
    catalog_root = tmp_path / "catalogs"
    photo_root = tmp_path / "photos"
    profile_root.mkdir()
    catalog_root.mkdir()
    photo_root.mkdir()
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    (profile_root / "mounts.json").write_text(
        json.dumps({
            "schema_version": 1,
            "mounts": {
                "catalogs": {"kind": "catalog", "root": str(catalog_root)},
                "photos": {"kind": "photos", "root": str(photo_root)},
            },
        }),
        encoding="utf-8",
    )
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    return profile_root, catalog_root, photo_root, tmp_path


def create_database(path):
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "CREATE TABLE images ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "md5_hash TEXT,"
            "image_hash TEXT,"
            "path TEXT UNIQUE,"
            "creation_date TEXT,"
            "tags TEXT)"
        )
        connection.execute(
            "CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)"
        )
        connection.execute(
            f"INSERT INTO metadata (key, value) VALUES (?, ?)",
            (KEY_DB_VERSION, CURRENT_VERSION),
        )


def register_profile(profile_root, **overrides):
    values = {
        "display_name": "Family photos",
        "owner_uid": 1000,
        "allowed_uids": [1000],
        "catalog_mount_id": "catalogs",
        "database_relative_path": "family/library.db",
        "photo_mount_id": "photos",
        "photo_root_relative_path": "family",
    }
    values.update(overrides)
    return ProfileRegistry(profile_root).register_profile(**values)


def setup_ready_profile(profile_root, catalog_root):
    database_path = catalog_root / "family" / "library.db"
    create_database(database_path)
    profile = register_profile(profile_root)
    tool = ProfileTool(profile_root)
    tool.create_config(profile.profile_id)
    return profile


def test_missing_registry_is_setup_required_without_creating_files(
    guard_workspace,
    monkeypatch,
):
    profile_root, _catalog_root, _photo_root, tmp_path = guard_workspace
    monkeypatch.setattr(
        Config,
        "ensure_file",
        lambda _self: pytest.fail("The guard must not create a default config."),
    )
    guard = ProfileConfigGuard(profile_root)

    state = guard.registry_state()
    user_state = guard.profiles_for_user(1000)

    assert state.state == ProfileConfigState.SETUP_REQUIRED
    assert state.reason == "registry_missing"
    assert user_state.state == ProfileConfigState.NO_ACCESSIBLE_PROFILE
    assert not guard.registry.registry_path.exists()
    assert not (tmp_path / ".config" / "photo-tools" / "config.json").exists()
    assert not (tmp_path / "cpig_database.db").exists()


def test_empty_registry_is_setup_required_without_config_creation(guard_workspace):
    profile_root, _catalog_root, _photo_root, _tmp_path = guard_workspace
    ProfileRegistry(profile_root)._write_snapshot({})

    state = ProfileConfigGuard(profile_root).registry_state()

    assert state.state == ProfileConfigState.SETUP_REQUIRED
    assert state.reason == "registry_empty"
    assert not (profile_root / "configs").exists()


def test_invalid_registry_is_not_misreported_as_first_run(guard_workspace):
    profile_root, _catalog_root, _photo_root, _tmp_path = guard_workspace
    (profile_root / "registry.json").write_text("{", encoding="utf-8")

    with pytest.raises(ProfileConfigGuardError) as error:
        ProfileConfigGuard(profile_root).registry_state()

    assert error.value.code == "REGISTRY_INVALID"
    assert error.value.status_code == 500


def test_no_accessible_profiles_does_not_expose_global_profile_data(
    guard_workspace,
):
    profile_root, _catalog_root, _photo_root, _tmp_path = guard_workspace
    profile = register_profile(profile_root, allowed_uids=[1000])

    state = ProfileConfigGuard(profile_root).profiles_for_user(2000)

    assert state.state == ProfileConfigState.NO_ACCESSIBLE_PROFILE
    assert state.profiles == ()
    assert profile.profile_id not in repr(state)


def test_accessible_profile_list_contains_only_safe_choice_fields(guard_workspace):
    profile_root, _catalog_root, _photo_root, _tmp_path = guard_workspace
    profile = register_profile(profile_root)

    state = ProfileConfigGuard(profile_root).profiles_for_user(1000)

    assert state.state == ProfileConfigState.PROFILES_AVAILABLE
    assert tuple(
        (choice.profile_id, choice.display_name) for choice in state.profiles
    ) == ((profile.profile_id, profile.display_name),)
    assert not hasattr(state.profiles[0], "config_path")


def test_unknown_and_unauthorized_profiles_are_indistinguishable(
    guard_workspace,
):
    profile_root, _catalog_root, _photo_root, _tmp_path = guard_workspace
    profile = register_profile(profile_root, allowed_uids=[1000])
    calls = []

    def unused_profile_tool(_profile_root):
        calls.append(_profile_root)
        pytest.fail("Access must be checked before config lookup.")

    guard = ProfileConfigGuard(profile_root, unused_profile_tool)
    unauthorized = guard.resolve_profile(2000, profile.profile_id)
    unknown = guard.resolve_profile(
        2000,
        "81a38d19-3bba-4c0b-9587-6d6a76a1f5cf",
    )

    assert unauthorized == unknown
    assert unauthorized.state == ProfileConfigState.PROFILE_UNAVAILABLE
    assert calls == []


def test_missing_config_is_detected_before_loading_or_default_creation(
    guard_workspace,
    monkeypatch,
):
    profile_root, _catalog_root, _photo_root, tmp_path = guard_workspace
    profile = register_profile(profile_root)
    monkeypatch.setattr(
        Config,
        "ensure_file",
        lambda _self: pytest.fail("The guard must not create a default config."),
    )
    tool_calls = []

    def unused_profile_tool(_profile_root):
        tool_calls.append(_profile_root)
        pytest.fail("A missing config must be detected before config loading.")

    result = ProfileConfigGuard(
        profile_root,
        unused_profile_tool,
    ).resolve_profile(1000, profile.profile_id)

    assert result.state == ProfileConfigState.PROFILE_CONFIG_MISSING
    assert tool_calls == []
    assert not Path(profile.config_path).exists()
    assert not (tmp_path / ".config" / "photo-tools" / "config.json").exists()
    assert not (tmp_path / "cpig_database.db").exists()


def test_symlink_config_fails_closed_before_config_loading(guard_workspace):
    profile_root, _catalog_root, _photo_root, tmp_path = guard_workspace
    profile = register_profile(profile_root)
    configs = profile_root / "configs"
    configs.mkdir()
    outside_config = tmp_path / "outside.json"
    outside_config.write_text("{}", encoding="utf-8")
    Path(profile.config_path).symlink_to(outside_config)
    tool_calls = []

    def unused_profile_tool(_profile_root):
        tool_calls.append(_profile_root)
        pytest.fail("A symlink config must not be loaded.")

    result = ProfileConfigGuard(
        profile_root,
        unused_profile_tool,
    ).resolve_profile(1000, profile.profile_id)

    assert result.state == ProfileConfigState.PROFILE_CONFIG_INVALID
    assert tool_calls == []
    assert outside_config.read_text(encoding="utf-8") == "{}"


def test_non_regular_config_fails_closed_before_config_loading(guard_workspace):
    profile_root, _catalog_root, _photo_root, _tmp_path = guard_workspace
    profile = register_profile(profile_root)
    config_path = Path(profile.config_path)
    config_path.parent.mkdir()
    config_path.mkdir()
    tool_calls = []

    def unused_profile_tool(_profile_root):
        tool_calls.append(_profile_root)
        pytest.fail("A non-regular config must not be loaded.")

    result = ProfileConfigGuard(
        profile_root,
        unused_profile_tool,
    ).resolve_profile(1000, profile.profile_id)

    assert result.state == ProfileConfigState.PROFILE_CONFIG_INVALID
    assert tool_calls == []


def test_invalid_config_is_reported_without_default_fallback(guard_workspace):
    profile_root, catalog_root, _photo_root, tmp_path = guard_workspace
    profile = register_profile(profile_root)
    config_path = Path(profile.config_path)
    config_path.parent.mkdir()
    config_path.write_text("{", encoding="utf-8")
    create_database(catalog_root / "family" / "library.db")

    result = ProfileConfigGuard(profile_root).resolve_profile(
        1000,
        profile.profile_id,
    )

    assert result.state == ProfileConfigState.PROFILE_CONFIG_INVALID
    assert not (tmp_path / ".config" / "photo-tools" / "config.json").exists()
    assert not (tmp_path / "cpig_database.db").exists()


def test_valid_accessible_profile_is_loaded_from_its_registered_config(
    guard_workspace,
    monkeypatch,
):
    profile_root, catalog_root, _photo_root, tmp_path = guard_workspace
    profile = setup_ready_profile(profile_root, catalog_root)
    monkeypatch.setattr(
        Config,
        "ensure_file",
        lambda _self: pytest.fail("The guard must not create a default config."),
    )

    result = ProfileConfigGuard(profile_root).resolve_profile(
        1000,
        profile.profile_id,
    )

    assert result.state == ProfileConfigState.READY
    assert result.profile.profile_id == profile.profile_id
    assert result.profile.config_path == profile.config_path
    assert result.schema_version == CURRENT_VERSION
    assert not (tmp_path / ".config" / "photo-tools" / "config.json").exists()


def test_missing_mount_inventory_is_an_operational_error_not_first_run(
    guard_workspace,
):
    profile_root, catalog_root, _photo_root, _tmp_path = guard_workspace
    profile = setup_ready_profile(profile_root, catalog_root)
    (profile_root / "mounts.json").unlink()

    with pytest.raises(ProfileConfigGuardError) as error:
        ProfileConfigGuard(profile_root).resolve_profile(1000, profile.profile_id)

    assert error.value.code == "MOUNT_INVENTORY_NOT_FOUND"
    assert error.value.status_code == 500
