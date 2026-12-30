"""Tests for the strict C account-helper dispatch contract."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest


HELPER_SOURCE = Path(__file__).parents[1] / "websrv" / "pam" / "photo_account.c"


def _build_helper(tmp_path, cli_path):
    compiler = shutil.which("gcc")
    if compiler is None:
        pytest.skip("gcc is required to exercise the C helper dispatch contract")
    helper = tmp_path / "photo-account-helper"
    subprocess.run(
        [
            compiler,
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fstack-protector-strong",
            "-D_FORTIFY_SOURCE=2",
            "-fPIE",
            "-pie",
            f'-DACCOUNT_CLI="{cli_path}"',
            str(HELPER_SOURCE),
            "-o",
            str(helper),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    helper.chmod(0o700)
    return helper


def _fake_account_cli(tmp_path):
    observed = tmp_path / "account-cli-argv.json"
    cli = tmp_path / "photo-account"
    cli.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        f"open({str(observed)!r}, 'w').write(json.dumps({{"
        "'argv': sys.argv[1:], 'stdin': sys.stdin.read(), "
        "'path': os.environ.get('PATH'), 'password': os.environ.get('PASSWORD')}))\n",
        encoding="utf-8",
    )
    cli.chmod(0o700)
    return cli, observed


def test_helper_dispatches_only_fixed_create_command_and_password_stdin(tmp_path):
    cli, observed = _fake_account_cli(tmp_path)
    helper = _build_helper(tmp_path, cli)

    result = subprocess.run(
        [str(helper), "create", "alice", "administrator"],
        input="secret-value\n",
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr

    result = json.loads(observed.read_text(encoding="utf-8"))
    assert result["argv"] == [
        "--account-root", "/var/lib/photo-tools/accounts",
        "--home-root", "/home",
        "--collections-root", "/var/lib/photo-tools/collections",
        "create", "--username", "alice", "--administrator", "--password-stdin",
    ]
    assert result["stdin"] == "secret-value\n"
    assert result["path"] == "/usr/sbin:/usr/bin:/sbin:/bin"
    assert result["password"] is None


def test_helper_dispatches_session_epoch_validation_to_the_fixed_cli(tmp_path):
    cli, observed = _fake_account_cli(tmp_path)
    helper = _build_helper(tmp_path, cli)

    result = subprocess.run(
        [str(helper), "session-valid", "20000", "4"],
        input="",
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0, result.stderr
    forwarded = json.loads(observed.read_text(encoding="utf-8"))
    assert forwarded["argv"] == [
        "--account-root", "/var/lib/photo-tools/accounts",
        "--home-root", "/home",
        "--collections-root", "/var/lib/photo-tools/collections",
        "session-valid", "--uid", "20000", "--epoch", "4",
    ]


@pytest.mark.parametrize(
    ("operation", "arguments", "expected"),
    [
        (
            "list",
            ["list"],
            [
                "--account-root", "/var/lib/photo-tools/accounts",
                "--home-root", "/home",
                "--collections-root", "/var/lib/photo-tools/collections",
                "list",
            ],
        ),
        (
            "reset-password",
            ["reset-password", "bob"],
            [
                "--account-root", "/var/lib/photo-tools/accounts",
                "--home-root", "/home",
                "--collections-root", "/var/lib/photo-tools/collections",
                "reset-password", "--username", "bob", "--password-stdin",
            ],
        ),
        (
            "set-administrator",
            ["set-administrator", "bob", "yes"],
            [
                "--account-root", "/var/lib/photo-tools/accounts",
                "--home-root", "/home",
                "--collections-root", "/var/lib/photo-tools/collections",
                "set-administrator", "--username", "bob", "--enabled", "true",
            ],
        ),
        (
            "enable",
            ["enable", "bob"],
            [
                "--account-root", "/var/lib/photo-tools/accounts",
                "--home-root", "/home",
                "--collections-root", "/var/lib/photo-tools/collections",
                "enable", "--username", "bob",
            ],
        ),
        (
            "disable",
            ["disable", "bob"],
            [
                "--account-root", "/var/lib/photo-tools/accounts",
                "--home-root", "/home",
                "--collections-root", "/var/lib/photo-tools/collections",
                "disable", "--username", "bob",
            ],
        ),
        (
            "remove",
            ["remove", "bob"],
            [
                "--account-root", "/var/lib/photo-tools/accounts",
                "--home-root", "/home",
                "--collections-root", "/var/lib/photo-tools/collections",
                "remove", "--username", "bob",
            ],
        ),
    ],
)
def test_helper_forwards_each_account_operation_with_fixed_arguments(
    tmp_path, operation, arguments, expected
):
    cli, observed = _fake_account_cli(tmp_path)
    helper = _build_helper(tmp_path, cli)

    result = subprocess.run(
        [str(helper), *arguments],
        input="",
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0, f"{operation}: {result.stderr}"
    assert json.loads(observed.read_text(encoding="utf-8"))["argv"] == expected


@pytest.mark.parametrize(
    "arguments",
    [
        ["arbitrary", "command"],
        ["create", "../alice", "regular"],
        ["create", "alice", "--administrator"],
        ["set-administrator", "alice", "anything"],
        ["session-valid", "20000", "0"],
        ["remove", "alice", "extra"],
    ],
)
def test_helper_rejects_unknown_or_malformed_operations(tmp_path, arguments):
    cli, observed = _fake_account_cli(tmp_path)
    helper = _build_helper(tmp_path, cli)

    result = subprocess.run(
        [str(helper), *arguments],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2
    assert "Account operation rejected." in result.stderr
    assert not observed.exists()
