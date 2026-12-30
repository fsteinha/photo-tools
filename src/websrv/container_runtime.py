"""Root startup boundary for restoring accounts before dropping web privileges."""

import argparse
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

from .account_admin import AccountAdminError, has_administrator, restore_accounts


SERVICE_UID = 10001
SERVICE_GID = 10001


def _is_root():
    return os.geteuid() == 0


def _exec_service(command, environment):
    os.execvpe(command[0], command, environment)


def _chown_service_file(path):
    os.chown(path, SERVICE_UID, SERVICE_GID)


def _prepare_service_directory(path, mode=0o700):
    directory = Path(path)
    if not directory.is_absolute():
        raise AccountAdminError("A service data directory must be absolute.")
    try:
        directory.mkdir(mode=mode, parents=True, exist_ok=True)
        info = directory.lstat()
    except OSError as error:
        raise AccountAdminError("A service data directory is unavailable.") from error
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise AccountAdminError("A service data directory must not be a symlink.")
    os.chown(directory, SERVICE_UID, SERVICE_GID)
    os.chmod(directory, mode)


def _initialize_mount_inventory(profile_root, catalog_root, photo_root):
    profile_root = Path(profile_root)
    roots = {}
    for mount_id, kind, value in (
        ("catalogs", "catalog", catalog_root),
        ("photos", "photos", photo_root),
    ):
        path = Path(value)
        if not path.is_absolute():
            raise AccountAdminError("Configured data roots must be absolute directories.")
        try:
            roots[mount_id] = {
                "kind": kind,
                "root": str(path.resolve(strict=True)),
            }
        except OSError as error:
            raise AccountAdminError("A configured data root is unavailable.") from error
        if not path.is_dir():
            raise AccountAdminError("Configured data roots must be directories.")

    inventory = {"schema_version": 1, "mounts": roots}
    inventory_path = profile_root / "mounts.json"
    temporary_path = None
    try:
        try:
            info = inventory_path.lstat()
        except FileNotFoundError:
            info = None
        if info is not None:
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                raise AccountAdminError("The storage mount inventory is invalid.")
            try:
                existing = json.loads(inventory_path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, json.JSONDecodeError) as error:
                raise AccountAdminError("The storage mount inventory is invalid.") from error
            if existing != inventory:
                raise AccountAdminError(
                    "The stored storage mount inventory does not match this deployment."
                )
        else:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=profile_root,
                prefix=".mounts-",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temporary_path = Path(handle.name)
                os.fchmod(handle.fileno(), 0o600)
                json.dump(inventory, handle, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, inventory_path)
            temporary_path = None
        _chown_service_file(inventory_path)
        os.chmod(inventory_path, 0o600)
    except AccountAdminError:
        raise
    except OSError as error:
        raise AccountAdminError("The storage mount inventory could not be prepared.") from error
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass


