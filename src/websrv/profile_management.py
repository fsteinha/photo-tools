"""Trusted administrator operations for profile membership management.

This module backs the administrator Profiles page (CR-0002). It resolves
submitted account names against the managed, container-local account state —
never against browser-supplied UIDs or roles — and mutates only the
per-profile ``allowed_uids`` allowlist through the registry's atomic write
path. Profile identity, storage locations, and ownership are preserved.
"""

from .profile_registry import (
    ProfileNotFoundError,
    ProfileRegistryError,
    RegistryNotFoundError,
    RegistryStorageError,
    RegistryValidationError,
)


class ProfileManagementError(Exception):
    """Safe, actionable failure suitable for display to an administrator."""

    def __init__(self, message, status_code=400, code="PROFILE_MANAGEMENT_ERROR"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


class ProfileManagementService:
    """Administrator-only listing and membership changes for profiles.

    ``is_administrator`` is a trusted adapter (for example a check against the
    container-local administrator group). ``account_manager`` must expose
    ``list_accounts()`` returning dicts with ``username``, ``uid``, and
    ``active`` keys, matching the managed Linux account state.
    """

    def __init__(self, registry, account_manager, is_administrator):
        if registry is None:
            raise TypeError("A profile registry is required.")
        if not callable(is_administrator):
            raise TypeError("A trusted administrator check is required.")
        self.registry = registry
        self.account_manager = account_manager
        self.is_administrator = is_administrator

    def _require_administrator(self, principal):
        try:
            allowed = self.is_administrator(principal)
        except Exception:
            allowed = False
        if allowed is not True:
            raise ProfileManagementError(
                "Administrator access is required.",
                status_code=403,
                code="PROFILE_ADMIN_REQUIRED",
            )

    def _managed_accounts(self, *, required=True):
        manager = self.account_manager
        if manager is None:
            if required:
                raise ProfileManagementError(
                    "Account management is unavailable in this deployment.",
                    status_code=503,
                    code="ACCOUNT_MANAGER_UNAVAILABLE",
                )
            return None
        try:
            accounts = manager.list_accounts()
        except Exception as error:
            if required:
                raise ProfileManagementError(
                    "The managed account list could not be loaded.",
                    status_code=503,
                    code="ACCOUNT_LIST_UNAVAILABLE",
                ) from error
            return None
        return [account for account in accounts if isinstance(account, dict)]

    @staticmethod
    def _account_view(account):
        return {
            "username": account.get("username"),
            "uid": account.get("uid"),
            "active": bool(account.get("active")),
        }

    def list_accounts(self, principal):
        """Return the managed accounts (safe metadata only) for form display."""
        self._require_administrator(principal)
        accounts = [self._account_view(a) for a in self._managed_accounts()]
        return sorted(accounts, key=lambda item: str(item["username"]))

    def list_profiles(self, principal):
        """Return every registered profile with its resolved membership."""
        self._require_administrator(principal)
        accounts = self._managed_accounts(required=False) or []
        by_uid = {account["uid"]: account for account in accounts}
        try:
            records = self.registry.list_for_management()
        except RegistryNotFoundError:
            records = ()
        except RegistryStorageError as error:
            raise ProfileManagementError(
                "The profile registry is unavailable.",
                status_code=503,
                code="REGISTRY_UNAVAILABLE",
            ) from error

        summaries = []
        for record in records:
            members = []
            for uid in record.allowed_uids:
                account = by_uid.get(uid)
                members.append(
                    {
                        "uid": uid,
                        "username": account["username"] if account else None,
                        "active": bool(account["active"]) if account else False,
                    }
                )
            owner = by_uid.get(record.owner_uid)
            summaries.append(
                {
                    "profile_id": record.profile_id,
                    "display_name": record.display_name,
                    "owner_uid": record.owner_uid,
                    "owner_username": owner["username"] if owner else None,
                    "catalog_mount_id": record.catalog_mount_id,
                    "database_relative_path": record.database_relative_path,
                    "photo_mount_id": record.photo_mount_id,
                    "photo_root_relative_path": record.photo_root_relative_path,
                    "allowed": members,
                }
            )
        return summaries

    def set_profile_access(self, principal, profile_id, allowed_usernames):
        """Replace a profile's allowlist with the named accounts.

        Usernames must resolve to existing, active, managed accounts. Returns
        ``(profile_summary, granted, revoked)`` where the last two are lists
        of usernames that gained and lost access.
        """
        self._require_administrator(principal)
        if not isinstance(profile_id, str) or not profile_id:
            raise ProfileManagementError(
                "Select a valid profile.",
                status_code=400,
                code="PROFILE_INVALID",
            )
        if not isinstance(allowed_usernames, (list, tuple)):
            raise ProfileManagementError(
                "Select the accounts that may use this profile.",
                status_code=400,
                code="ACCOUNT_LIST_INVALID",
            )
        names = []
        seen = set()
        for raw in allowed_usernames:
            if not isinstance(raw, str):
                raise ProfileManagementError(
                    "Select the accounts that may use this profile.",
                    status_code=400,
                    code="ACCOUNT_LIST_INVALID",
                )
            name = raw.strip()
            if not name:
                continue
            if name in seen:
                continue
            seen.add(name)
            names.append(name)

        accounts = self._managed_accounts()
        by_name = {account.get("username"): account for account in accounts}
        members = []
        for name in names:
            account = by_name.get(name)
            if account is None:
                raise ProfileManagementError(
                    f"The account \"{name}\" is not a managed Photo Tools account.",
                    status_code=400,
                    code="ACCOUNT_UNKNOWN",
                )
            if not account.get("active"):
                raise ProfileManagementError(
                    f"The account \"{name}\" is disabled and cannot be granted access.",
                    status_code=400,
                    code="ACCOUNT_INACTIVE",
                )
            members.append(account)

        uids = [account["uid"] for account in members]
        try:
            before = self.registry.list_for_management()
            before_record = next(
                (record for record in before if record.profile_id == profile_id),
                None,
            )
        except RegistryNotFoundError:
            before_record = None
        except RegistryStorageError as error:
            raise ProfileManagementError(
                "The profile registry is unavailable.",
                status_code=503,
                code="REGISTRY_UNAVAILABLE",
            ) from error
        previous = set(before_record.allowed_uids) if before_record else None
        try:
            record = self.registry.set_allowed_uids(profile_id, uids)
        except ProfileNotFoundError as error:
            raise ProfileManagementError(
                "The requested profile is not registered.",
                status_code=404,
                code="PROFILE_NOT_FOUND",
            ) from error
        except RegistryValidationError as error:
            raise ProfileManagementError(
                "The profile or account selection is invalid.",
                status_code=400,
                code="PROFILE_INVALID",
            ) from error
        except RegistryStorageError as error:
            raise ProfileManagementError(
                "The profile registry could not be updated.",
                status_code=503,
                code="REGISTRY_UNAVAILABLE",
            ) from error
        except ProfileRegistryError as error:
            raise ProfileManagementError(
                "The profile registry could not be updated.",
                status_code=503,
                code="REGISTRY_UNAVAILABLE",
            ) from error

        if previous is None:
            granted = [account["username"] for account in members]
            revoked = []
        else:
            new_uids = set(uids)
            uid_to_name = {account["uid"]: account["username"] for account in accounts}
            granted = [
                uid_to_name.get(uid, f"uid-{uid}")
                for uid in sorted(new_uids - previous)
            ]
            revoked = [
                uid_to_name.get(uid, f"uid-{uid}") for uid in sorted(previous - new_uids)
            ]
        return {
            "profile_id": record.profile_id,
            "display_name": record.display_name,
            "allowed_usernames": [account["username"] for account in members],
            "granted": granted,
            "revoked": revoked,
        }
