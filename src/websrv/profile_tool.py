"""Profile configuration and mount-bound database operations."""

import fcntl
import json
import math
import os
import re
import sqlite3
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from lib.cli_output import CliToolError
from lib.config import Config
from lib.cpigdb import CPigDb
from lib.version import CURRENT_VERSION, KEY_DB_VERSION, TABLE_METADATA

from .profile_registry import (
    ProfileRegistry,
    ProfileConflictError,
    RegistryNotFoundError,
    RegistryStorageError,
    RegistryValidationError,
)


DEFAULT_PROFILE_ROOT = Path("/var/lib/photo-tools/profiles")
DEFAULT_TOOL_TIMEOUT = 60
MOUNT_INVENTORY_FILENAME = "mounts.json"
_MOUNT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
_MOUNT_KINDS = {"catalog", "photos"}
_REQUIRED_IMAGE_COLUMNS = {
    "id",
    CPigDb.KEY_MD5,
    CPigDb.KEY_IMAGE,
    CPigDb.KEY_PATH,
    CPigDb.KEY_CREATION_DATE,
    CPigDb.KEY_TAGS,
}


@dataclass(frozen=True)
class Mount:
    mount_id: str
    kind: str
    root: Path


class MountInventory:
    """Validated operator-owned mapping of mount IDs to in-container roots."""

    def __init__(self, mounts):
        self.mounts = mounts

    @classmethod
    def load(cls, path):
        path = Path(path)
        try:
            file_stat = path.lstat()
        except FileNotFoundError as error:
            raise CliToolError(
                "MOUNT_INVENTORY_NOT_FOUND",
                "The operator mount inventory is not available.",
                4,
            ) from error
        except OSError as error:
            raise CliToolError(
                "MOUNT_INVENTORY_UNAVAILABLE",
                "The operator mount inventory could not be inspected.",
                4,
            ) from error

        if stat.S_ISLNK(file_stat.st_mode) or not stat.S_ISREG(file_stat.st_mode):
            raise CliToolError(
                "MOUNT_INVENTORY_INVALID",
                "The operator mount inventory must be a regular file.",
                2,
            )

        try:
            with path.open("r", encoding="utf-8") as inventory_file:
                document = json.load(
                    inventory_file,
                    object_pairs_hook=_unique_json_object,
                )
        except (json.JSONDecodeError, UnicodeDecodeError, _DuplicateJSONKeyError) as error:
            raise CliToolError(
                "MOUNT_INVENTORY_INVALID",
                "The operator mount inventory is invalid.",
                2,
            ) from error
        except OSError as error:
            raise CliToolError(
                "MOUNT_INVENTORY_UNAVAILABLE",
                "The operator mount inventory could not be read.",
                4,
            ) from error

        if (
            not isinstance(document, dict)
            or set(document) != {"schema_version", "mounts"}
            or type(document.get("schema_version")) is not int
            or document["schema_version"] != 1
            or not isinstance(document["mounts"], dict)
        ):
            raise CliToolError(
                "MOUNT_INVENTORY_INVALID",
                "The operator mount inventory has an unsupported or invalid schema.",
                2,
            )

        mounts = {}
        for mount_id, data in document["mounts"].items():
            if not isinstance(mount_id, str) or not _MOUNT_ID.fullmatch(mount_id):
                raise CliToolError(
                    "MOUNT_INVENTORY_INVALID",
                    "The operator mount inventory contains an invalid mount ID.",
                    2,
                )
            if (
                not isinstance(data, dict)
                or set(data) != {"kind", "root"}
                or not isinstance(data["kind"], str)
                or data["kind"] not in _MOUNT_KINDS
                or not isinstance(data["root"], str)
            ):
                raise CliToolError(
                    "MOUNT_INVENTORY_INVALID",
                    "The operator mount inventory contains an invalid mount entry.",
                    2,
                )
            root = Path(data["root"])
            if not root.is_absolute() or "\x00" in data["root"]:
                raise CliToolError(
                    "MOUNT_INVENTORY_INVALID",
                    "Mount roots must be absolute in-container paths.",
                    2,
                )
            try:
                resolved_root = root.resolve(strict=True)
                if not resolved_root.is_dir():
                    raise OSError("Mount root is not a directory.")
            except (OSError, RuntimeError) as error:
                raise CliToolError(
                    "MOUNT_ROOT_UNAVAILABLE",
                    "An operator-configured mount root is unavailable.",
                    4,
                ) from error
            mounts[mount_id] = Mount(mount_id, data["kind"], resolved_root)

        if not mounts or not {"catalog", "photos"}.issubset(
            {mount.kind for mount in mounts.values()}
        ):
            raise CliToolError(
                "MOUNT_INVENTORY_INVALID",
                "The inventory must define catalog and photo mounts.",
                2,
            )
        return cls(mounts)

    def get(self, mount_id, kind):
        if not isinstance(mount_id, str) or not _MOUNT_ID.fullmatch(mount_id):
            raise CliToolError(
                "MOUNT_ID_INVALID",
                "The requested operator mount ID is invalid.",
                2,
            )
        mount = self.mounts.get(mount_id)
        if mount is None:
            raise CliToolError(
                "MOUNT_NOT_FOUND",
                "The requested operator mount is not configured.",
                2,
            )
        if mount.kind != kind:
            raise CliToolError(
                "MOUNT_KIND_INVALID",
                "The selected mount is not configured for this storage type.",
                2,
            )
        return mount


