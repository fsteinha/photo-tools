"""Verify container-local Linux credentials through the restricted PAM helper."""

import os
import re
import subprocess


_USERNAME = re.compile(r"[a-z_][a-z0-9_-]{0,31}\Z")
_MAX_PASSWORD_LENGTH = 4096
_MIN_UID = 20000


def verify_local_credentials(username, password, helper_path=None, timeout=5):
    """Return a managed local UID or ``None`` without exposing credentials."""
    if (
        not isinstance(username, str)
        or not _USERNAME.fullmatch(username)
        or not isinstance(password, str)
        or not password
        or len(password) > _MAX_PASSWORD_LENGTH
        or any(character in password for character in "\x00\r\n")
    ):
        return None

    helper = helper_path or os.environ.get(
        "PHOTO_TOOLS_AUTH_HELPER",
        "/usr/local/bin/photo-auth",
    )
    try:
        result = subprocess.run(
            [helper, username],
            input=password + "\n",
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0 or len(result.stdout) > 32:
        return None
    try:
        uid = int(result.stdout.strip())
    except (TypeError, ValueError):
        return None
    return uid if uid >= _MIN_UID else None
