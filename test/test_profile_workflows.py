"""Integration tests for complete profile setup and readiness workflows."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

import websrv.profile_registry as profile_registry_module
import websrv.profile_tool as profile_tool_module
from lib.version import CURRENT_VERSION, KEY_DB_VERSION
from websrv.profile_config_guard import (
    ProfileConfigGuard,
    ProfileConfigState,
)
from websrv.profile_registry import (
    ProfileAccessDeniedError,
    ProfileRegistry,
    RegistryNotFoundError,
)
from websrv.profile_setup import (
    ProfileSetupError,
    ProfileSetupRequest,
    ProfileSetupService,
)
from websrv.profile_tool import ProfileTool


@pytest.fixture
def workflow_workspace(tmp_path, monkeypatch):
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
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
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
            "INSERT INTO metadata (key, value) VALUES (?, ?)",
            (KEY_DB_VERSION, CURRENT_VERSION),
        )


def make_service(profile_root):
    accounts = {"admin": 1000, "viewer": 1001}

    def resolve_users(owner, allowed):
        return accounts[owner], tuple(accounts[username] for username in allowed)

    return ProfileSetupService(
        ProfileTool(profile_root),
        is_administrator=lambda principal: principal == "admin",
        resolve_users=resolve_users,
    )


def make_request(mode, **overrides):
    values = {
        "mode": mode,
        "display_name": "Family photos",
        "catalog_mount_id": "catalogs",
        "database_relative_path": "family/library.db",
        "photo_mount_id": "photos",
        "photo_root_relative_path": "family",
        "owner_username": "admin",
        "allowed_usernames": ("viewer",),
        "confirmed": True,
    }
    values.update(overrides)
    return ProfileSetupRequest(**values)


def assert_no_default_files(tmp_path):
    assert not (tmp_path / "cpig_database.db").exists()
    assert not (tmp_path / "home" / ".config" / "photo-tools" / "config.json").exists()


def assert_registry_missing(profile_root):
    with pytest.raises(RegistryNotFoundError):
        ProfileRegistry(profile_root).list_for_management()


def test_create_new_setup_resolves_to_ready_with_explicit_access(
    workflow_workspace,
):
    profile_root, catalog_root, _photo_root, tmp_path = workflow_workspace
    service = make_service(profile_root)

    result = service.submit(
        "admin",
        make_request(ProfileSetupService.CREATE_NEW),
    )

    registry = ProfileRegistry(profile_root)
    profile = registry.get_accessible(result.profile_id, 1001)
    assert profile.owner_uid == 1000
    assert profile.allowed_uids == (1001,)
    with pytest.raises(ProfileAccessDeniedError):
        registry.get_accessible(result.profile_id, 1000)
    assert Path(profile.config_path).is_file()
    assert (catalog_root / "family" / "library.db").is_file()

    readiness = ProfileConfigGuard(profile_root).resolve_profile(
        1001,
        result.profile_id,
    )
    assert readiness.state == ProfileConfigState.READY
    assert readiness.schema_version == CURRENT_VERSION
    assert_no_default_files(tmp_path)


def test_create_new_setup_uses_photo_mount_root_when_relative_path_is_empty(
    workflow_workspace,
):
    profile_root, catalog_root, photo_root, _tmp_path = workflow_workspace
    result = make_service(profile_root).submit(
        "admin",
        make_request(
            ProfileSetupService.CREATE_NEW,
            photo_root_relative_path="",
        ),
    )

    profile = ProfileRegistry(profile_root).get_accessible(result.profile_id, 1001)
    assert profile.photo_root_relative_path == ""
    assert (catalog_root / "family" / "library.db").is_file()
    readiness = ProfileConfigGuard(profile_root).resolve_profile(
        1001,
        result.profile_id,
    )
    assert readiness.state == ProfileConfigState.READY
    assert photo_root.is_dir()


def test_existing_database_registration_stays_read_only_and_resolves_ready(
    workflow_workspace,
):
    profile_root, catalog_root, _photo_root, tmp_path = workflow_workspace
    database_path = catalog_root / "family" / "library.db"
    create_database(database_path)
    original_database = database_path.read_bytes()
    service = make_service(profile_root)

    inspection = service.inspect_existing_database(
        "admin",
        "catalogs",
        "family/library.db",
    )
    result = service.submit(
        "admin",
        make_request(ProfileSetupService.REGISTER_EXISTING),
    )

    profile = ProfileRegistry(profile_root).get_accessible(
        result.profile_id,
        1001,
    )
    assert inspection.valid is True
    assert database_path.read_bytes() == original_database
    assert Path(profile.config_path).is_file()
    with pytest.raises(ProfileAccessDeniedError):
        ProfileRegistry(profile_root).get_accessible(result.profile_id, 1000)

    readiness = ProfileConfigGuard(profile_root).resolve_profile(
        1001,
        result.profile_id,
    )
    assert readiness.state == ProfileConfigState.READY
    assert readiness.schema_version == CURRENT_VERSION
    assert_no_default_files(tmp_path)


def test_missing_photo_root_error_names_its_mount_relative_path(
    workflow_workspace,
):
    profile_root, _catalog_root, photo_root, _tmp_path = workflow_workspace
    (photo_root / "family").rmdir()

    with pytest.raises(ProfileSetupError) as error:
        make_service(profile_root).submit(
            "admin",
            make_request(ProfileSetupService.CREATE_NEW),
        )

    assert error.value.code == "PHOTO_ROOT_NOT_FOUND"
    assert "photo-root path 'family'" in error.value.message
    assert str(photo_root) not in error.value.message


@pytest.mark.parametrize(
    ("field", "path", "expected_message"),
    [
        (
            "database_relative_path",
            "/tmp/library.db",
            "database_relative_path must be a normalized path relative to its mount.",
        ),
        (
            "photo_root_relative_path",
            ".",
            "photo_root_relative_path may be empty to use the mount root; otherwise "
            "it must not contain empty, dot, or parent components.",
        ),
        (
            "photo_root_relative_path",
            "family/../family",
            "photo_root_relative_path may be empty to use the mount root; otherwise "
            "it must not contain empty, dot, or parent components.",
        ),
    ],
)
def test_invalid_mount_relative_path_error_identifies_field(
    workflow_workspace,
    field,
    path,
    expected_message,
):
    profile_root, _catalog_root, _photo_root, _tmp_path = workflow_workspace

    with pytest.raises(ProfileSetupError) as error:
        make_service(profile_root).submit(
            "admin",
            make_request(ProfileSetupService.CREATE_NEW, **{field: path}),
        )

    assert error.value.code == "PROFILE_INVALID"
    assert error.value.message == expected_message


def test_database_read_permission_failure_leaves_no_setup_artifacts(
    workflow_workspace,
    monkeypatch,
):
    profile_root, catalog_root, _photo_root, tmp_path = workflow_workspace
    database_path = catalog_root / "family" / "library.db"
    create_database(database_path)
    original_database = database_path.read_bytes()
    original_access = profile_tool_module.os.access

    def deny_database_read(path, mode, *args, **kwargs):
        if Path(path) == database_path and mode & os.R_OK:
            return False
        return original_access(path, mode, *args, **kwargs)

    monkeypatch.setattr(profile_tool_module.os, "access", deny_database_read)

    with pytest.raises(ProfileSetupError) as error:
        make_service(profile_root).inspect_existing_database(
            "admin",
            "catalogs",
            "family/library.db",
        )

    assert error.value.code == "DATABASE_UNREADABLE"
    assert error.value.status_code == 500
    assert str(catalog_root) not in error.value.message
    assert database_path.read_bytes() == original_database
    assert not (profile_root / "configs").exists()
    assert_registry_missing(profile_root)
    assert_no_default_files(tmp_path)


def test_database_target_permission_failure_precedes_artifact_creation(
    workflow_workspace,
    monkeypatch,
):
    profile_root, catalog_root, _photo_root, tmp_path = workflow_workspace
    database_parent = catalog_root / "family"
    database_path = database_parent / "library.db"
    original_access = profile_tool_module.os.access

    def deny_database_parent(path, mode, *args, **kwargs):
        if Path(path) == database_parent and mode == (os.W_OK | os.X_OK):
            return False
        return original_access(path, mode, *args, **kwargs)

    monkeypatch.setattr(profile_tool_module.os, "access", deny_database_parent)

    with pytest.raises(ProfileSetupError) as error:
        make_service(profile_root).submit(
            "admin",
            make_request(ProfileSetupService.CREATE_NEW),
        )

    assert error.value.code == "DATABASE_NOT_WRITABLE"
    assert error.value.status_code == 500
    assert "UID/GID 10001" in error.value.message
    assert str(catalog_root) not in error.value.message
    assert not database_path.exists()
    assert not (profile_root / "configs").exists()
    assert_registry_missing(profile_root)
    assert_no_default_files(tmp_path)


@pytest.mark.parametrize(
    ("mode", "database_relative_path"),
    [
        (ProfileSetupService.CREATE_NEW, "family/new.db"),
        (ProfileSetupService.REGISTER_EXISTING, "family/existing.db"),
    ],
)
def test_registry_permission_failure_preserves_previous_state_and_rolls_back(
    workflow_workspace,
    monkeypatch,
    mode,
    database_relative_path,
):
    profile_root, catalog_root, _photo_root, tmp_path = workflow_workspace
    service = make_service(profile_root)
    baseline = service.submit(
        "admin",
        make_request(
            ProfileSetupService.CREATE_NEW,
            display_name="Baseline profile",
            database_relative_path="family/baseline.db",
        ),
    )
    registry = ProfileRegistry(profile_root)
    original_snapshot = registry.registry_path.read_bytes()
    baseline_profile = registry.get_accessible(baseline.profile_id, 1001)

    attempted_database = catalog_root / database_relative_path
    original_database = None
    if mode == ProfileSetupService.REGISTER_EXISTING:
        create_database(attempted_database)
        original_database = attempted_database.read_bytes()
        service.inspect_existing_database(
            "admin",
            "catalogs",
            database_relative_path,
        )

    attempted_profile_ids = []
    original_publish = service.profile_tool._publish_provisioned_profile

    def capture_attempted_profile(profile):
        attempted_profile_ids.append(profile.profile_id)
        return original_publish(profile)

    monkeypatch.setattr(
        service.profile_tool,
        "_publish_provisioned_profile",
        capture_attempted_profile,
    )

    def deny_registry_replace(_source, _destination):
        raise PermissionError("simulated registry write denial")

    monkeypatch.setattr(
        profile_registry_module.os,
        "replace",
        deny_registry_replace,
    )
    with pytest.raises(ProfileSetupError) as error:
        service.submit(
            "admin",
            make_request(
                mode,
                database_relative_path=database_relative_path,
            ),
        )

    assert error.value.code == "PROFILE_STORAGE_UNAVAILABLE"
    assert error.value.status_code == 500
    assert registry.registry_path.read_bytes() == original_snapshot
    assert registry.get_accessible(baseline.profile_id, 1001) == baseline_profile
    assert list(
        registry.config_directory.glob("*.json")
    ) == [Path(baseline_profile.config_path)]
    assert not list(profile_root.glob(".registry-*.tmp"))
    assert len(attempted_profile_ids) == 1
    assert ProfileConfigGuard(profile_root).resolve_profile(
        1001,
        attempted_profile_ids[0],
    ).state == ProfileConfigState.PROFILE_UNAVAILABLE
    assert not Path(
        registry.config_directory / f"{attempted_profile_ids[0]}.json"
    ).exists()
    if mode == ProfileSetupService.CREATE_NEW:
        assert not attempted_database.exists()
    else:
        assert attempted_database.read_bytes() == original_database
    assert_no_default_files(tmp_path)