class ProfileTool:
    """Perform profile operations using only configured in-container mounts."""

    def __init__(self, profile_root, tool_timeout=DEFAULT_TOOL_TIMEOUT):
        profile_root = Path(profile_root)
        if not profile_root.is_absolute() or "\x00" in str(profile_root):
            raise CliToolError(
                "PROFILE_ROOT_INVALID",
                "The profile root must be an absolute path.",
                2,
            )
        try:
            self.profile_root = profile_root.resolve(strict=True)
            if not self.profile_root.is_dir():
                raise OSError("Profile root is not a directory.")
        except (OSError, RuntimeError) as error:
            raise CliToolError(
                "PROFILE_STORAGE_UNAVAILABLE",
                "The persistent profile storage is unavailable.",
                4,
            ) from error
        if (
            isinstance(tool_timeout, bool)
            or not isinstance(tool_timeout, (int, float))
            or not math.isfinite(tool_timeout)
            or tool_timeout <= 0
        ):
            raise CliToolError(
                "INVALID_ARGUMENTS",
                "The tool timeout must be greater than zero.",
                2,
            )
        self.tool_timeout = tool_timeout
        self.registry = ProfileRegistry(str(self.profile_root))
        self.mounts = MountInventory.load(
            self.profile_root / MOUNT_INVENTORY_FILENAME
        )

    def _resolve_mount_path(
        self,
        mount_id,
        relative_path,
        kind,
        *,
        allow_mount_root=False,
        require_exists=False,
        expected_type=None,
    ):
        mount = self.mounts.get(mount_id, kind)
        if not isinstance(relative_path, str):
            raise CliToolError(
                "PATH_INVALID",
                "A mount-relative path is required.",
                2,
            )
        if allow_mount_root and relative_path == "":
            candidate = mount.root
        else:
            if (
                not relative_path
                or relative_path.startswith("/")
                or "\\" in relative_path
                or "\x00" in relative_path
                or re.match(r"^[A-Za-z]:", relative_path)
            ):
                raise CliToolError(
                    "PATH_INVALID",
                    "The path must be normalized and relative to its configured mount.",
                    2,
                )
            components = relative_path.split("/")
            if any(component in ("", ".", "..") for component in components):
                raise CliToolError(
                    "PATH_INVALID",
                    "The path must not contain empty, dot, or parent components.",
                    2,
                )
            candidate = mount.root.joinpath(*components)

        try:
            resolved = candidate.resolve(strict=require_exists)
        except FileNotFoundError as error:
            raise CliToolError(
                "PATH_NOT_FOUND",
                "The requested path does not exist within its configured mount.",
                3,
            ) from error
        except (OSError, RuntimeError) as error:
            raise CliToolError(
                "PATH_RESOLUTION_FAILED",
                "The requested path could not be safely resolved.",
                4,
            ) from error

        if not _is_within(resolved, mount.root):
            raise CliToolError(
                "PATH_OUTSIDE_MOUNT",
                "The requested path resolves outside its configured mount.",
                2,
            )
        if require_exists and expected_type == "file" and not resolved.is_file():
            raise CliToolError(
                "PATH_TYPE_INVALID",
                "The requested database path is not a regular file.",
                3,
            )
        if require_exists and expected_type == "directory" and not resolved.is_dir():
            raise CliToolError(
                "PATH_TYPE_INVALID",
                "The requested photo root is not a directory.",
                3,
            )
        return resolved

    def _database_path(self, profile, *, require_exists):
        path = self._resolve_mount_path(
            profile.catalog_mount_id,
            profile.database_relative_path,
            "catalog",
            require_exists=require_exists,
            expected_type="file" if require_exists else None,
        )
        if not require_exists:
            if not path.parent.is_dir():
                raise CliToolError(
                    "DATABASE_PARENT_NOT_FOUND",
                    "The database parent directory must already exist.",
                    3,
                )
            if not os.access(path.parent, os.W_OK | os.X_OK):
                raise CliToolError(
                    "DATABASE_NOT_WRITABLE",
                    "The configured catalog location is not writable.",
                    4,
                )
        return path

    def _photo_path(self, profile, *, require_exists):
        return self._resolve_mount_path(
            profile.photo_mount_id,
            profile.photo_root_relative_path,
            "photos",
            allow_mount_root=True,
            require_exists=require_exists,
            expected_type="directory" if require_exists else None,
        )

    def _get_profile(self, profile_id):
        try:
            ProfileRegistry._validate_profile_id(profile_id)
        except RegistryValidationError as error:
            raise CliToolError(
                "PROFILE_ID_INVALID",
                "The profile ID is invalid.",
                2,
            ) from error
        try:
            profiles = self.registry.list_for_management()
        except RegistryNotFoundError as error:
            raise CliToolError(
                "PROFILE_NOT_FOUND",
                "The requested profile is not registered.",
                3,
            ) from error
        except RegistryStorageError as error:
            raise CliToolError(
                "PROFILE_STORAGE_UNAVAILABLE",
                "The profile registry could not be read.",
                4,
            ) from error
        except RegistryValidationError as error:
            raise CliToolError(
                "REGISTRY_INVALID",
                "The profile registry is invalid.",
                4,
            ) from error
        for profile in profiles:
            if profile.profile_id == profile_id:
                return profile
        raise CliToolError(
            "PROFILE_NOT_FOUND",
            "The requested profile is not registered.",
            3,
        )

    def _config_path(self, profile, *, require_exists):
        expected = self.profile_root / "configs" / f"{profile.profile_id}.json"
        path = Path(profile.config_path)
        if path != expected:
            raise CliToolError(
                "REGISTRY_INVALID",
                "The profile config path is not server-managed.",
                4,
            )
        config_directory = expected.parent
        try:
            directory_stat = config_directory.lstat()
        except FileNotFoundError:
            if require_exists:
                raise CliToolError(
                    "CONFIG_NOT_FOUND",
                    "The server-managed profile config was not found.",
                    3,
                )
            return expected
        except OSError as error:
            raise CliToolError(
                "CONFIG_STORAGE_UNAVAILABLE",
                "The profile config directory could not be inspected.",
                4,
            ) from error
        if stat.S_ISLNK(directory_stat.st_mode) or not stat.S_ISDIR(directory_stat.st_mode):
            raise CliToolError(
                "CONFIG_PATH_INVALID",
                "The profile config directory must be a regular directory.",
                4,
            )
        try:
            resolved_directory = config_directory.resolve(strict=True)
        except (OSError, RuntimeError) as error:
            raise CliToolError(
                "CONFIG_STORAGE_UNAVAILABLE",
                "The profile config directory is unavailable.",
                4,
            ) from error
        if not _is_within(resolved_directory, self.profile_root):
            raise CliToolError(
                "CONFIG_PATH_INVALID",
                "The profile config directory resolves outside profile storage.",
                4,
            )
        try:
            config_stat = expected.lstat()
        except FileNotFoundError:
            if require_exists:
                raise CliToolError(
                    "CONFIG_NOT_FOUND",
                    "The server-managed profile config was not found.",
                    3,
                )
            return expected
        except OSError as error:
            raise CliToolError(
                "CONFIG_STORAGE_UNAVAILABLE",
                "The profile config could not be inspected.",
                4,
            ) from error
        if stat.S_ISLNK(config_stat.st_mode) or not stat.S_ISREG(config_stat.st_mode):
            raise CliToolError(
                "CONFIG_PATH_INVALID",
                "The profile config must be a regular file.",
                4,
            )
        return expected

    def inspect_existing(self, catalog_mount_id, database_relative_path):
        database_path = self._resolve_mount_path(
            catalog_mount_id,
            database_relative_path,
            "catalog",
            require_exists=True,
            expected_type="file",
        )
        if not os.access(database_path, os.R_OK):
            raise CliToolError(
                "DATABASE_UNREADABLE",
                "The existing database is not readable.",
                4,
            )
        try:
            connection = sqlite3.connect(
                f"{database_path.as_uri()}?mode=ro",
                uri=True,
            )
        except sqlite3.Error as error:
            raise CliToolError(
                "DATABASE_UNAVAILABLE",
                "The existing database could not be opened read-only.",
                4,
            ) from error

        try:
            connection.execute("PRAGMA query_only = ON")
            integrity = connection.execute("PRAGMA quick_check").fetchall()
            if integrity != [("ok",)]:
                raise CliToolError(
                    "DATABASE_INVALID",
                    "The existing database failed its integrity check.",
                    3,
                )
            tables = {
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            if "images" not in tables or TABLE_METADATA not in tables:
                raise CliToolError(
                    "DATABASE_SCHEMA_UNSUPPORTED",
                    "The database does not contain the required Photo Tools schema.",
                    3,
                )
            columns = {
                row[1] for row in connection.execute("PRAGMA table_info(images)")
            }
            if not _REQUIRED_IMAGE_COLUMNS.issubset(columns):
                raise CliToolError(
                    "DATABASE_SCHEMA_UNSUPPORTED",
                    "The database is missing required Photo Tools columns.",
                    3,
                )
            version_row = connection.execute(
                f"SELECT value FROM {TABLE_METADATA} WHERE key=?",
                (KEY_DB_VERSION,),
            ).fetchone()
            if version_row is None or version_row[0] != CURRENT_VERSION:
                raise CliToolError(
                    "DATABASE_SCHEMA_UNSUPPORTED",
                    "The database schema requires explicit migration before registration.",
                    3,
                )
        except CliToolError:
            raise
        except sqlite3.DatabaseError as error:
            raise CliToolError(
                "DATABASE_INVALID",
                "The existing database could not be validated.",
                3,
            ) from error
        finally:
            connection.close()
        return {
            "valid": True,
            "integrity": "ok",
            "schema_version": CURRENT_VERSION,
        }

    def _config_values(self, profile, *, require_database, require_photo_root):
        database_path = self._database_path(profile, require_exists=require_database)
        photo_path = self._photo_path(profile, require_exists=require_photo_root)
        config_path = self._config_path(profile, require_exists=True)
        try:
            config = Config.load_existing(str(config_path))
        except FileNotFoundError as error:
            raise CliToolError(
                "CONFIG_NOT_FOUND",
                "The server-managed profile config was not found.",
                3,
            ) from error
        except ValueError as error:
            raise CliToolError(
                "CONFIG_INVALID",
                "The server-managed profile config is invalid.",
                2,
            ) from error
        except OSError as error:
            raise CliToolError(
                "CONFIG_UNAVAILABLE",
                "The server-managed profile config could not be read.",
                4,
            ) from error
        if (
            config.get_db_path() != str(database_path)
            or config.get_images_path() != str(photo_path)
        ):
            raise CliToolError(
                "CONFIG_PROFILE_MISMATCH",
                "The profile config does not match its registered mount locations.",
                2,
            )
        return config, database_path, photo_path

    def validate_config(self, profile_id):
        profile = self._get_profile(profile_id)
        self._config_values(
            profile,
            require_database=True,
            require_photo_root=True,
        )
        inspection = self.inspect_existing(
            profile.catalog_mount_id,
            profile.database_relative_path,
        )
        return {
            "profile_id": profile.profile_id,
            "valid": True,
            "schema_version": inspection["schema_version"],
        }

    def create_config(self, profile_id):
        profile = self._get_profile(profile_id)
        self._create_config_for_profile(profile)
        return {"profile_id": profile.profile_id, "created": True}

    def _create_config_for_profile(self, profile):
        database_path = self._database_path(profile, require_exists=False)
        photo_path = self._photo_path(profile, require_exists=False)
        config_path = self._config_path(profile, require_exists=False)
        config_directory = config_path.parent
        try:
            config_directory.mkdir(mode=0o700, exist_ok=True)
            directory_stat = config_directory.lstat()
            if stat.S_ISLNK(directory_stat.st_mode) or not stat.S_ISDIR(
                directory_stat.st_mode
            ):
                raise OSError("Config directory is not a regular directory.")
            os.chmod(config_directory, 0o700)
            resolved_directory = config_directory.resolve(strict=True)
        except OSError as error:
            raise CliToolError(
                "CONFIG_STORAGE_UNAVAILABLE",
                "The profile config directory could not be prepared.",
                4,
            ) from error
        if not _is_within(resolved_directory, self.profile_root):
            raise CliToolError(
                "CONFIG_PATH_INVALID",
                "The profile config directory resolves outside profile storage.",
                4,
            )
        if os.path.lexists(config_path):
            raise CliToolError(
                "CONFIG_EXISTS",
                "A profile config already exists; refusing to overwrite it.",
                3,
            )

        settings = {
            Config.KEY_DB_PATH: str(database_path),
            Config.KEY_IMAGES_PATH: str(photo_path),
            Config.KEY_IMAGE_EXTENSIONS: list(Config.VAL_DEFAULT_IMAGE_EXTENSIONS),
        }
        config = Config()
        config.make_default_config()
        config.settings = settings
        config.db_path = settings[Config.KEY_DB_PATH]
        config.images_path = settings[Config.KEY_IMAGES_PATH]
        config.image_extensions = settings[Config.KEY_IMAGE_EXTENSIONS]
        if not config.check_config():
            raise CliToolError(
                "CONFIG_INVALID",
                "The generated profile config failed validation.",
                2,
            )

        return self._write_config(config_path, settings)

    def _write_config(self, config_path, settings):
        temporary_path = None
        linked = False
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(config_path.parent),
                prefix=".profile-config-",
                suffix=".tmp",
                delete=False,
            ) as temporary_file:
                temporary_path = Path(temporary_file.name)
                os.fchmod(temporary_file.fileno(), 0o600)
                json.dump(settings, temporary_file, indent=2)
                temporary_file.write("\n")
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.link(str(temporary_path), str(config_path))
            linked = True
            directory_fd = os.open(
                str(config_path.parent),
                os.O_RDONLY | getattr(os, "O_DIRECTORY", 0),
            )
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
            return config_path.lstat()
        except FileExistsError as error:
            raise CliToolError(
                "CONFIG_EXISTS",
                "A profile config already exists; refusing to overwrite it.",
                3,
            ) from error
        except OSError as error:
            if linked:
                try:
                    config_path.unlink()
                except OSError as cleanup_error:
                    raise CliToolError(
                        "CONFIG_CLEANUP_FAILED",
                        "The failed config write could not be rolled back.",
                        4,
                    ) from cleanup_error
            raise CliToolError(
                "CONFIG_WRITE_FAILED",
                "The profile config could not be written.",
                4,
            ) from error
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink()
                except FileNotFoundError:
                    pass
                except OSError as error:
                    if linked:
                        try:
                            config_path.unlink()
                        except OSError as cleanup_error:
                            raise CliToolError(
                                "CONFIG_CLEANUP_FAILED",
                                "The failed config write could not be rolled back.",
                                4,
                            ) from cleanup_error
                    raise CliToolError(
                        "CONFIG_TEMP_CLEANUP_FAILED",
                        "A temporary config file could not be removed.",
                        4,
                    ) from error

    def register_existing(
        self,
        display_name,
        owner_uid,
        allowed_uids,
        catalog_mount_id,
        database_relative_path,
        photo_mount_id,
        photo_root_relative_path,
    ):
        return self.register_existing_profile(
            display_name=display_name,
            owner_uid=owner_uid,
            allowed_uids=allowed_uids,
            catalog_mount_id=catalog_mount_id,
            database_relative_path=database_relative_path,
            photo_mount_id=photo_mount_id,
            photo_root_relative_path=photo_root_relative_path,
        )

    @contextmanager
    def _provisioning_lock(self):
        try:
            root_stat = self.profile_root.lstat()
            if stat.S_ISLNK(root_stat.st_mode) or not stat.S_ISDIR(root_stat.st_mode):
                raise OSError("Profile root is not a regular directory.")
            descriptor = os.open(
                str(self.profile_root / ".provisioning.lock"),
                os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
        except OSError as error:
            raise CliToolError(
                "PROFILE_STORAGE_UNAVAILABLE",
                "The profile transaction lock could not be opened.",
                4,
            ) from error
        acquired = False
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX)
            except OSError as error:
                raise CliToolError(
                    "PROFILE_STORAGE_UNAVAILABLE",
                    "The profile transaction lock could not be acquired.",
                    4,
                ) from error
            acquired = True
            yield
        finally:
            try:
                if acquired:
                    fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)

    def _reload_mount_inventory(self):
        self.mounts = MountInventory.load(
            self.profile_root / MOUNT_INVENTORY_FILENAME
        )

    def _create_profile_record(
        self,
        display_name,
        owner_uid,
        allowed_uids,
        catalog_mount_id,
        database_relative_path,
        photo_mount_id,
        photo_root_relative_path,
    ):
        try:
            return self.registry.create_profile_record(
                display_name=display_name,
                owner_uid=owner_uid,
                allowed_uids=allowed_uids,
                catalog_mount_id=catalog_mount_id,
                database_relative_path=database_relative_path,
                photo_mount_id=photo_mount_id,
                photo_root_relative_path=photo_root_relative_path,
            )
        except RegistryValidationError as error:
            raise CliToolError(
                "PROFILE_INVALID",
                str(error),
                2,
            ) from error

    def _validate_provisioning_paths(self, profile, *, database_exists):
        try:
            database_path = self._database_path(
                profile,
                require_exists=database_exists,
            )
        except CliToolError as error:
            if error.code != "PATH_NOT_FOUND":
                raise
            raise CliToolError(
                "DATABASE_PATH_NOT_FOUND",
                "The selected database path is not available within its mount.",
                error.exit_code,
            ) from error
        try:
            photo_path = self._photo_path(profile, require_exists=True)
        except CliToolError as error:
            if error.code != "PATH_NOT_FOUND":
                raise
            raise CliToolError(
                "PHOTO_ROOT_NOT_FOUND",
                "The selected photo-root path is not available within its mount.",
                error.exit_code,
            ) from error
        if not os.access(photo_path, os.R_OK | os.W_OK | os.X_OK):
            raise CliToolError(
                "PHOTO_ROOT_UNAVAILABLE",
                "The configured photo root is not accessible.",
                4,
            )
        config_path = self._config_path(profile, require_exists=False)
        if os.path.lexists(config_path):
            raise CliToolError(
                "CONFIG_EXISTS",
                "A profile config already exists; refusing to overwrite it.",
                3,
            )
        return database_path, config_path

    def _reject_existing_database_entry(self, profile):
        mount = self.mounts.get(profile.catalog_mount_id, "catalog")
        candidate = mount.root.joinpath(*profile.database_relative_path.split("/"))
        if os.path.lexists(candidate):
            raise CliToolError(
                "DATABASE_EXISTS",
                "The database target already exists; refusing to modify it.",
                3,
            )
        if any(os.path.lexists(path) for path in self._database_sidecars(candidate)):
            raise CliToolError(
                "DATABASE_EXISTS",
                "Database sidecar files already exist; refusing to modify them.",
                3,
            )

    @staticmethod
    def _database_sidecars(database_path):
        return tuple(
            database_path.with_name(database_path.name + suffix)
            for suffix in ("-journal", "-wal", "-shm")
        )

    def _publish_provisioned_profile(self, profile):
        try:
            self.registry.publish_profile(profile)
        except ProfileConflictError as error:
            raise CliToolError(
                "PROFILE_EXISTS",
                "The profile ID is already registered.",
                3,
            ) from error
        except RegistryStorageError as error:
            raise CliToolError(
                "PROFILE_STORAGE_UNAVAILABLE",
                "The profile could not be published.",
                4,
            ) from error
        except RegistryValidationError as error:
            raise CliToolError(
                "PROFILE_INVALID",
                "The profile record could not be validated.",
                2,
            ) from error

    def _remove_created_config(self, config_path, original_stat):
        try:
            current_stat = config_path.lstat()
        except FileNotFoundError:
            return
        except OSError as error:
            raise CliToolError(
                "CONFIG_CLEANUP_FAILED",
                "The failed profile config could not be inspected for cleanup.",
                4,
            ) from error
        if (current_stat.st_dev, current_stat.st_ino) != (
            original_stat.st_dev,
            original_stat.st_ino,
        ):
            return
        try:
            config_path.unlink()
        except OSError as error:
            raise CliToolError(
                "CONFIG_CLEANUP_FAILED",
                "The failed profile config could not be removed.",
                4,
            ) from error

    def _rollback_provisioning(
        self,
        config_path,
        config_stat,
        database_path,
        database_stat,
    ):
        failures = []
        if config_stat is not None:
            try:
                self._remove_created_config(config_path, config_stat)
            except CliToolError as error:
                failures.append(error)
        if database_stat is not None:
            try:
                self._remove_created_database(database_path, database_stat)
            except CliToolError as error:
                failures.append(error)
        return failures

    def _finish_failed_provisioning(
        self,
        original_error,
        config_path,
        config_stat,
        database_path,
        database_stat,
    ):
        rollback_failures = self._rollback_provisioning(
            config_path,
            config_stat,
            database_path,
            database_stat,
        )
        if original_error.code in {
            "CONFIG_CLEANUP_FAILED",
            "CONFIG_TEMP_CLEANUP_FAILED",
        }:
            rollback_failures.append(original_error)
        if rollback_failures:
            raise CliToolError(
                "PROFILE_ROLLBACK_FAILED",
                "Profile setup failed and one or more created files could not be removed.",
                4,
            ) from rollback_failures[0]
        raise original_error

    def register_existing_profile(
        self,
        display_name,
        owner_uid,
        allowed_uids,
        catalog_mount_id,
        database_relative_path,
        photo_mount_id,
        photo_root_relative_path,
    ):
        profile = self._create_profile_record(
            display_name,
            owner_uid,
            allowed_uids,
            catalog_mount_id,
            database_relative_path,
            photo_mount_id,
            photo_root_relative_path,
        )
        self._validate_provisioning_paths(profile, database_exists=True)
        self.inspect_existing(catalog_mount_id, database_relative_path)

        config_path = Path(profile.config_path)
        config_stat = None
        with self._provisioning_lock():
            try:
                self._reload_mount_inventory()
                self._validate_provisioning_paths(profile, database_exists=True)
                self.inspect_existing(catalog_mount_id, database_relative_path)
                config_stat = self._create_config_for_profile(profile)
                self.inspect_existing(catalog_mount_id, database_relative_path)
                self._publish_provisioned_profile(profile)
            except CliToolError as error:
                self._finish_failed_provisioning(
                    error,
                    config_path,
                    config_stat,
                    None,
                    None,
                )
        return {"profile_id": profile.profile_id, "registered": True}

    def provision_new_profile(
        self,
        display_name,
        owner_uid,
        allowed_uids,
        catalog_mount_id,
        database_relative_path,
        photo_mount_id,
        photo_root_relative_path,
    ):
        profile = self._create_profile_record(
            display_name,
            owner_uid,
            allowed_uids,
            catalog_mount_id,
            database_relative_path,
            photo_mount_id,
            photo_root_relative_path,
        )
        database_path, config_path = self._validate_provisioning_paths(
            profile,
            database_exists=False,
        )
        self._reject_existing_database_entry(profile)

        config_stat = None
        database_stat = None
        with self._provisioning_lock():
            try:
                self._reload_mount_inventory()
                database_path, config_path = self._validate_provisioning_paths(
                    profile,
                    database_exists=False,
                )
                self._reject_existing_database_entry(profile)
                database_stat = self._reserve_database_target(database_path)
                config_stat = self._create_config_for_profile(profile)
                self._run_database_tool(profile, database_path)
                self._publish_provisioned_profile(profile)
            except CliToolError as error:
                self._finish_failed_provisioning(
                    error,
                    config_path,
                    config_stat,
                    database_path,
                    database_stat,
                )
        return {"profile_id": profile.profile_id, "created": True}

    def create_database(self, profile_id):
        profile = self._get_profile(profile_id)
        _, database_path, _ = self._config_values(
            profile,
            require_database=False,
            require_photo_root=False,
        )
        self._reject_existing_database_entry(profile)
        database_stat = self._reserve_database_target(database_path)
        try:
            self._run_database_tool(profile, database_path)
        except CliToolError:
            self._remove_created_database(database_path, database_stat)
            raise
        return {"profile_id": profile.profile_id, "created": True}

    @staticmethod
    def _reserve_database_target(database_path):
        descriptor = None
        target_stat = None
        try:
            descriptor = os.open(
                str(database_path),
                os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
            target_stat = os.fstat(descriptor)
            os.close(descriptor)
            descriptor = None
        except FileExistsError as error:
            if descriptor is not None:
                os.close(descriptor)
            raise CliToolError(
                "DATABASE_EXISTS",
                "The database target already exists; refusing to modify it.",
                3,
            ) from error
        except OSError as error:
            if descriptor is not None:
                os.close(descriptor)
            if target_stat is not None:
                self._remove_created_database(database_path, target_stat)
            raise CliToolError(
                "DATABASE_CREATE_FAILED",
                "The database target could not be prepared.",
                4,
            ) from error

        return target_stat

    def _run_database_tool(self, profile, database_path):
        script_path = Path(__file__).resolve().parents[1] / "scripts" / "create_db.py"
        command = [
            sys.executable,
            str(script_path),
            "--config",
            str(profile.config_path),
            "--output",
            "json",
        ]
        try:
            result = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=self.tool_timeout,
            )
        except subprocess.TimeoutExpired as error:
            raise CliToolError(
                "TOOL_TIMEOUT",
                "The database creation tool timed out.",
                4,
            ) from error
        except OSError as error:
            raise CliToolError(
                "DATABASE_CREATE_FAILED",
                "The database creation tool could not be started.",
                4,
            ) from error

        try:
            payload = json.loads(result.stdout)
        except (json.JSONDecodeError, TypeError) as error:
            raise CliToolError(
                "CHILD_TOOL_INVALID_OUTPUT",
                "The database creation tool returned an invalid response.",
                4,
            ) from error
        if (
            result.returncode != 0
            or not isinstance(payload, dict)
            or payload.get("schema_version") != 1
            or payload.get("ok") is not True
            or not isinstance(payload.get("data"), dict)
            or payload["data"].get("created") is not True
        ):
            exit_code = result.returncode if result.returncode in (2, 3, 4) else 4
            error_code = "DATABASE_CREATE_FAILED"
            if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
                child_code = payload["error"].get("code")
                if isinstance(child_code, str) and re.fullmatch(
                    r"[A-Z][A-Z0-9_]*", child_code
                ):
                    error_code = child_code
            raise CliToolError(
                error_code,
                "The database creation tool failed.",
                exit_code,
            )
        self.inspect_existing(
            profile.catalog_mount_id,
            profile.database_relative_path,
        )

    @staticmethod
    def _remove_created_database(database_path, original_stat):
        try:
            current_stat = database_path.lstat()
        except FileNotFoundError:
            return
        except OSError as error:
            raise CliToolError(
                "DATABASE_CLEANUP_FAILED",
                "The failed database target could not be inspected for cleanup.",
                4,
            ) from error
        if (current_stat.st_dev, current_stat.st_ino) != (
            original_stat.st_dev,
            original_stat.st_ino,
        ):
            return
        for sidecar_path in ProfileTool._database_sidecars(database_path):
            try:
                sidecar_stat = sidecar_path.lstat()
            except FileNotFoundError:
                continue
            except OSError as error:
                raise CliToolError(
                    "DATABASE_CLEANUP_FAILED",
                    "A failed database sidecar could not be inspected for cleanup.",
                    4,
                ) from error
            if not stat.S_ISREG(sidecar_stat.st_mode):
                raise CliToolError(
                    "DATABASE_CLEANUP_FAILED",
                    "A failed database sidecar is not a regular file.",
                    4,
                )
            try:
                current_sidecar_stat = sidecar_path.lstat()
                if (current_sidecar_stat.st_dev, current_sidecar_stat.st_ino) == (
                    sidecar_stat.st_dev,
                    sidecar_stat.st_ino,
                ):
                    sidecar_path.unlink()
            except FileNotFoundError:
                continue
            except OSError as error:
                raise CliToolError(
                    "DATABASE_CLEANUP_FAILED",
                    "A failed database sidecar could not be removed.",
                    4,
                ) from error
        try:
            database_path.unlink()
        except OSError as error:
            raise CliToolError(
                "DATABASE_CLEANUP_FAILED",
                "The failed database target could not be removed.",
                4,
            ) from error


class _DuplicateJSONKeyError(ValueError):
    pass


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateJSONKeyError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def _is_within(path, root):
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True
