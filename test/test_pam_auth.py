"""Tests for the no-shell PAM helper client contract."""

import json
import sys

from websrv.pam_auth import verify_local_credentials


def _helper(tmp_path, body):
    helper = tmp_path / "photo-auth-test-helper"
    helper.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    helper.chmod(0o700)
    return helper


def test_pam_credentials_are_sent_on_stdin_not_in_argv_or_environment(tmp_path):
    observed = tmp_path / "observed.json"
    helper = _helper(
        tmp_path,
        "import json, os, sys\n"
        f"open({str(observed)!r}, 'w').write(json.dumps("
        "{'argv': sys.argv[1:], 'password': sys.stdin.readline().rstrip('\\n'), "
        "'password_env': os.environ.get('PASSWORD')}))\n"
        "print('20000')\n",
    )

    assert verify_local_credentials(
        "alice",
        "test-password",
        helper_path=str(helper),
    ) == 20000
    result = json.loads(observed.read_text(encoding="utf-8"))
    assert result == {
        "argv": ["alice"],
        "password": "test-password",
        "password_env": None,
    }


def test_pam_credentials_reject_invalid_username_and_uid(tmp_path):
    helper = _helper(tmp_path, "print('1000')\n")

    assert verify_local_credentials(
        "../alice",
        "test-password",
        helper_path=str(helper),
    ) is None
    assert verify_local_credentials(
        "alice",
        "test-password",
        helper_path=str(helper),
    ) is None


def test_pam_helper_failure_and_timeout_are_authentication_failures(tmp_path):
    failed = _helper(tmp_path, "import sys\nsys.exit(1)\n")
    slow = _helper(tmp_path, "import time\ntime.sleep(1)\n")

    assert verify_local_credentials(
        "alice",
        "test-password",
        helper_path=str(failed),
    ) is None
    assert verify_local_credentials(
        "alice",
        "test-password",
        helper_path=str(slow),
        timeout=0.01,
    ) is None


def test_pam_helper_rejects_empty_or_oversized_password(tmp_path):
    helper = _helper(tmp_path, "print('20000')\n")

    assert verify_local_credentials("alice", "", helper_path=str(helper)) is None
    assert verify_local_credentials(
        "alice",
        "x" * 4097,
        helper_path=str(helper),
    ) is None


def test_pam_helper_rejects_multiline_passwords(tmp_path):
    helper = _helper(tmp_path, "print('20000')\n")

    assert verify_local_credentials(
        "alice",
        "test-password\nignored",
        helper_path=str(helper),
    ) is None
    assert verify_local_credentials(
        "alice",
        "test-password\rother",
        helper_path=str(helper),
    ) is None
