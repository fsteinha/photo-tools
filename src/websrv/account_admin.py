"""Root-only management and persistence for container-local Linux accounts."""

import argparse
import fcntl
import getpass
import grp
import json
import os
import pwd
import re
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path


SCHEMA_VERSION = 1
MIN_MANAGED_UID = 20000
ADMIN_GROUP = "photo-admin"
USERNAME_PATTERN = re.compile(r"[a-z_][a-z0-9_-]{0,31}\Z")
LEGACY_ACCOUNT_FIELDS = {
    "uid", "gid", "home", "shell", "password_hash", "administrator"
}
ACCOUNT_FIELDS = LEGACY_ACCOUNT_FIELDS | {"session_epoch"}


class AccountAdminError(Exception):
    """Safe account-management failure suitable for an operator message."""


def _validate_username(username):
    if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username):
        raise AccountAdminError("Use a valid local Linux username.")
    return username


def _account_directory(path):
    directory = Path(path)
    if not directory.is_absolute():
        raise AccountAdminError("The account-state directory must be absolute.")
    try:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = directory.lstat()
    except OSError as error:
        raise AccountAdminError("The protected account-state directory is unavailable.") from error
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        raise AccountAdminError("The protected account-state path must be a directory.")
    if os.geteuid() == 0 and info.st_uid != 0:
        raise AccountAdminError("The protected account-state directory must be root-owned.")
    if os.geteuid() == 0:
        os.chown(directory, 0, 0)
    os.chmod(directory, 0o700)
    return directory


def _state_path(directory):
    return directory / "managed-accounts.json"


@contextmanager
def _account_state_lock(account_root):
    directory = _account_directory(account_root)
    lock_path = directory / "account-management.lock"
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(lock_path, flags, 0o600)
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_mode & 0o077
            or (os.geteuid() == 0 and info.st_uid != 0)
        ):
            os.close(descriptor)
            raise AccountAdminError("The account-management lock is invalid.")
        if os.geteuid() == 0:
            os.fchown(descriptor, 0, 0)
        fcntl.flock(descriptor, fcntl.LOCK_EX)
    except AccountAdminError:
        raise
    except OSError as error:
        raise AccountAdminError("The account-management lock is unavailable.") from error
    try:
        yield
    finally:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
        finally:
            os.close(descriptor)


def load_account_state(account_root):
    directory = _account_directory(account_root)
    path = _state_path(directory)
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {"schema_version": SCHEMA_VERSION, "accounts": {}}
    except OSError as error:
        raise AccountAdminError("The managed account state could not be inspected.") from error

    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise AccountAdminError("The managed account state must be a regular file.")
    if info.st_mode & 0o077:
        raise AccountAdminError("The managed account state permissions are too broad.")
    if os.geteuid() == 0 and info.st_uid != 0:
        raise AccountAdminError("The managed account state must be root-owned.")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise AccountAdminError("The managed account state is invalid or unreadable.") from error
    if (
        not isinstance(document, dict)
        or set(document) != {"schema_version", "accounts"}
        or type(document.get("schema_version")) is not int
        or document.get("schema_version") != SCHEMA_VERSION
        or not isinstance(document.get("accounts"), dict)
    ):
        raise AccountAdminError("The managed account state has an unsupported schema.")
    accounts = {}
    seen_uids = set()
    seen_gids = set()
    for username, record in document["accounts"].items():
        _validate_username(username)
        if (
            not isinstance(record, dict)
            or frozenset(record) not in {
                frozenset(LEGACY_ACCOUNT_FIELDS),
                frozenset(ACCOUNT_FIELDS),
            }
        ):
            raise AccountAdminError("The managed account state contains an invalid entry.")
        if "session_epoch" not in record:
            record = {**record, "session_epoch": 1}
        uid = record["uid"]
        gid = record["gid"]
        password_hash = record["password_hash"]
        if (
            type(uid) is not int
            or uid < MIN_MANAGED_UID
            or type(gid) is not int
            or gid < MIN_MANAGED_UID
            or uid in seen_uids
            or gid in seen_gids
            or not isinstance(password_hash, str)
            or not password_hash
            or any(character in password_hash for character in ":\r\n")
            or type(record["administrator"]) is not bool
            or type(record["session_epoch"]) is not int
            or record["session_epoch"] < 1
        ):
            raise AccountAdminError("The managed account state contains invalid identity data.")
        home = record["home"]
        if (
            not isinstance(home, str)
            or not Path(home).is_absolute()
            or Path(home).name != username
            or record["shell"] != "/bin/bash"
        ):
            raise AccountAdminError("The managed account state contains an invalid home or shell.")
        seen_uids.add(uid)
        seen_gids.add(gid)
        accounts[username] = dict(record)
    return {"schema_version": SCHEMA_VERSION, "accounts": accounts}


