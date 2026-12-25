"""Tests for mount-bound profile and config operations."""

import json
import sqlite3
import stat
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from conftest import run_script
from lib.cli_output import CliToolError
from websrv.profile_registry import (
    ProfileRegistry,
    RegistryNotFoundError,
    RegistryStorageError,
)
from websrv.profile_tool import MountInventory, ProfileTool


def create_mounts(profile_root, catalog_root, photo_root):
    document = {
        "schema_version": 1,
        "mounts": {
            "catalogs": {"kind": "catalog", "root": str(catalog_root)},
            "photos": {"kind": "photos", "root": str(photo_root)},
        },
    }
    (profile_root / "mounts.json").write_text(json.dumps(document), encoding="utf-8")


def create_database(path, version="1.0"):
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
            "INSERT INTO metadata (key, value) VALUES ('db_version', ?)",
            (version,),
        )


@pytest.fixture
def profile_workspace(tmp_path):
    profile_root = tmp_path / "profile-state"
    catalog_root = tmp_path / "catalogs"
    photo_root = tmp_path / "photos"
    profile_root.mkdir()
    catalog_root.mkdir()
    photo_root.mkdir()
    create_mounts(profile_root, catalog_root, photo_root)
    return profile_root, catalog_root, photo_root


def register_profile(profile_root, **overrides):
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
    return ProfileRegistry(profile_root).register_profile(**values)


def list_profiles(registry):
    try:
        return registry.list_for_management()
    except RegistryNotFoundError:
        return ()


def test_mount_inventory_rejects_duplicate_and_unsupported_documents(
    profile_workspace,
):
    profile_root, catalog_root, _ = profile_workspace
    inventory_path = profile_root / "mounts.json"
    inventory_path.write_text(
        '{"schema_version":1,"schema_version":1,"mounts":{}}',
        encoding="utf-8",
    )

    with pytest.raises(CliToolError) as error:
        MountInventory.load(inventory_path)
    assert error.value.code == "MOUNT_INVENTORY_INVALID"
    assert error.value.exit_code == 2

    inventory_path.write_text(
        json.dumps({
            "schema_version": 1,
            "mounts": {
                "catalogs": {"kind": [], "root": str(catalog_root)},
                "photos": {"kind": "photos", "root": str(catalog_root)},
            },
        }),
        encoding="utf-8",
    )
    with pytest.raises(CliToolError) as error:
        MountInventory.load(inventory_path)
    assert error.value.code == "MOUNT_INVENTORY_INVALID"

    inventory_path.write_text(
        json.dumps({
            "schema_version": 2,
            "mounts": {
                "catalogs": {"kind": "catalog", "root": str(catalog_root)},
                "photos": {"kind": "photos", "root": str(catalog_root)},
            },
        }),
        encoding="utf-8",
    )
    with pytest.raises(CliToolError) as error:
        MountInventory.load(inventory_path)
    assert error.value.code == "MOUNT_INVENTORY_INVALID"


def test_existing_database_inspection_is_read_only(profile_workspace):
    profile_root, catalog_root, _ = profile_workspace
    database_path = catalog_root / "library.db"
    create_database(database_path)
    original = database_path.read_bytes()

    result = ProfileTool(profile_root).inspect_existing("catalogs", "library.db")

    assert result == {
        "valid": True,
        "integrity": "ok",
        "schema_version": "1.0",
    }
    assert database_path.read_bytes() == original


def test_existing_database_inspection_rejects_outdated_schema(profile_workspace):
    profile_root, catalog_root, _ = profile_workspace
    create_database(catalog_root / "old.db", version="0.9")

    with pytest.raises(CliToolError) as error:
        ProfileTool(profile_root).inspect_existing("catalogs", "old.db")

    assert error.value.code == "DATABASE_SCHEMA_UNSUPPORTED"
    assert error.value.exit_code == 3


def test_existing_database_inspection_rejects_corrupt_file(profile_workspace):
    profile_root, catalog_root, _ = profile_workspace
    (catalog_root / "corrupt.db").write_bytes(b"not sqlite")

    with pytest.raises(CliToolError) as error:
        ProfileTool(profile_root).inspect_existing("catalogs", "corrupt.db")

    assert error.value.code == "DATABASE_INVALID"
    assert error.value.exit_code == 3


