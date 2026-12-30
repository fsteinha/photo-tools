"""Tests for the fixed account-management helper client."""

import json
import sys

import pytest

from websrv.account_service import AccountService, AccountServiceError


def _helper(tmp_path, body):
    helper = tmp_path / "photo-account-helper-test"
    helper.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    helper.chmod(0o700)
    return helper


def test_account_password_is_sent_only_on_stdin(tmp_path):
    observed = tmp_path / "account-call.json"
    helper = _helper(
        tmp_path,
        "import json, os, sys\n"
        f"open({str(observed)!r}, 'w').write(json.dumps("
        "{'argv': sys.argv[1:], 'password': sys.stdin.read(), "
        "'password_env': os.environ.get('PASSWORD')}))\n",
    )
    manager = AccountService(helper_path=str(helper))

    manager.create_account("alice", administrator=True, password="private-value")

    result = json.loads(observed.read_text(encoding="utf-8"))
    assert result == {
        "argv": ["create", "alice", "administrator"],
        "password": "private-value\n",
        "password_env": None,
    }


def test_account_list_validates_metadata_without_hashes(tmp_path):
    records = [{
        "username": "alice",
        "uid": 20000,
        "administrator": True,
        "active": True,
    }]
    helper = _helper(tmp_path, f"print({json.dumps(records)!r})\n")

    assert AccountService(helper_path=str(helper)).list_accounts() == records


def test_account_list_rejects_unexpected_or_secret_fields(tmp_path):
    records = [{
        "username": "alice",
        "uid": 20000,
        "administrator": True,
        "active": True,
        "password_hash": "must-not-be-returned",
    }]
    helper = _helper(tmp_path, f"print({json.dumps(records)!r})\n")

    with pytest.raises(AccountServiceError, match="account list is invalid"):
        AccountService(helper_path=str(helper)).list_accounts()


def test_account_password_validation_fails_before_helper_invocation(tmp_path):
    marker = tmp_path / "called"
    helper = _helper(
        tmp_path,
        f"open({str(marker)!r}, 'w').write('called')\n",
    )

    with pytest.raises(AccountServiceError, match="Password must be"):
        AccountService(helper_path=str(helper)).reset_password("alice", "bad:password")
    assert not marker.exists()


def test_account_service_fails_closed_for_invalid_status_and_helper_failure(tmp_path):
    invalid_status = _helper(tmp_path, "print('unknown')\n")
    with pytest.raises(AccountServiceError, match="account status is invalid"):
        AccountService(helper_path=str(invalid_status)).is_active_uid(20000)

    failed = _helper(tmp_path, "import sys\nprint('Error: Account is disabled.', file=sys.stderr)\nsys.exit(1)\n")
    with pytest.raises(AccountServiceError, match="Account is disabled"):
        AccountService(helper_path=str(failed)).remove_account("alice")


def test_account_service_rejects_invalid_username_and_uid(tmp_path):
    marker = tmp_path / "called"
    helper = _helper(tmp_path, f"open({str(marker)!r}, 'w').write('called')\n")
    manager = AccountService(helper_path=str(helper))

    with pytest.raises(AccountServiceError, match="valid local Linux username"):
        manager.disable_account("../alice")
    assert not manager.is_active_uid(1000)
    assert not marker.exists()


def test_session_epoch_protocol_preserves_the_login_epoch(tmp_path):
    observed = tmp_path / "session-call.jsonl"
    helper = _helper(
        tmp_path,
        "import json, sys\n"
        f"open({str(observed)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "print('7' if sys.argv[1] == 'session-epoch' else 'valid')\n",
    )
    manager = AccountService(helper_path=str(helper))

    epoch = manager.session_epoch(20000)

    assert epoch == 7
    assert manager.is_session_valid(20000, epoch)
    assert observed.read_text(encoding="utf-8").splitlines() == [
        '["session-epoch", "20000"]',
        '["session-valid", "20000", "7"]',
    ]


def test_account_service_maps_every_allowed_management_operation(tmp_path):
    observed = tmp_path / "operations.jsonl"
    helper = _helper(
        tmp_path,
        "import json, sys\n"
        f"open({str(observed)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "if sys.argv[1] == 'list': print('[]')\n",
    )
    manager = AccountService(helper_path=str(helper))

    manager.list_accounts()
    manager.reset_password("bob", "private-password")
    manager.set_administrator("bob", True)
    manager.enable_account("bob")
    manager.disable_account("bob")
    manager.remove_account("bob")

    assert observed.read_text(encoding="utf-8").splitlines() == [
        '["list"]',
        '["reset-password", "bob"]',
        '["set-administrator", "bob", "yes"]',
        '["enable", "bob"]',
        '["disable", "bob"]',
        '["remove", "bob"]',
    ]
