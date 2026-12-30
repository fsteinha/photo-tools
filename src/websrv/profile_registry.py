"""Persistent, UID-scoped registry for Photo Tools database profiles."""

import fcntl
import json
import os
import re
import stat
import tempfile
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path


class ProfileRegistryError(Exception):
    """Base error for profile registry operations."""


class RegistryNotFoundError(ProfileRegistryError):
    """The registry file has not been created yet."""


class RegistryValidationError(ProfileRegistryError):
    """The registry or a requested profile value is invalid."""


class RegistryStorageError(ProfileRegistryError):
    """The persistent registry storage is unavailable or could not be updated."""


class ProfileNotFoundError(ProfileRegistryError):
    """The requested profile ID is not registered."""


class ProfileConflictError(ProfileRegistryError):
    """The requested profile ID is already registered."""


class ProfileAccessDeniedError(ProfileRegistryError):
    """The requested UID is not explicitly allowed to use the profile."""


class _DuplicateJSONKeyError(ValueError):
    pass


@dataclass(frozen=True)
class ProfileRecord:
    profile_id: str
    display_name: str
    owner_uid: int
    allowed_uids: tuple
    catalog_mount_id: str
    database_relative_path: str
    photo_mount_id: str
    photo_root_relative_path: str
    config_path: str

    def to_dict(self):
        return {
            "display_name": self.display_name,
            "owner_uid": self.owner_uid,
            "allowed_uids": list(self.allowed_uids),
            "catalog_mount_id": self.catalog_mount_id,
            "database_relative_path": self.database_relative_path,
            "photo_mount_id": self.photo_mount_id,
            "photo_root_relative_path": self.photo_root_relative_path,
            "config_path": self.config_path,
        }