def test_existing_database_inspection_rejects_symlink_escape(
    profile_workspace, tmp_path
):
    profile_root, catalog_root, _ = profile_workspace
    outside_database = tmp_path / "outside.db"
    create_database(outside_database)
    (catalog_root / "escape.db").symlink_to(outside_database)

    with pytest.raises(CliToolError) as error:
        ProfileTool(profile_root).inspect_existing("catalogs", "escape.db")

    assert error.value.code == "PATH_OUTSIDE_MOUNT"
    assert error.value.exit_code == 2


def test_existing_database_inspection_rejects_parent_traversal(profile_workspace):
    profile_root, catalog_root, _ = profile_workspace
    (catalog_root / "library.db").write_text("not a database", encoding="utf-8")

    with pytest.raises(CliToolError) as error:
        ProfileTool(profile_root).inspect_existing("catalogs", "../library.db")

    assert error.value.code == "PATH_INVALID"
    assert error.value.exit_code == 2


def test_config_creation_and_validation_use_server_managed_paths(
    profile_workspace,
):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    create_database(catalog_root / "family" / "library.db")
    profile = register_profile(profile_root)
    tool = ProfileTool(profile_root)

    result = tool.create_config(profile.profile_id)
    config_path = Path(profile.config_path)

    assert result == {"profile_id": profile.profile_id, "created": True}
    assert stat.S_IMODE(config_path.stat().st_mode) == 0o600
    config_data = json.loads(config_path.read_text(encoding="utf-8"))
    assert config_data["db_path"] == str(catalog_root / "family" / "library.db")
    assert config_data["images_path"] == str(photo_root / "family")
    assert tool.validate_config(profile.profile_id) == {
        "profile_id": profile.profile_id,
        "valid": True,
        "schema_version": "1.0",
    }


def test_config_creation_rejects_symlink_escape(profile_workspace, tmp_path):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (photo_root / "escape").symlink_to(outside)
    profile = register_profile(
        profile_root,
        photo_root_relative_path="escape",
    )

    with pytest.raises(CliToolError) as error:
        ProfileTool(profile_root).create_config(profile.profile_id)

    assert error.value.code == "PATH_OUTSIDE_MOUNT"
    assert not Path(profile.config_path).exists()


def test_config_creation_refuses_to_overwrite_existing_file(profile_workspace):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    profile = register_profile(profile_root)
    config_path = Path(profile.config_path)
    config_path.parent.mkdir()
    config_path.write_text("keep me", encoding="utf-8")

    with pytest.raises(CliToolError) as error:
        ProfileTool(profile_root).create_config(profile.profile_id)

    assert error.value.code == "CONFIG_EXISTS"
    assert config_path.read_text(encoding="utf-8") == "keep me"


def test_register_existing_inspects_then_creates_config_without_database_changes(
    profile_workspace, monkeypatch
):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    database_path = catalog_root / "family" / "library.db"
    create_database(database_path)
    original = database_path.read_bytes()
    tool = ProfileTool(profile_root)
    publish_profile = tool.registry.publish_profile

    def check_ready_before_publish(profile):
        assert Path(profile.config_path).is_file()
        assert database_path.read_bytes() == original
        assert list_profiles(tool.registry) == ()
        return publish_profile(profile)

    monkeypatch.setattr(tool.registry, "publish_profile", check_ready_before_publish)

    result = tool.register_existing(
        display_name="Family photos",
        owner_uid=2000,
        allowed_uids=[1000],
        catalog_mount_id="catalogs",
        database_relative_path="family/library.db",
        photo_mount_id="photos",
        photo_root_relative_path="family",
    )

    assert uuid.UUID(result["profile_id"]).version == 4
    assert result["registered"] is True
    assert database_path.read_bytes() == original
    assert tool.validate_config(result["profile_id"])["valid"] is True


def test_existing_registration_registry_failure_removes_config(
    profile_workspace, monkeypatch
):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    database_path = catalog_root / "family" / "library.db"
    create_database(database_path)
    original_database = database_path.read_bytes()
    tool = ProfileTool(profile_root)

    def fail_snapshot(_profile):
        raise RegistryStorageError("Injected registry write failure.")

    monkeypatch.setattr(tool.registry, "publish_profile", fail_snapshot)
    with pytest.raises(CliToolError) as error:
        tool.register_existing_profile(
            display_name="Family photos",
            owner_uid=2000,
            allowed_uids=[1000],
            catalog_mount_id="catalogs",
            database_relative_path="family/library.db",
            photo_mount_id="photos",
            photo_root_relative_path="family",
        )

    assert error.value.code == "PROFILE_STORAGE_UNAVAILABLE"
    assert database_path.read_bytes() == original_database
    assert list((profile_root / "configs").glob("*.json")) == []
    assert list_profiles(tool.registry) == ()


