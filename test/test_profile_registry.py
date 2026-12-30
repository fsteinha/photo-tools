"""Tests for persistent profile registry validation and UID access control."""
import json
import stat
import uuid

import pytest

from websrv import profile_registry as registry_module
from websrv.profile_registry import (
    ProfileAccessDeniedError,
    ProfileNotFoundError,
    ProfileRegistry,
    RegistryNotFoundError,
    RegistryStorageError,
    RegistryValidationError,
)


def register_profile(registry, **overrides):
    values = {
        "display_name": "Family photos",
        "owner_uid": 2000,
        "allowed_uids": [1000],
        "catalog_mount_id": "catalogs",
        "database_relative_path": "family/library.db",
        "photo_mount_id": "photos",
        "photo_root_relative_path": "family",
    }
    values.update(overrides)
    return registry.register_profile(**values)


def profile_document(directory, profile_id=None, **overrides):
    profile_id = profile_id or str(uuid.uuid4())
    record = {
        "display_name": "Family photos",
        "owner_uid": 1000,
        "allowed_uids": [1000],
        "catalog_mount_id": "catalogs",
        "database_relative_path": "family/library.db",
        "photo_mount_id": "photos",
        "photo_root_relative_path": "family",
        "config_path": str(directory / "configs" / f"{profile_id}.json"),
    }
    record.update(overrides)
    return profile_id, record


def test_missing_registry_is_distinct_and_load_does_not_create_files(tmp_path):
    registry = ProfileRegistry(tmp_path)

    with pytest.raises(RegistryNotFoundError):
        registry.list_accessible(1000)

    assert list(tmp_path.iterdir()) == []


def test_register_profile_persists_and_filters_by_explicit_uid_allowlist(tmp_path):
    registry = ProfileRegistry(tmp_path)

    profile = register_profile(registry)

    assert uuid.UUID(profile.profile_id).version == 4
    assert profile.config_path == str(
        tmp_path / "configs" / f"{profile.profile_id}.json"
    )
    assert registry.get_accessible(profile.profile_id, 1000) == profile
    assert registry.list_accessible(1000) == (profile,)
    assert registry.list_for_management() == (profile,)
    assert registry.list_accessible(2000) == ()
    with pytest.raises(ProfileAccessDeniedError):
        registry.get_accessible(profile.profile_id, 2000)
    with pytest.raises(ProfileNotFoundError):
        registry.get_accessible(str(uuid.uuid4()), 1000)

    saved = json.loads(registry.registry_path.read_text())
    assert saved["schema_version"] == ProfileRegistry.SCHEMA_VERSION
    assert saved["profiles"][profile.profile_id]["allowed_uids"] == [1000]
    assert stat.S_IMODE(registry.registry_path.stat().st_mode) == 0o600


def test_empty_registry_is_valid_and_access_changes_require_explicit_allowlist(tmp_path):
    registry = ProfileRegistry(tmp_path)
    registry.registry_path.write_text(
        json.dumps({"schema_version": 1, "profiles": {}}),
        encoding="utf-8",
    )
    assert registry.list_accessible(1000) == ()

    profile = register_profile(registry, allowed_uids=[])
    assert registry.list_accessible(profile.owner_uid) == ()

    updated = registry.set_allowed_uids(profile.profile_id, [profile.owner_uid])
    assert updated.allowed_uids == (profile.owner_uid,)
    assert registry.get_accessible(profile.profile_id, profile.owner_uid) == updated


@pytest.mark.parametrize(
    "document",
    [
        "{",
        '{"schema_version":1,"schema_version":1,"profiles":{}}',
        '{"schema_version":99,"profiles":{}}',
        '{"schema_version":1,"profiles":[]}',
    ],
)
def test_malformed_duplicate_and_unsupported_registry_documents_fail_closed(
    tmp_path, document
):
    registry = ProfileRegistry(tmp_path)
    registry.registry_path.write_text(document, encoding="utf-8")

    with pytest.raises(RegistryValidationError):
        registry.list_accessible(1000)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("owner_uid", True),
        ("allowed_uids", [1000, 1000]),
        ("catalog_mount_id", "../catalogs"),
        ("database_relative_path", "../outside.db"),
        ("database_relative_path", "/mnt/catalogs/library.db"),
        ("photo_root_relative_path", "family/../private"),
        ("config_path", "/tmp/outside.json"),
    ],
)
def test_invalid_profile_fields_fail_closed(tmp_path, field, value):
    registry = ProfileRegistry(tmp_path)
    profile_id, record = profile_document(tmp_path, **{field: value})
    registry.registry_path.write_text(
        json.dumps({
            "schema_version": 1,
            "profiles": {profile_id: record},
        }),
        encoding="utf-8",
    )

    with pytest.raises(RegistryValidationError):
        registry.list_accessible(1000)


def test_failed_atomic_write_preserves_existing_registry(tmp_path, monkeypatch):
    registry = ProfileRegistry(tmp_path)
    profile = register_profile(registry)
    original = registry.registry_path.read_bytes()

    def fail_replace(source, destination):
        raise PermissionError("simulated replace failure")

    monkeypatch.setattr(registry_module.os, "replace", fail_replace)

    with pytest.raises(RegistryStorageError):
        registry.set_allowed_uids(profile.profile_id, [3000])

    assert registry.registry_path.read_bytes() == original
    assert list(tmp_path.glob(".registry-*.tmp")) == []


def test_registry_requires_existing_absolute_storage_directory(tmp_path):
    with pytest.raises(ValueError, match="must be absolute"):
        ProfileRegistry("relative/registry")

    with pytest.raises(RegistryStorageError, match="must already exist"):
        ProfileRegistry(tmp_path / "missing")