class ProfileRegistry:
    """Load and persist versioned profiles under an explicit persistent root."""

    SCHEMA_VERSION = 1
    REGISTRY_FILENAME = "registry.json"
    LOCK_FILENAME = ".registry.lock"
    CONFIG_DIRECTORY = "configs"
    _MOUNT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
    _PROFILE_FIELDS = {
        "display_name",
        "owner_uid",
        "allowed_uids",
        "catalog_mount_id",
        "database_relative_path",
        "photo_mount_id",
        "photo_root_relative_path",
        "config_path",
    }

    def __init__(self, directory):
        directory = Path(directory)
        if not directory.is_absolute():
            raise ValueError("The profile registry directory must be absolute.")
        self.directory = Path(os.path.normpath(str(directory)))
        self.registry_path = self.directory / self.REGISTRY_FILENAME
        self.lock_path = self.directory / self.LOCK_FILENAME
        self.config_directory = self.directory / self.CONFIG_DIRECTORY
        self._require_storage_directory()

    def _require_storage_directory(self):
        try:
            is_directory = self.directory.is_dir()
        except OSError as error:
            raise RegistryStorageError(
                "The persistent profile registry directory is unavailable."
            ) from error
        if not is_directory:
            raise RegistryStorageError(
                "The persistent profile registry directory must already exist."
            )

    @contextmanager
    def _write_lock(self):
        self._require_storage_directory()
        try:
            descriptor = os.open(
                str(self.lock_path),
                os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
        except OSError as error:
            raise RegistryStorageError(
                "Could not open the profile registry lock."
            ) from error

        acquired = False
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX)
            except OSError as error:
                raise RegistryStorageError(
                    "Could not lock the profile registry."
                ) from error
            acquired = True
            yield
        finally:
            try:
                if acquired:
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)

    @staticmethod
    def _unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise _DuplicateJSONKeyError(f"Duplicate JSON key: {key}")
            result[key] = value
        return result

    @staticmethod
    def _validate_uid(value, field_name):
        if type(value) is not int or value < 0:
            raise RegistryValidationError(
                f"{field_name} must be a non-negative integer UID."
            )
        return value

    @classmethod
    def _validate_uids(cls, values):
        if not isinstance(values, (list, tuple)):
            raise RegistryValidationError("allowed_uids must be a list of UIDs.")
        validated = [cls._validate_uid(value, "allowed_uids entry") for value in values]
        if len(validated) != len(set(validated)):
            raise RegistryValidationError("allowed_uids must not contain duplicates.")
        return tuple(sorted(validated))

    @classmethod
    def _validate_mount_id(cls, value, field_name):
        if not isinstance(value, str) or not cls._MOUNT_ID.fullmatch(value):
            raise RegistryValidationError(
                f"{field_name} must be a valid mount identifier."
            )
        return value

    @staticmethod
    def _validate_relative_path(value, field_name, allow_mount_root=False):
        if allow_mount_root and value == "":
            return value
        if (
            not isinstance(value, str)
            or not value
            or value.startswith("/")
            or "\\" in value
            or "\x00" in value
        ):
            raise RegistryValidationError(
                f"{field_name} must be a normalized path relative to its mount."
            )
        components = value.split("/")
        if any(component in ("", ".", "..") for component in components):
            if allow_mount_root:
                raise RegistryValidationError(
                    f"{field_name} may be empty to use the mount root; otherwise "
                    "it must not contain empty, dot, or parent components."
                )
            raise RegistryValidationError(
                f"{field_name} must not contain empty, dot, or parent components."
            )
        return value

    @staticmethod
    def _validate_profile_id(profile_id):
        if not isinstance(profile_id, str):
            raise RegistryValidationError("Profile IDs must be UUIDv4 strings.")
        try:
            parsed = uuid.UUID(profile_id)
        except (ValueError, AttributeError) as error:
            raise RegistryValidationError("Profile IDs must be UUIDv4 strings.") from error
        if parsed.version != 4 or str(parsed) != profile_id:
            raise RegistryValidationError(
                "Profile IDs must be canonical lowercase UUIDv4 strings."
            )
        return profile_id

    def _record_from_data(self, profile_id, data):
        self._validate_profile_id(profile_id)
        if not isinstance(data, dict) or set(data) != self._PROFILE_FIELDS:
            raise RegistryValidationError(
                f"Profile {profile_id} has missing or unsupported fields."
            )

        display_name = data["display_name"]
        if not isinstance(display_name, str) or not display_name.strip():
            raise RegistryValidationError("display_name must be a non-empty string.")
        owner_uid = self._validate_uid(data["owner_uid"], "owner_uid")
        allowed_uids = self._validate_uids(data["allowed_uids"])
        catalog_mount_id = self._validate_mount_id(
            data["catalog_mount_id"], "catalog_mount_id"
        )
        database_relative_path = self._validate_relative_path(
            data["database_relative_path"], "database_relative_path"
        )
        photo_mount_id = self._validate_mount_id(
            data["photo_mount_id"], "photo_mount_id"
        )
        photo_root_relative_path = self._validate_relative_path(
            data["photo_root_relative_path"],
            "photo_root_relative_path",
            allow_mount_root=True,
        )
        config_path = data["config_path"]
        expected_config_path = self.config_directory / f"{profile_id}.json"
        if not isinstance(config_path, str) or Path(config_path) != expected_config_path:
            raise RegistryValidationError(
                "config_path must be the server-managed path for this profile ID."
            )

        return ProfileRecord(
            profile_id=profile_id,
            display_name=display_name,
            owner_uid=owner_uid,
            allowed_uids=allowed_uids,
            catalog_mount_id=catalog_mount_id,
            database_relative_path=database_relative_path,
            photo_mount_id=photo_mount_id,
            photo_root_relative_path=photo_root_relative_path,
            config_path=config_path,
        )

    def _read_snapshot(self):
        self._require_storage_directory()
        try:
            registry_stat = self.registry_path.lstat()
        except FileNotFoundError as error:
            raise RegistryNotFoundError(
                "The profile registry has not been created yet."
            ) from error
        except OSError as error:
            raise RegistryStorageError("Could not inspect the profile registry.") from error

        if stat.S_ISLNK(registry_stat.st_mode) or not stat.S_ISREG(registry_stat.st_mode):
            raise RegistryStorageError(
                "The profile registry must be a regular file, not a symlink."
            )

        try:
            with self.registry_path.open("r", encoding="utf-8") as registry_file:
                data = json.load(
                    registry_file,
                    object_pairs_hook=self._unique_object,
                )
        except (json.JSONDecodeError, _DuplicateJSONKeyError, UnicodeDecodeError) as error:
            raise RegistryValidationError(
                "The profile registry contains invalid JSON."
            ) from error
        except OSError as error:
            raise RegistryStorageError("Could not read the profile registry.") from error

        if (
            not isinstance(data, dict)
            or set(data) != {"schema_version", "profiles"}
            or type(data.get("schema_version")) is not int
            or data["schema_version"] != self.SCHEMA_VERSION
        ):
            raise RegistryValidationError(
                "The profile registry has an unsupported or invalid schema version."
            )
        if not isinstance(data["profiles"], dict):
            raise RegistryValidationError("profiles must be an object.")

        profiles = {}
        for profile_id, record_data in data["profiles"].items():
            record = self._record_from_data(profile_id, record_data)
            profiles[profile_id] = record
        return profiles

    def _load_snapshot(self):
        return self._read_snapshot()

    def list_accessible(self, uid):
        """List only profiles whose explicit allowlist contains ``uid``."""
        uid = self._validate_uid(uid, "uid")
        profiles = self._load_snapshot()
        return tuple(
            sorted(
                (record for record in profiles.values() if uid in record.allowed_uids),
                key=lambda record: (record.display_name.casefold(), record.profile_id),
            )
        )

    def list_for_management(self):
        """List all profiles; callers must enforce administrator authorization."""
        profiles = self._load_snapshot()
        return tuple(
            sorted(
                profiles.values(),
                key=lambda record: (record.display_name.casefold(), record.profile_id),
            )
        )

    def get_accessible(self, profile_id, uid):
        """Return a profile only when ``uid`` appears in its explicit allowlist."""
        self._validate_profile_id(profile_id)
        uid = self._validate_uid(uid, "uid")
        record = self._load_snapshot().get(profile_id)
        if record is None:
            raise ProfileNotFoundError("The requested profile is not registered.")
        if uid not in record.allowed_uids:
            raise ProfileAccessDeniedError("The user is not allowed to use this profile.")
        return record

    def register_profile(
        self,
        display_name,
        owner_uid,
        allowed_uids,
        catalog_mount_id,
        database_relative_path,
        photo_mount_id,
        photo_root_relative_path,
    ):
        """Register a profile; the caller must enforce administrator authorization."""
        record = self.create_profile_record(
            display_name=display_name,
            owner_uid=owner_uid,
            allowed_uids=allowed_uids,
            catalog_mount_id=catalog_mount_id,
            database_relative_path=database_relative_path,
            photo_mount_id=photo_mount_id,
            photo_root_relative_path=photo_root_relative_path,
        )
        return self.publish_profile(record)

    def create_profile_record(
        self,
        display_name,
        owner_uid,
        allowed_uids,
        catalog_mount_id,
        database_relative_path,
        photo_mount_id,
        photo_root_relative_path,
    ):
        """Build a validated profile record with a server-generated ID."""
        profile_id = str(uuid.uuid4())
        record_data = {
            "display_name": display_name,
            "owner_uid": owner_uid,
            "allowed_uids": allowed_uids,
            "catalog_mount_id": catalog_mount_id,
            "database_relative_path": database_relative_path,
            "photo_mount_id": photo_mount_id,
            "photo_root_relative_path": photo_root_relative_path,
            "config_path": str(self.config_directory / f"{profile_id}.json"),
        }
        return self._record_from_data(profile_id, record_data)

    def publish_profile(self, record):
        """Atomically publish a validated record after its artifacts are ready."""
        if not isinstance(record, ProfileRecord):
            raise RegistryValidationError("A validated profile record is required.")
        validated_record = self._record_from_data(
            record.profile_id,
            record.to_dict(),
        )
        if validated_record != record:
            raise RegistryValidationError("The profile record is not canonical.")
        with self._write_lock():
            try:
                profiles = self._read_snapshot()
            except RegistryNotFoundError:
                profiles = {}
            if record.profile_id in profiles:
                raise ProfileConflictError("The profile ID is already registered.")
            profiles[record.profile_id] = validated_record
            self._write_snapshot(profiles)
        return validated_record

    def set_allowed_uids(self, profile_id, allowed_uids):
        """Replace a profile allowlist; the caller must authorize this mutation."""
        self._validate_profile_id(profile_id)
        validated_uids = self._validate_uids(allowed_uids)
        with self._write_lock():
            profiles = self._read_snapshot()
            record = profiles.get(profile_id)
            if record is None:
                raise ProfileNotFoundError("The requested profile is not registered.")
            profiles[profile_id] = replace(record, allowed_uids=validated_uids)
            self._write_snapshot(profiles)
        return profiles[profile_id]

    def unregister_profile(self, profile_id):
        """Remove a profile registration; callers must authorize this mutation."""
        self._validate_profile_id(profile_id)
        with self._write_lock():
            profiles = self._read_snapshot()
            record = profiles.pop(profile_id, None)
            if record is None:
                raise ProfileNotFoundError("The requested profile is not registered.")
            self._write_snapshot(profiles)
        return record

    def _write_snapshot(self, profiles):
        payload = {
            "schema_version": self.SCHEMA_VERSION,
            "profiles": {
                profile_id: profiles[profile_id].to_dict()
                for profile_id in sorted(profiles)
            },
        }
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(self.directory),
                prefix=".registry-",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                os.fchmod(temporary_file.fileno(), 0o600)
                json.dump(payload, temporary_file, ensure_ascii=False, indent=2)
                temporary_file.write("\n")
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(str(temporary_path), str(self.registry_path))
            temporary_path = None
        except (OSError, UnicodeError) as error:
            raise RegistryStorageError("Could not persist the profile registry.") from error
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink()
                except FileNotFoundError:
                    pass
                except OSError as error:
                    raise RegistryStorageError(
                        "Could not remove a temporary profile registry file."
                    ) from error
