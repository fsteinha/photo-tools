"""Tests for protected container-local account state handling."""

import json
import io
import os
import stat

import pytest

from websrv.account_admin import (
    AccountAdminError,
    _allocated_identity,
    _disable_account,
    _read_password_from_stdin,
    _remove_account,
    _set_administrator,
    has_administrator,
    load_account_state,
    main,
    save_account_state,
)


def _account_state():
    return {
        "schema_version": 1,
        "accounts": {
            "alice": {
                "uid": 20000,
                "gid": 20000,
                "home": "/home/alice",
                "shell": "/bin/bash",
                "password_hash": "$6$rounds=5000$test$hashed-value",
                "administrator": True,
                "session_epoch": 1,
            }
        },
    }


def test_managed_account_state_is_atomic_private_and_reloadable(tmp_path):
    account_root = tmp_path / "accounts"
    save_account_state(account_root, _account_state())

    state_path = account_root / "managed-accounts.json"
    assert stat.S_IMODE(state_path.stat().st_mode) == 0o600
    assert load_account_state(account_root) == _account_state()
    assert has_administrator(account_root)


def test_managed_account_state_rejects_broad_permissions(tmp_path):
    account_root = tmp_path / "accounts"
    save_account_state(account_root, _account_state())
    state_path = account_root / "managed-accounts.json"
    os.chmod(state_path, 0o644)

    with pytest.raises(AccountAdminError, match="permissions"):
        load_account_state(account_root)


def test_managed_account_state_rejects_symlink(tmp_path):
    account_root = tmp_path / "accounts"
    save_account_state(account_root, _account_state())
    state_path = account_root / "managed-accounts.json"
    replacement = tmp_path / "replacement.json"
    replacement.write_text(json.dumps(_account_state()), encoding="utf-8")
    state_path.unlink()
    state_path.symlink_to(replacement)

    with pytest.raises(AccountAdminError, match="regular file"):
        load_account_state(account_root)


def test_managed_account_state_rejects_password_hash_with_delimiters(tmp_path):
    account_root = tmp_path / "accounts"
    state = _account_state()
    state["accounts"]["alice"]["password_hash"] = "hash:with-delimiter"
    save_account_state(account_root, state)

    with pytest.raises(AccountAdminError, match="identity data"):
        load_account_state(account_root)


def test_legacy_account_state_gets_a_session_epoch(tmp_path):
    account_root = tmp_path / "accounts"
    state = _account_state()
    del state["accounts"]["alice"]["session_epoch"]
    save_account_state(account_root, state)

    assert load_account_state(account_root)["accounts"]["alice"]["session_epoch"] == 1


def test_missing_managed_account_state_has_no_admin(tmp_path):
    account_root = tmp_path / "accounts"
    account_root.mkdir()

    assert load_account_state(account_root) == {
        "schema_version": 1,
        "accounts": {},
    }
    assert not has_administrator(account_root)


def test_locked_linux_account_is_not_counted_as_active_administrator(tmp_path):
    account_root = tmp_path / "accounts"
    state = _account_state()
    state["accounts"]["alice"]["password_hash"] = "!$6$rounds=5000$test$hashed-value"
    save_account_state(account_root, state)

    assert not has_administrator(account_root)


def test_account_list_exposes_active_admin_status_for_setup_cli(tmp_path, capsys):
    account_root = tmp_path / "accounts"
    save_account_state(account_root, _account_state())

    assert main(["--account-root", str(account_root), "list"]) == 0

    assert json.loads(capsys.readouterr().out) == [{
        "username": "alice",
        "uid": 20000,
        "administrator": True,
        "active": True,
    }]


def test_web_password_reader_accepts_only_one_bounded_line(monkeypatch):
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(b"secure-value\n")))
    assert _read_password_from_stdin() == "secure-value"

    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(b"one\ntwo\n")))
    with pytest.raises(AccountAdminError, match="input is invalid"):
        _read_password_from_stdin()

    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(b"x" * 4097 + b"\n")))
    with pytest.raises(AccountAdminError, match="size limit"):
        _read_password_from_stdin()


def test_last_active_administrator_cannot_be_demoted(tmp_path, monkeypatch):
    account_root = tmp_path / "accounts"
    save_account_state(account_root, _account_state())
    monkeypatch.setattr("websrv.account_admin._require_root", lambda: None)
    group_calls = []
    monkeypatch.setattr(
        "websrv.account_admin._sync_administrator_group",
        lambda username, enabled: group_calls.append((username, enabled)),
    )

    with pytest.raises(AccountAdminError, match="another administrator"):
        _set_administrator(account_root, "alice", False)

    assert group_calls == []
    assert load_account_state(account_root)["accounts"]["alice"]["administrator"] is True


@pytest.mark.parametrize("operation", [_disable_account, _remove_account])
def test_last_active_administrator_cannot_be_disabled_or_removed(
    tmp_path, monkeypatch, operation
):
    account_root = tmp_path / "accounts"
    save_account_state(account_root, _account_state())
    monkeypatch.setattr("websrv.account_admin._require_root", lambda: None)
    calls = []
    monkeypatch.setattr(
        "websrv.account_admin._run",
        lambda command, input_text=None: calls.append((command, input_text)),
    )

    with pytest.raises(AccountAdminError, match="another administrator"):
        operation(account_root, "alice")

    assert calls == []