def serve(
    account_root="/var/lib/photo-tools/accounts",
    home_root="/home",
    profile_root="/var/lib/photo-tools/profiles",
    collections_root="/var/lib/photo-tools/collections",
    catalog_root="/mnt/photo-data/catalogs",
    photo_root="/mnt/photo-data/photos",
    runtime_home="/var/lib/photo-tools/home",
    staging_root="/tmp/photo-tools-staging",
    export_root="/tmp/photo-tools-exports",
    bind_address="0.0.0.0",
    port=8000,
    workers=1,
    threads=4,
):
    if workers != 1:
        raise AccountAdminError(
            "Exactly one Gunicorn worker is required for in-memory sessions."
        )
    if threads < 1:
        raise AccountAdminError("The Gunicorn thread count must be positive.")
    if not _is_root():
        raise AccountAdminError("The container entrypoint must restore accounts as root.")
    restore_accounts(account_root, home_root)
    if not has_administrator(account_root):
        raise AccountAdminError(
            "No Photo Tools administrator exists. Run the operator bootstrap before starting the service."
        )

    _prepare_service_directory(profile_root)
    _initialize_mount_inventory(profile_root, catalog_root, photo_root)
    _prepare_service_directory(Path(profile_root) / "configs")
    _prepare_service_directory(Path(profile_root) / "jobs")
    _prepare_service_directory(collections_root)
    _prepare_service_directory(runtime_home)
    _prepare_service_directory(staging_root)
    _prepare_service_directory(export_root)

    environment = dict(os.environ)
    environment["HOME"] = str(runtime_home)
    command = [
        "setpriv",
        f"--reuid={SERVICE_UID}",
        f"--regid={SERVICE_GID}",
        "--clear-groups",
        "--",
        "gunicorn",
        "--bind",
        f"{bind_address}:{port}",
        "--worker-class",
        "gthread",
        "--workers",
        str(workers),
        "--threads",
        str(threads),
        "--access-logfile",
        "-",
        "websrv.wsgi:app",
    ]
    try:
        _exec_service(command, environment)
    except OSError as error:
        raise AccountAdminError("The unprivileged web service could not be started.") from error


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "account":
        from .account_admin import main as account_main

        return account_main(argv[1:])

    parser = argparse.ArgumentParser(description="Start the Photo Tools web service.")
    parser.add_argument("command", nargs="?", choices=("serve",), default="serve")
    parser.add_argument(
        "--account-root",
        default=os.environ.get("PHOTO_TOOLS_ACCOUNT_ROOT", "/var/lib/photo-tools/accounts"),
    )
    parser.add_argument("--home-root", default=os.environ.get("PHOTO_TOOLS_HOME_ROOT", "/home"))
    parser.add_argument(
        "--profile-root",
        default=os.environ.get("PHOTO_TOOLS_PROFILE_ROOT", "/var/lib/photo-tools/profiles"),
    )
    parser.add_argument(
        "--collections-root",
        default=os.environ.get("PHOTO_TOOLS_COLLECTIONS_ROOT", "/var/lib/photo-tools/collections"),
    )
    parser.add_argument(
        "--catalog-root",
        default=os.environ.get("PHOTO_TOOLS_CATALOG_ROOT", "/mnt/photo-data/catalogs"),
    )
    parser.add_argument(
        "--photo-root",
        default=os.environ.get("PHOTO_TOOLS_PHOTO_ROOT", "/mnt/photo-data/photos"),
    )
    parser.add_argument(
        "--runtime-home",
        default=os.environ.get("PHOTO_TOOLS_RUNTIME_HOME", "/var/lib/photo-tools/home"),
    )
    parser.add_argument(
        "--staging-root",
        default=os.environ.get("PHOTO_TOOLS_STAGING_ROOT", "/tmp/photo-tools-staging"),
    )
    parser.add_argument(
        "--export-root",
        default=os.environ.get("PHOTO_TOOLS_EXPORT_DIR", "/tmp/photo-tools-exports"),
    )
    parser.add_argument("--bind-address", default=os.environ.get("PHOTO_TOOLS_BIND", "0.0.0.0"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PHOTO_TOOLS_PORT", "8000")))
    parser.add_argument("--workers", type=int, default=int(os.environ.get("PHOTO_TOOLS_WORKERS", "1")))
    parser.add_argument("--threads", type=int, default=int(os.environ.get("PHOTO_TOOLS_THREADS", "4")))
    args = parser.parse_args(argv)
    if args.port < 1 or args.port > 65535:
        parser.error("--port must be 1..65535.")
    if args.workers != 1:
        parser.error("Exactly one Gunicorn worker is required for in-memory sessions.")
    if args.threads < 1:
        parser.error("--threads must be positive.")
    try:
        serve(
            account_root=args.account_root,
            home_root=args.home_root,
            profile_root=args.profile_root,
            collections_root=args.collections_root,
            catalog_root=args.catalog_root,
            photo_root=args.photo_root,
            runtime_home=args.runtime_home,
            staging_root=args.staging_root,
            export_root=args.export_root,
            bind_address=args.bind_address,
            port=args.port,
            workers=args.workers,
            threads=args.threads,
        )
    except AccountAdminError as error:
        parser.exit(1, f"Error: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
