"""Read-only startup and per-profile configuration readiness checks."""

import stat
from dataclasses import dataclass
from pathlib import Path

from lib.cli_output import CliToolError

from .profile_registry import (
    ProfileAccessDeniedError,
    ProfileNotFoundError,
    ProfileRegistry,
    RegistryNotFoundError,
    RegistryStorageError,
    RegistryValidationError,
)
from .profile_tool import ProfileTool


class ProfileConfigGuardError(Exception):
    """A safe failure while checking registry or profile readiness."""

    def __init__(self, code, message, status_code):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class ProfileConfigState:
    SETUP_REQUIRED = "SETUP_REQUIRED"
    PROFILES_REGISTERED = "PROFILES_REGISTERED"
    PROFILES_AVAILABLE = "PROFILES_AVAILABLE"
    NO_ACCESSIBLE_PROFILE = "NO_ACCESSIBLE_PROFILE"
    PROFILE_UNAVAILABLE = "PROFILE_UNAVAILABLE"
    PROFILE_CONFIG_MISSING = "PROFILE_CONFIG_MISSING"
    PROFILE_CONFIG_INVALID = "PROFILE_CONFIG_INVALID"
    READY = "READY"


@dataclass(frozen=True)
class RegistryReadiness:
    state: str
    reason: str = ""


@dataclass(frozen=True)
class ProfileChoice:
    profile_id: str
    display_name: str


@dataclass(frozen=True)
class UserProfileReadiness:
    state: str
    profiles: tuple


@dataclass(frozen=True)
class ProfileResolution:
    state: str
    profile: object = None
    schema_version: str = ""


_SAFE_TOOL_MESSAGES = {
    "CONFIG_UNAVAILABLE": "The selected profile config could not be read.",
    "CONFIG_STORAGE_UNAVAILABLE": "The selected profile config is unavailable.",
    "DATABASE_INVALID": "The selected profile database failed integrity validation.",
    "DATABASE_SCHEMA_UNSUPPORTED": "The selected profile database schema is unsupported.",
    "DATABASE_UNAVAILABLE": "The selected profile database could not be checked.",
    "DATABASE_UNREADABLE": "The selected profile database is not readable.",
    "MOUNT_INVENTORY_INVALID": "The configured storage mounts are invalid.",
    "MOUNT_INVENTORY_NOT_FOUND": "The configured storage mounts are unavailable.",
    "MOUNT_INVENTORY_UNAVAILABLE": "The configured storage mounts could not be read.",
    "MOUNT_NOT_FOUND": "A storage mount required by this profile is unavailable.",
    "MOUNT_ROOT_UNAVAILABLE": "A configured storage mount is unavailable.",
    "PATH_NOT_FOUND": "A path required by this profile is unavailable.",
    "PATH_OUTSIDE_MOUNT": "A profile path is outside its configured storage mount.",
    "PROFILE_STORAGE_UNAVAILABLE": "Profile storage is unavailable.",
}