def test_disabling_regular_user_advances_epoch_without_removing_home(tmp_path, monkeypatch):
    account_root = tmp_path / "accounts"
    home = tmp_path / "home" / "alice"
    home.mkdir(parents=True)
    state = _account_state()
    state["accounts"]["alice"]["administrator"] = False
    state["accounts"]["alice"]["home"] = str(home)
    save_account_state(account_root, state)
    monkeypatch.setattr("websrv.account_admin._require_root", lambda: None)
    calls = []
    monkeypatch.setattr(
        "websrv.account_admin._run",
        lambda command, input_text=None: calls.append(command),
    )
    monkeypatch.setattr(
        "websrv.account_admin._read_shadow_hash",
        lambda _username: "!$6$rounds=5000$test$hashed-value",
    )

    _disable_account(account_root, "alice")

    record = load_account_state(account_root)["accounts"]["alice"]
    assert record["session_epoch"] == 2
    assert record["password_hash"].startswith("!")
    assert calls == [["usermod", "--lock", "alice"]]
    assert home.is_dir()


def test_removing_account_retains_home_and_does_not_use_userdel_remove(tmp_path, monkeypatch):
    account_root = tmp_path / "accounts"
    home = tmp_path / "home" / "alice"
    home.mkdir(parents=True)
    state = _account_state()
    state["accounts"]["alice"]["administrator"] = False
    state["accounts"]["alice"]["home"] = str(home)
    save_account_state(account_root, state)
    monkeypatch.setattr("websrv.account_admin._require_root", lambda: None)
    calls = []
    monkeypatch.setattr(
        "websrv.account_admin._run",
        lambda command, input_text=None: calls.append(command),
    )

    _remove_account(account_root, "alice")

    assert calls == [["userdel", "alice"], ["groupdel", "alice"]]
    assert home.is_dir()
    assert load_account_state(account_root)["accounts"] == {}


def test_admin_role_changes_are_saved_and_group_is_updated(tmp_path, monkeypatch):
    account_root = tmp_path / "accounts"
    state = _account_state()
    state["accounts"]["bob"] = {
        "uid": 20001,
        "gid": 20001,
        "home": "/home/bob",
        "shell": "/bin/bash",
        "password_hash": "$6$rounds=5000$test$another-hash",
        "administrator": True,
    }
    save_account_state(account_root, state)
    monkeypatch.setattr("websrv.account_admin._require_root", lambda: None)
    group_calls = []
    monkeypatch.setattr(
        "websrv.account_admin._sync_administrator_group",
        lambda username, enabled: group_calls.append((username, enabled)),
    )

    _set_administrator(account_root, "alice", False)

    assert group_calls == [("alice", False)]
    assert load_account_state(account_root)["accounts"]["alice"]["administrator"] is False


def test_admin_role_change_invalidates_old_account_session_epoch(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from websrv.account_admin import _session_epoch_for_uid, _session_is_valid

    account_root = tmp_path / "accounts"
    state = _account_state()
    state["accounts"]["bob"] = {
        "uid": 20001,
        "gid": 20001,
        "home": "/home/bob",
        "shell": "/bin/bash",
        "password_hash": "$6$rounds=5000$test$another-hash",
        "administrator": True,
        "session_epoch": 1,
    }
    save_account_state(account_root, state)
    monkeypatch.setattr("websrv.account_admin._require_root", lambda: None)
    monkeypatch.setattr(
        "websrv.account_admin.pwd.getpwnam",
        lambda username: SimpleNamespace(pw_uid=20000 if username == "alice" else 20001),
    )
    monkeypatch.setattr(
        "websrv.account_admin._read_shadow_hash",
        lambda username: state["accounts"][username]["password_hash"],
    )
    monkeypatch.setattr("websrv.account_admin._sync_administrator_group", lambda *_args: None)

    assert _session_is_valid(account_root, 20000, 1)
    _set_administrator(account_root, "alice", False)

    assert _session_epoch_for_uid(account_root, 20000) == 2
    assert not _session_is_valid(account_root, 20000, 1)
    assert _session_is_valid(account_root, 20000, 2)


def test_session_epoch_cli_commands_return_only_epoch_or_validity(tmp_path, monkeypatch, capsys):
    from types import SimpleNamespace

    account_root = tmp_path / "accounts"
    state = _account_state()
    save_account_state(account_root, state)
    monkeypatch.setattr(
        "websrv.account_admin.pwd.getpwnam",
        lambda _username: SimpleNamespace(pw_uid=20000),
    )
    monkeypatch.setattr(
        "websrv.account_admin._read_shadow_hash",
        lambda _username: state["accounts"]["alice"]["password_hash"],
    )

    assert main([
        "--account-root", str(account_root),
        "session-epoch", "--uid", "20000",
    ]) == 0
    assert capsys.readouterr().out.strip() == "1"
    assert main([
        "--account-root", str(account_root),
        "session-valid", "--uid", "20000", "--epoch", "1",
    ]) == 0
    assert capsys.readouterr().out.strip() == "valid"
    assert main([
        "--account-root", str(account_root),
        "session-valid", "--uid", "20000", "--epoch", "2",
    ]) == 0
    assert capsys.readouterr().out.strip() == "invalid"


def test_allocator_reserves_uid_with_persistent_collection_directory(tmp_path, monkeypatch):
    home_root = tmp_path / "home"
    home_root.mkdir()
    collections_root = tmp_path / "collections"
    (collections_root / "20000").mkdir(parents=True)
    monkeypatch.setattr("websrv.account_admin.pwd.getpwall", lambda: [])
    monkeypatch.setattr("websrv.account_admin.grp.getgrall", lambda: [])

    assert _allocated_identity(home_root, {"accounts": {}}, collections_root) == (20001, 20001)
