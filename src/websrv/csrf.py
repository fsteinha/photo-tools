"""CSRF protection for state-changing requests (P6-T03).

Token is derived from the server-side session token via HMAC over the app secret.
The client never receives the server key; it receives the derived token (via
headers or form fields) and echoes it on state-changing requests. Validation is
constant-time and bound to the current session — a valid token for one session
never validates in another.
"""

import hashlib
import hmac

SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}
TOKEN_FIELD = "csrf_token"
TOKEN_HEADER = "X-CSRF-Token"


def issue_csrf_token(secret, session_key):
    if not secret or not session_key:
        return ""
    return hmac.new(
        secret.encode("utf-8"),
        str(session_key).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def validate_csrf_token(secret, session_key, token):
    if not secret or not session_key or not token:
        return False
    expected = issue_csrf_token(secret, session_key)
    return hmac.compare_digest(expected, str(token))


def _request_session_key():
    from flask import request
    from .auth import SESSION_COOKIE

    return request.cookies.get(SESSION_COOKIE) or ""


def _request_token(app):
    from flask import request

    token = request.form.get(TOKEN_FIELD)
    if token:
        return token
    return request.headers.get(TOKEN_HEADER) or ""


def register_csrf(app):
    """Attach the CSRF before-request guard to ``app``."""

    @app.before_request
    def _csrf_guard():
        from flask import request

        if request.method.upper() in SAFE_METHODS:
            return None
        # Auth lifecycle endpoints are exempt: there is no session to protect yet
        # (login) or the session is being torn down (logout). All other mutating
        # requests require a valid session-bound token.
        if request.endpoint in ("auth.login", "auth.logout"):
            return None
        session_key = _request_session_key()
        token = _request_token(app)
        if not validate_csrf_token(app.config["SECRET_KEY"], session_key, token):
            return "Bad or missing CSRF token.", 400
        return None

    @app.after_request
    def _security_headers(response):
        from flask import current_app

        if current_app.config.get("STRICT_HTTPS", False):
            max_age = current_app.config.get("HSTS_MAX_AGE_SECONDS", 31536000)
            response.headers["Strict-Transport-Security"] = f"max-age={max_age}"
        return response
