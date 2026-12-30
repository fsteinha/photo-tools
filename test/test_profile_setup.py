"""Tests for administrator-facing profile setup orchestration."""

import json
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

import pytest

from lib.cli_output import CliToolError
from websrv.profile_registry import (
    ProfileAccessDeniedError,
    ProfileRegistry,
    RegistryNotFoundError,
)
from websrv.profile_setup import (
    ProfileSetupError,
    ProfileSetupRequest,
    ProfileSetupService,
    UnknownSetupUserError,
)
from websrv.profile_tool import ProfileTool


@pytest.fixture
def setup_workspace(tmp_path):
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
    return profile_root, catalog_root, photo_root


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
            "INSERT INTO metadata (key, value) VALUES ('db_version', '1.0')"
        )


def make_service(profile_root, *, is_administrator=None, resolve_users=None):
    if is_administrator is None:
        is_administrator = lambda principal: principal == "admin"
    if resolve_users is None:
        accounts = {"admin": 1000, "viewer": 1001}

        def resolve_users(owner, allowed):
            try:
                return accounts[owner], tuple(accounts[name] for name in allowed)
            except KeyError as error:
                raise UnknownSetupUserError from error

    return ProfileSetupService(
        ProfileTool(profile_root),
        is_administrator=is_administrator,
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


def test_mount_choices_expose_ids_and_kinds_without_mount_roots(setup_workspace):
    profile_root, catalog_root, photo_root = setup_workspace
    service = make_service(profile_root)

    choices = service.list_mount_choices("admin")

    assert [(choice.mount_id, choice.kind) for choice in choices] == [
        ("catalogs", "catalog"),
        ("photos", "photos"),
    ]
    assert all(not hasattr(choice, "root") for choice in choices)
    assert str(catalog_root) not in repr(choices)
    assert str(photo_root) not in repr(choices)


def test_create_new_delegates_once_and_keeps_owner_access_explicit(setup_workspace):
    profile_root, catalog_root, _photo_root = setup_workspace
    service = make_service(profile_root)
    original_provision = service.profile_tool.provision_new_profile
    calls = []

    def provision_once(**kwargs):
        calls.append(kwargs)
        return original_provision(**kwargs)

    service.profile_tool.provision_new_profile = provision_once

    result = service.submit(
        "admin",
        make_request(ProfileSetupService.CREATE_NEW),
    )

    assert result.mode == ProfileSetupService.CREATE_NEW
    assert len(calls) == 1
    assert result.display_name == "Family photos"
    assert uuid.UUID(result.profile_id).version == 4
    record = ProfileRegistry(profile_root).get_accessible(result.profile_id, 1001)
    assert record.owner_uid == 1000
    assert record.allowed_uids == (1001,)
    with pytest.raises(ProfileAccessDeniedError):
        ProfileRegistry(profile_root).get_accessible(result.profile_id, 1000)
    assert ProfileTool(profile_root).inspect_existing(
        "catalogs",
        "family/library.db",
    )["valid"]
    assert Path(record.config_path).is_file()
    assert (catalog_root / "family" / "library.db").is_file()


def test_existing_database_review_and_registration_are_read_only(setup_workspace):
    profile_root, catalog_root, _photo_root = setup_workspace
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

    assert inspection.valid is True
    assert inspection.integrity == "ok"
    assert inspection.schema_version == "1.0"
    assert result.mode == ProfileSetupService.REGISTER_EXISTING
    assert database_path.read_bytes() == original_database
    record = ProfileRegistry(profile_root).get_accessible(result.profile_id, 1001)
    assert Path(record.config_path).is_file()


@pytest.mark.parametrize(
    "database_relative_path",
    ["../outside.db", "/etc/passwd"],
)
def test_invalid_database_path_is_rejected_without_side_effects(
    setup_workspace,
    database_relative_path,
):
    profile_root, catalog_root, _photo_root = setup_workspace
    outside_database = catalog_root.parent / "outside.db"
    request = make_request(
        ProfileSetupService.CREATE_NEW,
        database_relative_path=database_relative_path,
    )

    with pytest.raises(ProfileSetupError) as error:
        make_service(profile_root).submit("admin", request)

    assert error.value.code in {
        "PROFILE_INVALID",
        "PATH_INVALID",
        "PATH_OUTSIDE_MOUNT",
    }
    assert str(catalog_root.parent) not in error.value.message
    assert not outside_database.exists()
    assert not (catalog_root / "family" / "library.db").exists()
    assert not list((profile_root / "configs").glob("*.json"))
    with pytest.raises(RegistryNotFoundError):
        ProfileRegistry(profile_root).list_for_management()


def test_existing_database_schema_failure_does_not_create_profile(setup_workspace):
    profile_root, catalog_root, _photo_root = setup_workspace
    database_path = catalog_root / "family" / "unsupported.db"
    database_path.write_bytes(b"not a supported database")
    original_database = database_path.read_bytes()
    service = make_service(profile_root)

    with pytest.raises(ProfileSetupError) as error:
        service.inspect_existing_database(
            "admin",
            "catalogs",
            "family/unsupported.db",
        )

    assert error.value.code == "DATABASE_INVALID"
    assert "not a supported database" not in error.value.message
    assert database_path.read_bytes() == original_database
    assert not list((profile_root / "configs").glob("*.json"))


def test_administrator_denial_happens_before_user_resolution_or_provisioning(
    setup_workspace,
):
    profile_root, catalog_root, _photo_root = setup_workspace
    resolved = []

    def resolve_users(owner, allowed):
        resolved.append((owner, allowed))
        return 1000, (1001,)

    service = make_service(
        profile_root,
        is_administrator=lambda _principal: False,
        resolve_users=resolve_users,
    )
    with pytest.raises(ProfileSetupError) as error:
        service.submit("ordinary-user", make_request(ProfileSetupService.CREATE_NEW))

    assert error.value.code == "SETUP_FORBIDDEN"
    assert error.value.status_code == 403
    assert resolved == []
    assert not (catalog_root / "family" / "library.db").exists()
    assert not list((profile_root / "configs").glob("*.json"))


def test_confirmation_and_explicit_allowlist_are_required(setup_workspace):
    profile_root, catalog_root, _photo_root = setup_workspace
    service = make_service(profile_root)

    for request in (
        make_request(ProfileSetupService.CREATE_NEW, confirmed=False),
        make_request(ProfileSetupService.CREATE_NEW, allowed_usernames=()),
        make_request(
            ProfileSetupService.CREATE_NEW,
            allowed_usernames=("viewer", "viewer"),
        ),
    ):
        with pytest.raises(ProfileSetupError) as error:
            service.submit("admin", request)
        assert error.value.code in {
            "SETUP_CONFIRMATION_REQUIRED",
            "INVALID_SETUP_REQUEST",
        }

    assert not (catalog_root / "family" / "library.db").exists()
    assert not list((profile_root / "configs").glob("*.json"))


def test_tool_errors_are_mapped_to_safe_setup_messages(setup_workspace, monkeypatch):
    profile_root, _catalog_root, _photo_root = setup_workspace
    service = make_service(profile_root)

    def fail_with_sensitive_diagnostic(**_kwargs):
        raise CliToolError(
            "PROFILE_ROLLBACK_FAILED",
            "Cleanup failed at /private/host/path.",
            4,
        )

    monkeypatch.setattr(
        service.profile_tool,
        "provision_new_profile",
        fail_with_sensitive_diagnostic,
    )
    with pytest.raises(ProfileSetupError) as error:
        service.submit("admin", make_request(ProfileSetupService.CREATE_NEW))

    assert error.value.code == "PROFILE_ROLLBACK_FAILED"
    assert error.value.status_code == 500
    assert "/private/host/path" not in error.value.message
    assert "inspect" in error.value.message


def test_unknown_selected_account_fails_before_profile_provisioning(setup_workspace):
    profile_root, catalog_root, _photo_root = setup_workspace

    def resolve_users(_owner, _allowed):
        raise UnknownSetupUserError

    with pytest.raises(ProfileSetupError) as error:
        make_service(
            profile_root,
            resolve_users=resolve_users,
        ).submit("admin", make_request(ProfileSetupService.CREATE_NEW))

    assert error.value.code == "PROFILE_USER_NOT_FOUND"
    assert not (catalog_root / "family" / "library.db").exists()
    assert not list((profile_root / "configs").glob("*.json"))