def save_account_state(account_root, document):
    directory = _account_directory(account_root)
    path = _state_path(directory)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=".managed-accounts-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            os.fchmod(handle.fileno(), 0o600)
            json.dump(document, handle, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
        temporary_path = None
        directory_fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError as error:
        raise AccountAdminError("The managed account state could not be saved.") from error
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass


def _require_root():
    if os.geteuid() != 0:
        raise AccountAdminError("This account-management command must run as container root.")


def _run(command, input_text=None):
    try:
        result = subprocess.run(
            command,
            input=input_text,
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise AccountAdminError("A local account operation could not be completed.") from error
    if result.returncode != 0:
        raise AccountAdminError("A local account operation could not be completed.")
    return result


def _read_shadow_hash(username, shadow_path="/etc/shadow"):
    try:
        for line in Path(shadow_path).read_text(encoding="utf-8").splitlines():
            fields = line.split(":")
            if fields and fields[0] == username and len(fields) >= 2:
                if fields[1] and not any(character in fields[1] for character in ":\r\n"):
                    return fields[1]
                break
    except OSError as error:
        raise AccountAdminError("The local account credential state is unavailable.") from error
    raise AccountAdminError("The local account credential state could not be read.")


def _read_new_password():
    if not sys.stdin.isatty():
        raise AccountAdminError("An interactive terminal is required to enter a password securely.")
    password = getpass.getpass("New password: ")
    confirmation = getpass.getpass("Confirm password: ")
    if password != confirmation:
        raise AccountAdminError("Passwords must match.")
    return _validate_password(password)


def _read_password_from_stdin():
    stream = getattr(sys.stdin, "buffer", None)
    if stream is None:
        raise AccountAdminError("The password input channel is unavailable.")
    raw_password = stream.readline(4098)
    if (
        not raw_password.endswith(b"\n")
        or len(raw_password) > 4097
        or stream.read(1)
    ):
        raise AccountAdminError("Password input is invalid or exceeds the size limit.")
    try:
        password = raw_password[:-1].decode("utf-8")
    except UnicodeDecodeError as error:
        raise AccountAdminError("Password input is invalid.") from error
    return _validate_password(password)


def _validate_password(password):
    if (
        not isinstance(password, str)
        or not password
        or len(password) > 4096
        or any(character in password for character in ":\x00\r\n")
    ):
        raise AccountAdminError("Passwords must match and may not contain line breaks or colons.")
    return password


def _allocated_identity(home_root, state, collections_root=None):
    used_uids = {record["uid"] for record in state["accounts"].values()}
    used_gids = {record["gid"] for record in state["accounts"].values()}
    used_uids.update(entry.pw_uid for entry in pwd.getpwall())
    used_gids.update(entry.gr_gid for entry in grp.getgrall())
    home_root = Path(home_root)
    try:
        existing_homes = tuple(home_root.iterdir())
    except OSError as error:
        raise AccountAdminError("The persistent home directory is unavailable.") from error
    try:
        used_home_uids = {home.lstat().st_uid for home in existing_homes}
    except OSError as error:
        raise AccountAdminError("A persistent home directory could not be inspected.") from error
    used_uids.update(used_home_uids)
    if collections_root is not None:
        collections_root = Path(collections_root)
        try:
            existing_collection_dirs = tuple(collections_root.iterdir())
            used_uids.update(
                int(entry.name)
                for entry in existing_collection_dirs
                if entry.name.isdecimal()
            )
        except OSError as error:
            raise AccountAdminError("The persistent collections directory is unavailable.") from error
    for identity in range(MIN_MANAGED_UID, MIN_MANAGED_UID + 100000):
        if identity in used_uids or identity in used_gids:
            continue
        return identity, identity
    raise AccountAdminError("No unused container-local account identity is available.")


def _store_user_record(account_root, username, administrator):
    state = load_account_state(account_root)
    try:
        account = pwd.getpwnam(username)
    except KeyError as error:
        raise AccountAdminError("The local account was not created.") from error
    if account.pw_uid < MIN_MANAGED_UID or account.pw_gid < MIN_MANAGED_UID:
        raise AccountAdminError("The local account identity is outside the managed UID range.")
    record = {
        "uid": account.pw_uid,
        "gid": account.pw_gid,
        "home": account.pw_dir,
        "shell": account.pw_shell,
        "password_hash": _read_shadow_hash(username),
        "administrator": administrator,
        "session_epoch": 1,
    }
    state["accounts"][username] = record
    save_account_state(account_root, state)
    return record


def create_account(
    account_root,
    home_root,
    username,
    administrator=False,
    password_reader=None,
    collections_root=None,
):
    _require_root()
    username = _validate_username(username)
    home_root = Path(home_root)
    if not home_root.is_absolute() or not home_root.is_dir():
        raise AccountAdminError("The persistent home directory must exist and be absolute.")
    state = load_account_state(account_root)
    if username in state["accounts"]:
        raise AccountAdminError("That managed account already exists.")
    try:
        pwd.getpwnam(username)
    except KeyError:
        pass
    else:
        raise AccountAdminError("That local account name is already in use.")
    password_reader = password_reader or _read_new_password
    password = _validate_password(password_reader())
    uid, gid = _allocated_identity(home_root, state, collections_root)
    home = home_root / username
    group_created = False
    user_created = False
    try:
        _run(["groupadd", "--gid", str(gid), username])
        group_created = True
        _run([
            "useradd", "--uid", str(uid), "--gid", str(gid),
            "--home-dir", str(home), "--create-home", "--shell", "/bin/bash",
            username,
        ])
        user_created = True
        if administrator:
            _run(["usermod", "--append", "--groups", ADMIN_GROUP, username])
        _run(["chpasswd"], f"{username}:{password}\n")
        _store_user_record(account_root, username, administrator)
    except AccountAdminError:
        if user_created:
            _run(["userdel", "--remove", username])
        if group_created:
            _run(["groupdel", username])
        raise
    finally:
        password = ""


def restore_accounts(account_root, home_root):
    """Restore only Photo Tools-managed accounts from the protected volume."""
    _require_root()
    state = load_account_state(account_root)
    home_root = Path(home_root)
    if not home_root.is_absolute():
        raise AccountAdminError("The persistent home directory must be absolute.")
    for username, record in state["accounts"].items():
        expected_home = home_root / username
        if Path(record["home"]) != expected_home:
            raise AccountAdminError("A stored account home is outside the configured home root.")
        try:
            existing = pwd.getpwnam(username)
        except KeyError:
            existing = None
        if existing is not None and (
            existing.pw_uid != record["uid"]
            or existing.pw_gid != record["gid"]
            or Path(existing.pw_dir) != expected_home
        ):
            raise AccountAdminError("A managed account conflicts with a container system identity.")
        if existing is None:
            try:
                existing_group = grp.getgrnam(username)
            except KeyError:
                existing_group = None
            if existing_group is None:
                _run(["groupadd", "--gid", str(record["gid"]), username])
            elif existing_group.gr_gid != record["gid"]:
                raise AccountAdminError("A managed account group conflicts with a container identity.")
            _run([
                "useradd", "--uid", str(record["uid"]), "--gid", str(record["gid"]),
                "--home-dir", str(expected_home), "--no-create-home", "--shell",
                record["shell"], username,
            ])
        expected_home.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chown(expected_home, record["uid"], record["gid"])
        os.chmod(expected_home, 0o700)
        _run(
            ["chpasswd", "--encrypted"],
            f"{username}:{record['password_hash']}\n",
        )
        _sync_administrator_group(username, record["administrator"])


def has_administrator(account_root):
    return any(
        record["administrator"]
        and not record["password_hash"].startswith(("!", "*"))
        for record in load_account_state(account_root)["accounts"].values()
    )


def _active_administrator_count(accounts):
    return sum(
        record["administrator"] and not record["password_hash"].startswith(("!", "*"))
        for record in accounts.values()
    )


def _session_epoch_for_uid(account_root, uid):
    if type(uid) is not int or uid < MIN_MANAGED_UID:
        return None
    for username, record in load_account_state(account_root)["accounts"].items():
        if record["uid"] != uid:
            continue
        try:
            account = pwd.getpwnam(username)
            password_hash = _read_shadow_hash(username)
        except (KeyError, AccountAdminError):
            return None
        if (
            account.pw_uid != uid
            or password_hash != record["password_hash"]
            or password_hash.startswith(("!", "*"))
        ):
            return None
        return record["session_epoch"]
    return None


def _session_is_valid(account_root, uid, session_epoch):
    return (
        type(session_epoch) is int
        and session_epoch >= 1
        and _session_epoch_for_uid(account_root, uid) == session_epoch
    )


def _sync_administrator_group(username, administrator):
    account = pwd.getpwnam(username)
    admin_group = grp.getgrnam(ADMIN_GROUP)
    is_member = username in admin_group.gr_mem or account.pw_gid == admin_group.gr_gid
    if administrator and not is_member:
        _run(["usermod", "--append", "--groups", ADMIN_GROUP, username])
    elif not administrator and is_member:
        _run(["gpasswd", "--delete", username, ADMIN_GROUP])


def _disable_account(account_root, username):
    _require_root()
    username = _validate_username(username)
    state = load_account_state(account_root)
    if username not in state["accounts"]:
        raise AccountAdminError("The managed account was not found.")
    record = state["accounts"][username]
    if record["administrator"] and not record["password_hash"].startswith(("!", "*")):
        if _active_administrator_count(state["accounts"]) <= 1:
            raise AccountAdminError("Create another administrator before disabling this account.")
    _run(["usermod", "--lock", username])
    record["password_hash"] = _read_shadow_hash(username)
    record["session_epoch"] += 1
    try:
        save_account_state(account_root, state)
    except AccountAdminError:
        _run(["usermod", "--unlock", username])
        raise


def _reset_password(account_root, username, password_reader=None):
    _require_root()
    username = _validate_username(username)
    state = load_account_state(account_root)
    if username not in state["accounts"]:
        raise AccountAdminError("The managed account was not found.")
    password_reader = password_reader or _read_new_password
    password = _validate_password(password_reader())
    was_locked = state["accounts"][username]["password_hash"].startswith(("!", "*"))
    try:
        _run(["chpasswd"], f"{username}:{password}\n")
        if was_locked:
            _run(["usermod", "--lock", username])
        state["accounts"][username]["password_hash"] = _read_shadow_hash(username)
        state["accounts"][username]["session_epoch"] += 1
        save_account_state(account_root, state)
    finally:
        password = ""


def _enable_account(account_root, username):
    _require_root()
    username = _validate_username(username)
    state = load_account_state(account_root)
    record = state["accounts"].get(username)
    if record is None:
        raise AccountAdminError("The managed account was not found.")
    if record["password_hash"].startswith(("!", "*")):
        _run(["usermod", "--unlock", username])
        record["password_hash"] = _read_shadow_hash(username)
        record["session_epoch"] += 1
        try:
            save_account_state(account_root, state)
        except AccountAdminError:
            _run(["usermod", "--lock", username])
            raise


def _set_administrator(account_root, username, enabled):
    _require_root()
    username = _validate_username(username)
    if type(enabled) is not bool:
        raise AccountAdminError("The administrator setting is invalid.")
    state = load_account_state(account_root)
    record = state["accounts"].get(username)
    if record is None:
        raise AccountAdminError("The managed account was not found.")
    was_administrator = record["administrator"]
    is_active = not record["password_hash"].startswith(("!", "*"))
    if was_administrator and not enabled and is_active:
        if _active_administrator_count(state["accounts"]) <= 1:
            raise AccountAdminError("Create another administrator before demoting this account.")
    if was_administrator == enabled:
        return
    _sync_administrator_group(username, enabled)
    record["administrator"] = enabled
    record["session_epoch"] += 1
    try:
        save_account_state(account_root, state)
    except AccountAdminError:
        _sync_administrator_group(username, was_administrator)
        raise


def _remove_account(account_root, username):
    _require_root()
    username = _validate_username(username)
    state = load_account_state(account_root)
    record = state["accounts"].get(username)
    if record is None:
        raise AccountAdminError("The managed account was not found.")
    active_admins = _active_administrator_count(state["accounts"])
    if record["administrator"] and not record["password_hash"].startswith(("!", "*")) and active_admins <= 1:
        raise AccountAdminError("Create another administrator before removing this account.")
    _run(["userdel", username])
    del state["accounts"][username]
    save_account_state(account_root, state)
    try:
        _run(["groupdel", username])
    except AccountAdminError as error:
        raise AccountAdminError(
            "The account was removed, but its private group could not be removed."
        ) from error


def main(argv=None):
    parser = argparse.ArgumentParser(description="Manage container-local Photo Tools accounts.")
    parser.add_argument(
        "--account-root",
        default=os.environ.get("PHOTO_TOOLS_ACCOUNT_ROOT", "/var/lib/photo-tools/accounts"),
        help="Protected persistent Linux account-state directory",
    )
    parser.add_argument(
        "--home-root",
        default=os.environ.get("PHOTO_TOOLS_HOME_ROOT", "/home"),
        help="Persistent container-local home directory",
    )
    parser.add_argument(
        "--collections-root",
        default=os.environ.get(
            "PHOTO_TOOLS_COLLECTIONS_ROOT",
            "/var/lib/photo-tools/collections",
        ),
        help="Persistent collections directory used to reserve removed UIDs",
    )
    subparsers = parser.add_subparsers(dest="operation", required=True)
    bootstrap_parser = subparsers.add_parser("bootstrap", help="Create the first administrator")
    bootstrap_parser.add_argument("--username", required=True)
    create_parser = subparsers.add_parser("create", help="Create a managed account")
    create_parser.add_argument("--username", required=True)
    create_parser.add_argument("--administrator", action="store_true")
    create_parser.add_argument("--password-stdin", action="store_true")
    reset_parser = subparsers.add_parser("reset-password", help="Reset a managed account password")
    reset_parser.add_argument("--username", required=True)
    reset_parser.add_argument("--password-stdin", action="store_true")
    administrator_parser = subparsers.add_parser(
        "set-administrator",
        help="Set or remove the Photo Tools administrator role",
    )
    administrator_parser.add_argument("--username", required=True)
    administrator_parser.add_argument("--enabled", choices=("true", "false"), required=True)
    disable_parser = subparsers.add_parser("disable", help="Lock a managed account")
    disable_parser.add_argument("--username", required=True)
    enable_parser = subparsers.add_parser("enable", help="Unlock a managed account")
    enable_parser.add_argument("--username", required=True)
    remove_parser = subparsers.add_parser("remove", help="Remove an account but retain its home")
    remove_parser.add_argument("--username", required=True)
    epoch_parser = subparsers.add_parser(
        "session-epoch",
        help="Read the current session epoch for an active managed account",
    )
    epoch_parser.add_argument("--uid", type=int, required=True)
    session_parser = subparsers.add_parser(
        "session-valid",
        help="Check whether an account session epoch is still current",
    )
    session_parser.add_argument("--uid", type=int, required=True)
    session_parser.add_argument("--epoch", type=int, required=True)
    subparsers.add_parser("list", help="List managed account names and UIDs")
    args = parser.parse_args(argv)
    try:
        with _account_state_lock(args.account_root):
            if args.operation not in {"list", "session-epoch", "session-valid"}:
                restore_accounts(args.account_root, args.home_root)
            if args.operation == "bootstrap":
                if has_administrator(args.account_root):
                    raise AccountAdminError("A Photo Tools administrator already exists.")
                create_account(
                    args.account_root,
                    args.home_root,
                    args.username,
                    administrator=True,
                    collections_root=args.collections_root,
                )
            elif args.operation == "create":
                password_reader = (
                    _read_password_from_stdin if args.password_stdin else _read_new_password
                )
                create_account(
                    args.account_root,
                    args.home_root,
                    args.username,
                    administrator=args.administrator,
                    password_reader=password_reader,
                    collections_root=args.collections_root,
                )
            elif args.operation == "reset-password":
                password_reader = (
                    _read_password_from_stdin if args.password_stdin else _read_new_password
                )
                _reset_password(args.account_root, args.username, password_reader=password_reader)
            elif args.operation == "set-administrator":
                _set_administrator(
                    args.account_root,
                    args.username,
                    enabled=args.enabled == "true",
                )
            elif args.operation == "disable":
                _disable_account(args.account_root, args.username)
            elif args.operation == "enable":
                _enable_account(args.account_root, args.username)
            elif args.operation == "remove":
                _remove_account(args.account_root, args.username)
            elif args.operation == "list":
                state = load_account_state(args.account_root)
                print(json.dumps([
                    {
                        "username": username,
                        "uid": record["uid"],
                        "administrator": record["administrator"],
                        "active": not record["password_hash"].startswith(("!", "*")),
                    }
                    for username, record in sorted(state["accounts"].items())
                ]))
            elif args.operation == "session-epoch":
                epoch = _session_epoch_for_uid(args.account_root, args.uid)
                print(epoch if epoch is not None else "inactive")
            elif args.operation == "session-valid":
                print(
                    "valid"
                    if _session_is_valid(args.account_root, args.uid, args.epoch)
                    else "invalid"
                )
        return 0
    except AccountAdminError as error:
        parser.exit(1, f"Error: {error}\n")