class ProfileConfigGuard:
    """Resolve first-run and profile readiness without creating defaults.

    Global registry inspection is for an administrator-authorized caller.
    Per-user methods must receive the authenticated container-local UID.
    """

    def __init__(self, profile_root, profile_tool_factory=None):
        self.profile_root = Path(profile_root)
        try:
            self.registry = ProfileRegistry(self.profile_root)
        except (ValueError, RegistryStorageError) as error:
            raise ProfileConfigGuardError(
                "PROFILE_STORAGE_UNAVAILABLE",
                "Profile storage is unavailable.",
                500,
            ) from error
        self.profile_tool_factory = profile_tool_factory or ProfileTool

    def registry_state(self):
        """Inspect global first-run state; the caller must authorize admins."""
        try:
            profiles = self.registry.list_for_management()
        except RegistryNotFoundError:
            return RegistryReadiness(
                ProfileConfigState.SETUP_REQUIRED,
                "registry_missing",
            )
        except RegistryStorageError as error:
            self._raise_registry_storage_error(error)
        except RegistryValidationError as error:
            self._raise_registry_invalid(error)
        if not profiles:
            return RegistryReadiness(
                ProfileConfigState.SETUP_REQUIRED,
                "registry_empty",
            )
        return RegistryReadiness(ProfileConfigState.PROFILES_REGISTERED)

    def profiles_for_user(self, uid):
        self._validate_uid(uid)
        try:
            records = self.registry.list_accessible(uid)
        except RegistryNotFoundError:
            records = ()
        except RegistryStorageError as error:
            self._raise_registry_storage_error(error)
        except RegistryValidationError as error:
            self._raise_registry_invalid(error)
        choices = tuple(
            ProfileChoice(record.profile_id, record.display_name)
            for record in records
        )
        state = (
            ProfileConfigState.PROFILES_AVAILABLE
            if choices
            else ProfileConfigState.NO_ACCESSIBLE_PROFILE
        )
        return UserProfileReadiness(state, choices)

    def resolve_profile(self, uid, profile_id):
        self._validate_uid(uid)
        try:
            ProfileRegistry._validate_profile_id(profile_id)
        except RegistryValidationError:
            return ProfileResolution(ProfileConfigState.PROFILE_UNAVAILABLE)

        try:
            profile = self.registry.get_accessible(profile_id, uid)
        except (ProfileNotFoundError, ProfileAccessDeniedError, RegistryNotFoundError):
            return ProfileResolution(ProfileConfigState.PROFILE_UNAVAILABLE)
        except RegistryStorageError as error:
            self._raise_registry_storage_error(error)
        except RegistryValidationError as error:
            self._raise_registry_invalid(error)

        config_path = Path(profile.config_path)
        try:
            config_stat = config_path.lstat()
        except FileNotFoundError:
            return ProfileResolution(ProfileConfigState.PROFILE_CONFIG_MISSING)
        except OSError as error:
            raise ProfileConfigGuardError(
                "CONFIG_STORAGE_UNAVAILABLE",
                "The selected profile config could not be inspected.",
                500,
            ) from error
        if stat.S_ISLNK(config_stat.st_mode) or not stat.S_ISREG(config_stat.st_mode):
            return ProfileResolution(ProfileConfigState.PROFILE_CONFIG_INVALID)

        try:
            validation = self.profile_tool_factory(
                self.profile_root
            ).validate_config(profile_id)
        except CliToolError as error:
            if error.code == "CONFIG_NOT_FOUND":
                return ProfileResolution(ProfileConfigState.PROFILE_CONFIG_MISSING)
            if error.code in {
                "CONFIG_INVALID",
                "CONFIG_PATH_INVALID",
                "CONFIG_PROFILE_MISMATCH",
            }:
                return ProfileResolution(ProfileConfigState.PROFILE_CONFIG_INVALID)
            message = _SAFE_TOOL_MESSAGES.get(
                error.code,
                "The selected profile is not ready. Contact an administrator.",
            )
            status_code = 400 if error.exit_code == 2 else 409 if error.exit_code == 3 else 500
            raise ProfileConfigGuardError(
                error.code,
                message,
                status_code,
            ) from error
        return ProfileResolution(
            ProfileConfigState.READY,
            profile=profile,
            schema_version=validation["schema_version"],
        )

    @staticmethod
    def _validate_uid(uid):
        if isinstance(uid, bool) or not isinstance(uid, int) or uid < 0:
            raise ProfileConfigGuardError(
                "INVALID_UID",
                "The authenticated user identity is invalid.",
                400,
            )

    @staticmethod
    def _raise_registry_storage_error(error):
        raise ProfileConfigGuardError(
            "PROFILE_STORAGE_UNAVAILABLE",
            "Profile storage is unavailable.",
            500,
        ) from error

    @staticmethod
    def _raise_registry_invalid(error):
        raise ProfileConfigGuardError(
            "REGISTRY_INVALID",
            "The profile registry is invalid.",
            500,
        ) from error
