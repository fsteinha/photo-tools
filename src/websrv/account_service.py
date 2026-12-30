"""Restricted client for container-local Linux account management."""

import json
import os
import re
import subprocess


_USERNAME = re.compile(r"[a-z_][a-z0-9_-]{0,31}\Z")
_MAX_PASSWORD_LENGTH = 4096
_MAX_OUTPUT_BYTES = 1024 * 1024


class AccountServiceError(Exception):
    """Safe account-service error suitable for display to an administrator."""


class AccountService:
    """Invoke only the fixed account-helper protocol; never invoke a shell."""

    def __init__(self, helper_path="/usr/local/bin/photo-account-helper", timeout=30):
        self.helper_path = helper_path
        self.timeout = timeout

    @staticmethod
    def _username(username):
        if not isinstance(username, str) or not _USERNAME.fullmatch(username):
            raise AccountServiceError("Use a valid local Linux username.")
        return username

    @staticmethod
    def _password(password):
        if (
            not isinstance(password, str)
            or not password
            or len(password) > _MAX_PASSWORD_LENGTH
            or any(character in password for character in ":\x00\r\n")
        ):
            raise AccountServiceError(
                "Password must be non-empty, no longer than 4096 characters, "
                "and contain no colon or line break."
            )
        return password

    def _run(self, arguments, password=None):
        if password is not None:
            password = self._password(password) + "\n"
        try:
            result = subprocess.run(
                [self.helper_path, *arguments],
                input=password,
                text=True,
                capture_output=True,
                check=False,
                timeout=self.timeout,
                env={"PATH": "/usr/bin:/bin"},
            )
        except subprocess.TimeoutExpired as error:
            raise AccountServiceError("The account operation timed out.") from error
        except OSError as error:
            raise AccountServiceError("The account-management helper is unavailable.") from error
        if len(result.stdout) > _MAX_OUTPUT_BYTES or len(result.stderr) > 4096:
            raise AccountServiceError("The account-management helper returned invalid output.")
        if result.returncode != 0:
            message = result.stderr.strip()
            if message.startswith("Error: "):
                message = message[7:]
            if not message or len(message) > 300:
                message = "The account operation could not be completed."
            raise AccountServiceError(message)
        return result.stdout

    def list_accounts(self):
        output = self._run(["list"])
        try:
            records = json.loads(output)
        except (TypeError, ValueError) as error:
            raise AccountServiceError("The account list is invalid.") from error
        if not isinstance(records, list):
            raise AccountServiceError("The account list is invalid.")
        accounts = []
        for record in records:
            if (
                not isinstance(record, dict)
                or set(record) != {"username", "uid", "administrator", "active"}
                or not isinstance(record["username"], str)
                or not _USERNAME.fullmatch(record["username"])
                or type(record["uid"]) is not int
                or record["uid"] < 20000
                or type(record["administrator"]) is not bool
                or type(record["active"]) is not bool
            ):
                raise AccountServiceError("The account list is invalid.")
            accounts.append(dict(record))
        return accounts

    def is_active_uid(self, uid):
        if type(uid) is not int or uid < 20000:
            return False
        output = self._run(["is-active", str(uid)]).strip()
        if output not in {"active", "inactive"}:
            raise AccountServiceError("The account status is invalid.")
        return output == "active"

    def session_epoch(self, uid):
        if type(uid) is not int or uid < 20000:
            raise AccountServiceError("The account status is invalid.")
        output = self._run(["session-epoch", str(uid)]).strip()
        if not output.isdecimal() or int(output) < 1:
            raise AccountServiceError("The account session is unavailable.")
        return int(output)

    def is_session_valid(self, uid, session_epoch):
        if (
            type(uid) is not int
            or uid < 20000
            or type(session_epoch) is not int
            or session_epoch < 1
        ):
            return False
        output = self._run(["session-valid", str(uid), str(session_epoch)]).strip()
        if output not in {"valid", "invalid"}:
            raise AccountServiceError("The account session status is invalid.")
        return output == "valid"

    def create_account(self, username, administrator, password):
        username = self._username(username)
        if type(administrator) is not bool:
            raise AccountServiceError("The administrator setting is invalid.")
        role = "administrator" if administrator else "regular"
        self._run(["create", username, role], password=password)

    def reset_password(self, username, password):
        self._run(["reset-password", self._username(username)], password=password)

    def set_administrator(self, username, enabled):
        if type(enabled) is not bool:
            raise AccountServiceError("The administrator setting is invalid.")
        self._run(["set-administrator", self._username(username), "yes" if enabled else "no"])

    def enable_account(self, username):
        self._run(["enable", self._username(username)])

    def disable_account(self, username):
        self._run(["disable", self._username(username)])

    def remove_account(self, username):
        self._run(["remove", self._username(username)])