def test_failed_existing_registration_removes_registry_entry(
    profile_workspace, monkeypatch
):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    create_database(catalog_root / "family" / "library.db")
    tool = ProfileTool(profile_root)

    def fail_config(_profile):
        raise CliToolError("CONFIG_WRITE_FAILED", "Failed to create config.", 4)

    monkeypatch.setattr(tool, "_create_config_for_profile", fail_config)
    with pytest.raises(CliToolError) as error:
        tool.register_existing(
            display_name="Family photos",
            owner_uid=2000,
            allowed_uids=[1000],
            catalog_mount_id="catalogs",
            database_relative_path="family/library.db",
            photo_mount_id="photos",
            photo_root_relative_path="family",
        )

    assert error.value.code == "CONFIG_WRITE_FAILED"
    assert list_profiles(ProfileRegistry(profile_root)) == ()


def test_new_profile_is_published_after_config_and_database_are_ready(
    profile_workspace, monkeypatch
):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    tool = ProfileTool(profile_root)
    original_run = tool._run_database_tool
    observed = {}

    def check_before_database_creation(profile, database_path):
        assert list_profiles(tool.registry) == ()
        assert Path(profile.config_path).is_file()
        assert database_path.is_file()
        observed["database_reserved"] = True
        original_run(profile, database_path)

    monkeypatch.setattr(tool, "_run_database_tool", check_before_database_creation)
    result = tool.provision_new_profile(
        display_name="Family photos",
        owner_uid=2000,
        allowed_uids=[1000],
        catalog_mount_id="catalogs",
        database_relative_path="family/library.db",
        photo_mount_id="photos",
        photo_root_relative_path="family",
    )

    profile = tool.registry.get_accessible(result["profile_id"], 1000)
    assert result == {"profile_id": profile.profile_id, "created": True}
    assert observed["database_reserved"] is True
    assert tool.validate_config(profile.profile_id)["valid"] is True


def test_new_profile_creation_failure_rolls_back_config_and_database(
    profile_workspace, monkeypatch
):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    tool = ProfileTool(profile_root)

    def fail_database(_profile, _database_path):
        raise CliToolError("TOOL_TIMEOUT", "The database tool timed out.", 4)

    monkeypatch.setattr(tool, "_run_database_tool", fail_database)
    with pytest.raises(CliToolError) as error:
        tool.provision_new_profile(
            display_name="Family photos",
            owner_uid=2000,
            allowed_uids=[1000],
            catalog_mount_id="catalogs",
            database_relative_path="family/library.db",
            photo_mount_id="photos",
            photo_root_relative_path="family",
        )

    assert error.value.code == "TOOL_TIMEOUT"
    assert not (catalog_root / "family" / "library.db").exists()
    assert list((profile_root / "configs").glob("*.json")) == []
    assert list_profiles(tool.registry) == ()


def test_database_tool_timeout_rolls_back_partial_target_and_config(
    profile_workspace, monkeypatch
):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    database_path = catalog_root / "family" / "library.db"

    def time_out(command, **_kwargs):
        config = json.loads(Path(command[3]).read_text(encoding="utf-8"))
        partial_database = Path(config["db_path"])
        partial_database.write_bytes(b"partial database")
        partial_database.with_name(partial_database.name + "-journal").write_bytes(
            b"partial journal"
        )
        raise subprocess.TimeoutExpired(command, timeout=0.01)

    monkeypatch.setattr("websrv.profile_tool.subprocess.run", time_out)
    tool = ProfileTool(profile_root)
    with pytest.raises(CliToolError) as error:
        tool.provision_new_profile(
            display_name="Family photos",
            owner_uid=2000,
            allowed_uids=[1000],
            catalog_mount_id="catalogs",
            database_relative_path="family/library.db",
            photo_mount_id="photos",
            photo_root_relative_path="family",
        )

    assert error.value.code == "TOOL_TIMEOUT"
    assert not database_path.exists()
    assert not database_path.with_name("library.db-journal").exists()
    assert list((profile_root / "configs").glob("*.json")) == []
    assert list_profiles(tool.registry) == ()


