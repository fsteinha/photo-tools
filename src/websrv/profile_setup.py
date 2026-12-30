"""Administrator-facing orchestration for profile setup workflows."""

from dataclasses import dataclass

from lib.cli_output import CliToolError


class ProfileSetupError(Exception):
    """A safe setup failure suitable for presentation by a web controller."""

    def __init__(self, code, message, status_code):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class UnknownSetupUserError(Exception):
    """The trusted account resolver could not find a selected local user."""


@dataclass(frozen=True)
class SetupMountChoice:
    mount_id: str
    kind: str


@dataclass(frozen=True)
class SetupInspection:
    valid: bool
    integrity: str
    schema_version: str


@dataclass(frozen=True)
class ProfileSetupRequest:
    mode: str
    display_name: str
    catalog_mount_id: str
    database_relative_path: str
    photo_mount_id: str
    photo_root_relative_path: str
    owner_username: str
    allowed_usernames: tuple
    confirmed: bool


@dataclass(frozen=True)
class ProfileSetupResult:
    mode: str
    profile_id: str
    display_name: str


_SAFE_TOOL_MESSAGES = {
    "PROFILE_INVALID": (
        "Review the profile name, selected users, and mount-relative paths."
    ),
    "MOUNT_ID_INVALID": "Select a valid configured storage mount.",
    "MOUNT_NOT_FOUND": "The selected storage mount is no longer available.",
    "MOUNT_KIND_INVALID": "Select a mount configured for this storage type.",
    "PATH_INVALID": "Enter a normalized path relative to the selected mount.",
    "PATH_NOT_FOUND": "The selected path is not available within its mount.",
    "DATABASE_PATH_NOT_FOUND": "The selected database path is not available within its mount.",
    "PHOTO_ROOT_NOT_FOUND": "The selected photo-root path is not available within its mount.",
    "PATH_OUTSIDE_MOUNT": "The selected path is outside its configured mount.",
    "PATH_TYPE_INVALID": "The selected path has the wrong filesystem type.",
    "DATABASE_PARENT_NOT_FOUND": "The database parent directory must already exist.",
    "DATABASE_NOT_WRITABLE": (
        "The database parent directory must be writable and searchable by the "
        "web service (UID/GID 10001). Grant it access, then retry."
    ),
    "PHOTO_ROOT_UNAVAILABLE": "The selected photo directory is not available.",
    "DATABASE_EXISTS": "The database target or its sidecars already exist.",
    "PROFILE_EXISTS": "This profile could not be created because it already exists.",
    "CONFIG_EXISTS": "The profile config already exists; it was not overwritten.",
    "DATABASE_INVALID": "The selected database failed integrity validation.",
    "DATABASE_SCHEMA_UNSUPPORTED": (
        "The selected database has an unsupported schema. Migrate it explicitly "
        "before setup."
    ),
    "DATABASE_UNREADABLE": "The selected database is not readable.",
    "DATABASE_UNAVAILABLE": "The selected database could not be inspected.",
    "MOUNT_INVENTORY_NOT_FOUND": "The configured storage mounts are unavailable.",
    "MOUNT_INVENTORY_UNAVAILABLE": "The configured storage mounts could not be read.",
    "MOUNT_ROOT_UNAVAILABLE": "A configured storage mount is unavailable.",
    "TOOL_TIMEOUT": "Database setup timed out. Check its status before retrying.",
    "PROFILE_ROLLBACK_FAILED": (
        "Setup failed and cleanup was incomplete. An administrator must inspect "
        "the affected storage before retrying."
    ),
    "PROFILE_STORAGE_UNAVAILABLE": "Profile storage is unavailable.",
    "DATABASE_CREATE_FAILED": "The new database could not be created.",
    "CHILD_TOOL_INVALID_OUTPUT": "The database tool returned an invalid response.",
    "CONFIG_STORAGE_UNAVAILABLE": "The generated profile config could not be saved.",
    "CONFIG_WRITE_FAILED": "The generated profile config could not be saved.",
    "CONFIG_CLEANUP_FAILED": "Profile setup cleanup did not complete.",
    "CONFIG_TEMP_CLEANUP_FAILED": "Profile setup cleanup did not complete.",
}


