"""WSGI entry point for the Photo Tools web server."""

import grp
import os
import pwd
from pathlib import Path

from .app import create_app
from .account_service import AccountService
from .collections import DEFAULT_COLLECTIONS_ROOT
from .pam_auth import verify_local_credentials
from .profile_registry import ProfileRegistry
from .profile_setup import ProfileSetupService, UnknownSetupUserError
from .profile_tool import ProfileTool
from .runner import ToolRunner


def _required_directory(environment, key, default):
    value = environment.get(key, default)
    path = Path(value)
    if not path.is_absolute():
        raise RuntimeError(f"{key} must be an absolute path.")
    if not path.is_dir():
        raise RuntimeError(f"{key} is unavailable.")
    return str(path)


def _admin_group_check(uid, group_name):
    try:
        account = pwd.getpwuid(uid)
        group = grp.getgrnam(group_name)
        return group.gr_gid in os.getgrouplist(account.pw_name, account.pw_gid)
    except (KeyError, OSError):
        return False


def _resolve_setup_users(owner_username, allowed_usernames):
    try:
        owner_uid = pwd.getpwnam(owner_username).pw_uid
        allowed_uids = [pwd.getpwnam(username).pw_uid for username in allowed_usernames]
    except KeyError as error:
        raise UnknownSetupUserError from error
    return owner_uid, allowed_uids


def create_deployment_app(environment=None):
    """Create the configured Flask app from stable in-container deployment paths."""
    environment = os.environ if environment is None else environment
    profile_root = _required_directory(
        environment,
        "PHOTO_TOOLS_PROFILE_ROOT",
        "/var/lib/photo-tools/profiles",
    )
    collections_root = _required_directory(
        environment,
        "PHOTO_TOOLS_COLLECTIONS_ROOT",
        DEFAULT_COLLECTIONS_ROOT,
    )
    account_root = _required_directory(
        environment,
        "PHOTO_TOOLS_ACCOUNT_ROOT",
        "/var/lib/photo-tools/accounts",
    )
    catalog_root = _required_directory(
        environment,
        "PHOTO_TOOLS_CATALOG_ROOT",
        "/mnt/photo-data/catalogs",
    )
    photo_root = _required_directory(
        environment,
        "PHOTO_TOOLS_PHOTO_ROOT",
        "/mnt/photo-data/photos",
    )
    registry = ProfileRegistry(profile_root)
    profile_tool = ProfileTool(profile_root)
    expected_mount_roots = {
        "catalog": Path(catalog_root).resolve(strict=True),
        "photos": Path(photo_root).resolve(strict=True),
    }
    for kind, expected_root in expected_mount_roots.items():
        actual_roots = {
            mount.root
            for mount in profile_tool.mounts.mounts.values()
            if mount.kind == kind
        }
        if actual_roots != {expected_root}:
            raise RuntimeError(f"The configured {kind} mount inventory does not match the deployment.")
    setup_service = ProfileSetupService(
        profile_tool,
        is_administrator=lambda uid: _admin_group_check(uid, "photo-admin"),
        resolve_users=_resolve_setup_users,
    )
    account_manager = AccountService()
    strict_https = environment.get("PHOTO_TOOLS_STRICT_HTTPS", "true").lower() == "true"
    config = {
        "secure_cookies": strict_https,
        "strict_https": strict_https,
        "max_content_length": int(environment.get("PHOTO_TOOLS_MAX_CONTENT_LENGTH", str(10 * 1024 * 1024))),
        "max_upload_bytes": int(environment.get("PHOTO_TOOLS_MAX_UPLOAD_BYTES", str(10 * 1024 * 1024))),
    }
    return create_app(
        config,
        auth={
            "verifier": verify_local_credentials,
            "session_validator": account_manager.is_session_valid,
            "session_epoch_provider": account_manager.session_epoch,
        },
        routes={
            "profile_registry": registry,
            "runner": ToolRunner(),
            "collections_root": collections_root,
            "profile_root": profile_root,
            "jobs_dir": environment.get(
                "PHOTO_TOOLS_JOB_DIR",
                str(Path(profile_root) / "jobs"),
            ),
            "export_dir": environment.get(
                "PHOTO_TOOLS_EXPORT_DIR",
                "/tmp/photo-tools-exports",
            ),
            "staging_root": environment.get(
                "PHOTO_TOOLS_STAGING_ROOT",
                "/tmp/photo-tools-staging",
            ),
            "admin_group_check": _admin_group_check,
            "account_manager": account_manager,
            "setup_service": setup_service,
        },
    )


app = create_deployment_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000)