def test_new_profile_registry_write_failure_preserves_previous_snapshot(
    profile_workspace, monkeypatch
):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    previous = register_profile(profile_root, display_name="Existing")
    registry_path = profile_root / "registry.json"
    original_snapshot = registry_path.read_bytes()
    tool = ProfileTool(profile_root)

    def fail_snapshot(_profiles):
        raise RegistryStorageError("Injected registry write failure.")

    monkeypatch.setattr(tool.registry, "_write_snapshot", fail_snapshot)
    with pytest.raises(CliToolError) as error:
        tool.provision_new_profile(
            display_name="New profile",
            owner_uid=2000,
            allowed_uids=[1000],
            catalog_mount_id="catalogs",
            database_relative_path="family/new.db",
            photo_mount_id="photos",
            photo_root_relative_path="family",
        )

    assert error.value.code == "PROFILE_STORAGE_UNAVAILABLE"
    assert registry_path.read_bytes() == original_snapshot
    assert tool.registry.get_accessible(previous.profile_id, 1000) == previous
    assert not (catalog_root / "family" / "new.db").exists()
    assert list((profile_root / "configs").glob("*.json")) == []


def test_new_profile_rollback_failure_is_reported_explicitly(
    profile_workspace, monkeypatch
):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    tool = ProfileTool(profile_root)

    def fail_database(_profile, _database_path):
        raise CliToolError("DATABASE_CREATE_FAILED", "Injected failure.", 4)

    def fail_cleanup(_database_path, _database_stat):
        raise CliToolError("DATABASE_CLEANUP_FAILED", "Injected cleanup failure.", 4)

    monkeypatch.setattr(tool, "_run_database_tool", fail_database)
    monkeypatch.setattr(tool, "_remove_created_database", fail_cleanup)
    with pytest.raises(CliToolError) as error:
        tool.provision_new_profile(
            display_name="Family photos",
            owner_uid=2000,
            allowed_uids=[1000],
            catalog_mount_id="catalogs",
            database_relative_path="family/library.db",
            photo_mount_id="photos",
            photo_root_relative_path="family",
        )

    assert error.value.code == "PROFILE_ROLLBACK_FAILED"
    assert (catalog_root / "family" / "library.db").exists()
    assert list((profile_root / "configs").glob("*.json")) == []
    assert list_profiles(tool.registry) == ()


def test_new_profile_refuses_a_preexisting_symlink_target(profile_workspace):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    existing_database = catalog_root / "family" / "existing.db"
    existing_database.write_bytes(b"preserve")
    target = catalog_root / "family" / "new.db"
    target.symlink_to(existing_database)

    with pytest.raises(CliToolError) as error:
        ProfileTool(profile_root).provision_new_profile(
            display_name="Family photos",
            owner_uid=2000,
            allowed_uids=[1000],
            catalog_mount_id="catalogs",
            database_relative_path="family/new.db",
            photo_mount_id="photos",
            photo_root_relative_path="family",
        )

    assert error.value.code == "DATABASE_EXISTS"
    assert target.is_symlink()
    assert existing_database.read_bytes() == b"preserve"
    assert list_profiles(ProfileRegistry(profile_root)) == ()


def test_new_profile_preserves_preexisting_database_sidecar(profile_workspace):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    journal_path = catalog_root / "family" / "library.db-journal"
    journal_path.write_bytes(b"preserve")

    with pytest.raises(CliToolError) as error:
        ProfileTool(profile_root).provision_new_profile(
            display_name="Family photos",
            owner_uid=2000,
            allowed_uids=[1000],
            catalog_mount_id="catalogs",
            database_relative_path="family/library.db",
            photo_mount_id="photos",
            photo_root_relative_path="family",
        )

    assert error.value.code == "DATABASE_EXISTS"
    assert journal_path.read_bytes() == b"preserve"
    assert not (catalog_root / "family" / "library.db").exists()
    assert list_profiles(ProfileRegistry(profile_root)) == ()