class ProfileSetupService:
    """Validate setup requests and delegate mutations to the P2-T03 coordinator.

    ``is_administrator`` and ``resolve_users`` are trusted application adapters.
    They must use authenticated container-local identities, never request fields
    supplied as UIDs or role flags.
    """

    CREATE_NEW = "create-new"
    REGISTER_EXISTING = "register-existing"

    def __init__(self, profile_tool, is_administrator, resolve_users):
        if not callable(is_administrator) or not callable(resolve_users):
            raise TypeError("Trusted administrator and account resolvers are required.")
        self.profile_tool = profile_tool
        self.is_administrator = is_administrator
        self.resolve_users = resolve_users

    def _require_administrator(self, principal):
        if self.is_administrator(principal) is not True:
            raise ProfileSetupError(
                "SETUP_FORBIDDEN",
                "Administrator access is required for profile setup.",
                403,
            )

    def _map_tool_error(self, error, *, path_label=None, relative_path=None):
        if error.code == "PROFILE_INVALID":
            message = error.message
        else:
            message = _SAFE_TOOL_MESSAGES.get(
                error.code,
                "Profile setup could not be completed. Contact an administrator.",
            )
        if path_label and isinstance(relative_path, str):
            message = (
                f"The selected {path_label} path '{relative_path}' is not "
                "available within its mount."
            )
        status_code = {
            2: 400,
            3: 409,
            4: 500,
        }.get(error.exit_code, 500)
        raise ProfileSetupError(error.code, message, status_code) from error

    def list_mount_choices(self, principal):
        self._require_administrator(principal)
        try:
            self.profile_tool._reload_mount_inventory()
        except CliToolError as error:
            self._map_tool_error(error)
        return tuple(
            SetupMountChoice(mount.mount_id, mount.kind)
            for mount in sorted(
                self.profile_tool.mounts.mounts.values(),
                key=lambda item: (item.kind, item.mount_id),
            )
        )

    def inspect_existing_database(
        self,
        principal,
        catalog_mount_id,
        database_relative_path,
    ):
        self._require_administrator(principal)
        self._require_text(catalog_mount_id, "catalog_mount_id")
        self._require_text(database_relative_path, "database_relative_path")
        try:
            result = self.profile_tool.inspect_existing(
                catalog_mount_id,
                database_relative_path,
            )
        except CliToolError as error:
            self._map_tool_error(
                error,
                path_label="database" if error.code == "PATH_NOT_FOUND" else None,
                relative_path=database_relative_path,
            )
        return SetupInspection(
            valid=result["valid"],
            integrity=result["integrity"],
            schema_version=result["schema_version"],
        )

    def submit(self, principal, request):
        self._require_administrator(principal)
        self._validate_request(request)
        try:
            owner_uid, allowed_uids = self.resolve_users(
                request.owner_username,
                request.allowed_usernames,
            )
        except UnknownSetupUserError as error:
            raise ProfileSetupError(
                "PROFILE_USER_NOT_FOUND",
                "One or more selected container users are unavailable.",
                400,
            ) from error
        self._validate_resolved_users(owner_uid, allowed_uids)

        operation = (
            self.profile_tool.provision_new_profile
            if request.mode == self.CREATE_NEW
            else self.profile_tool.register_existing_profile
        )
        try:
            result = operation(
                display_name=request.display_name,
                owner_uid=owner_uid,
                allowed_uids=allowed_uids,
                catalog_mount_id=request.catalog_mount_id,
                database_relative_path=request.database_relative_path,
                photo_mount_id=request.photo_mount_id,
                photo_root_relative_path=request.photo_root_relative_path,
            )
        except CliToolError as error:
            path_label, relative_path = {
                "DATABASE_PATH_NOT_FOUND": ("database", request.database_relative_path),
                "PHOTO_ROOT_NOT_FOUND": ("photo-root", request.photo_root_relative_path),
            }.get(error.code, (None, None))
            self._map_tool_error(
                error,
                path_label=path_label,
                relative_path=relative_path,
            )

        expected_status = "created" if request.mode == self.CREATE_NEW else "registered"
        if (
            not isinstance(result, dict)
            or result.get(expected_status) is not True
            or not isinstance(result.get("profile_id"), str)
        ):
            raise ProfileSetupError(
                "PROFILE_SETUP_FAILED",
                "Profile setup returned an invalid result. Contact an administrator.",
                500,
            )
        return ProfileSetupResult(
            mode=request.mode,
            profile_id=result["profile_id"],
            display_name=request.display_name,
        )

    def _validate_request(self, request):
        if not isinstance(request, ProfileSetupRequest):
            raise ProfileSetupError(
                "INVALID_SETUP_REQUEST",
                "The setup request is invalid.",
                400,
            )
        if request.mode not in (self.CREATE_NEW, self.REGISTER_EXISTING):
            raise ProfileSetupError(
                "INVALID_SETUP_REQUEST",
                "Choose either new-database setup or existing-database registration.",
                400,
            )
        if request.confirmed is not True:
            raise ProfileSetupError(
                "SETUP_CONFIRMATION_REQUIRED",
                "Confirm the selected profile setup operation to continue.",
                400,
            )
        self._require_text(request.display_name, "display_name")
        if not request.display_name.strip():
            raise ProfileSetupError(
                "INVALID_SETUP_REQUEST",
                "Enter a profile name.",
                400,
            )
        self._require_text(request.catalog_mount_id, "catalog_mount_id")
        self._require_text(request.database_relative_path, "database_relative_path")
        self._require_text(request.photo_mount_id, "photo_mount_id")
        if not isinstance(request.photo_root_relative_path, str):
            raise ProfileSetupError(
                "INVALID_SETUP_REQUEST",
                "Enter a path relative to the selected photo mount.",
                400,
            )
        self._require_text(request.owner_username, "owner_username")
        usernames = request.allowed_usernames
        if (
            not isinstance(usernames, (list, tuple))
            or not usernames
            or any(
                not isinstance(username, str) or not username
                for username in usernames
            )
            or len(usernames) != len(set(usernames))
        ):
            raise ProfileSetupError(
                "INVALID_SETUP_REQUEST",
                "Select at least one valid user who may access this profile.",
                400,
            )

    @staticmethod
    def _require_text(value, field_name):
        if not isinstance(value, str) or not value:
            raise ProfileSetupError(
                "INVALID_SETUP_REQUEST",
                f"Enter a valid {field_name.replace('_', ' ')}.",
                400,
            )

    @staticmethod
    def _validate_resolved_users(owner_uid, allowed_uids):
        if (
            isinstance(owner_uid, bool)
            or not isinstance(owner_uid, int)
            or owner_uid < 0
            or not isinstance(allowed_uids, (list, tuple))
            or not allowed_uids
            or any(
                isinstance(uid, bool) or not isinstance(uid, int) or uid < 0
                for uid in allowed_uids
            )
            or len(allowed_uids) != len(set(allowed_uids))
        ):
            raise ProfileSetupError(
                "SETUP_IDENTITY_INVALID",
                "The selected container users could not be validated.",
                500,
            )