def test_concurrent_new_profiles_cannot_share_a_database_target(profile_workspace):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()

    def provision():
        tool = ProfileTool(profile_root)
        try:
            return tool.provision_new_profile(
                display_name="Family photos",
                owner_uid=2000,
                allowed_uids=[1000],
                catalog_mount_id="catalogs",
                database_relative_path="family/library.db",
                photo_mount_id="photos",
                photo_root_relative_path="family",
            )
        except CliToolError as error:
            return {"error": error.code}

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _index: provision(), range(2)))

    assert sum("profile_id" in result for result in results) == 1
    assert sum(result.get("error") == "DATABASE_EXISTS" for result in results) == 1
    assert len(ProfileRegistry(profile_root).list_for_management()) == 1
    assert len(list((profile_root / "configs").glob("*.json"))) == 1
    assert ProfileTool(profile_root).inspect_existing(
        "catalogs",
        "family/library.db",
    )["valid"]


def test_profile_tool_cli_provisions_a_new_profile(profile_workspace):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()

    result = run_script(
        "profile_tool.py",
        "provision-new",
        "--profile-root",
        str(profile_root),
        "--display-name",
        "Family photos",
        "--owner-uid",
        "2000",
        "--allowed-uid",
        "1000",
        "--catalog-mount-id",
        "catalogs",
        "--database-relative-path",
        "family/library.db",
        "--photo-mount-id",
        "photos",
        "--photo-root-relative-path",
        "family",
        "--output",
        "json",
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["data"]["created"] is True
    assert uuid.UUID(payload["data"]["profile_id"]).version == 4
    profile = ProfileRegistry(profile_root).get_accessible(
        payload["data"]["profile_id"],
        1000,
    )
    assert Path(profile.config_path).is_file()
    assert (catalog_root / "family" / "library.db").is_file()


def test_database_creation_is_explicit_and_refuses_existing_targets(
    profile_workspace,
):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    profile = register_profile(profile_root)
    tool = ProfileTool(profile_root)
    tool.create_config(profile.profile_id)

    result = tool.create_database(profile.profile_id)

    assert result == {"profile_id": profile.profile_id, "created": True}
    assert tool.inspect_existing("catalogs", "family/library.db")["valid"] is True
    with pytest.raises(CliToolError) as error:
        tool.create_database(profile.profile_id)
    assert error.value.code == "DATABASE_EXISTS"
    assert error.value.exit_code == 3


def test_database_creation_refuses_and_preserves_an_existing_empty_target(
    profile_workspace,
):
    profile_root, catalog_root, photo_root = profile_workspace
    (catalog_root / "family").mkdir()
    (photo_root / "family").mkdir()
    profile = register_profile(profile_root)
    tool = ProfileTool(profile_root)
    tool.create_config(profile.profile_id)
    existing_target = catalog_root / "family" / "library.db"
    existing_target.write_bytes(b"")

    with pytest.raises(CliToolError) as error:
        tool.create_database(profile.profile_id)

    assert error.value.code == "DATABASE_EXISTS"
    assert existing_target.read_bytes() == b""


def test_profile_tool_cli_returns_json_envelope_for_inspection(profile_workspace):
    profile_root, catalog_root, _ = profile_workspace
    database_path = catalog_root / "library.db"
    create_database(database_path)

    result = run_script(
        "profile_tool.py",
        "inspect-existing",
        "--profile-root",
        str(profile_root),
        "--catalog-mount-id",
        "catalogs",
        "--database-relative-path",
        "library.db",
        "--output",
        "json",
    )

    assert result.returncode == 0
    assert json.loads(result.stdout) == {
        "schema_version": 1,
        "ok": True,
        "data": {
            "valid": True,
            "integrity": "ok",
            "schema_version": "1.0",
        },
    }
    assert "library.db" not in result.stdout


def test_profile_tool_cli_returns_json_error_without_mount_paths(profile_workspace):
    profile_root, _, _ = profile_workspace

    result = run_script(
        "profile_tool.py",
        "inspect-existing",
        "--profile-root",
        str(profile_root),
        "--catalog-mount-id",
        "not-configured",
        "--database-relative-path",
        "library.db",
        "--output",
        "json",
    )

    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["schema_version"] == 1
    assert payload["ok"] is False
    assert payload["error"]["code"] == "MOUNT_NOT_FOUND"
    assert str(profile_root) not in result.stdout
