"""Flask application factory for the Photo Tools web server.

The app owns no domain logic; it exposes a small HTTP surface over the
command-line tools via the runner and validates all input. Importing this
module must never fail at import time — configuration errors raise explicit
``AppConfigError`` at factory time and fail closed.
"""

import logging
import secrets

from flask import Flask, jsonify

from . import csrf as _csrf

DEFAULT_MAX_CONTENT_LENGTH = 10 * 1024 * 1024  # 10 MiB placeholder; tightened in P6-T06
DEFAULT_MAX_UPLOAD_BYTES = 10 * 1024 * 1024
DEFAULT_SECRET_BYTES = 32

_SESSION_COOKIE_HTTPONLY = True
_SESSION_COOKIE_SAMESITE = "Lax"


class AppConfigError(Exception):
    """Misconfiguration detected at app-factory time; fail closed."""


def _parse_max_upload_bytes(value):
    if value is None:
        return DEFAULT_MAX_UPLOAD_BYTES
    try:
        size = int(value)
    except (TypeError, ValueError) as error:
        raise AppConfigError("max_upload_bytes must be an integer byte limit.") from error
    if size <= 0:
        raise AppConfigError("max_upload_bytes must be positive.")
    return size


def _parse_max_content_length(value):
    if value is None:
        return DEFAULT_MAX_CONTENT_LENGTH
    try:
        size = int(value)
    except (TypeError, ValueError) as error:
        raise AppConfigError("max_content_length must be an integer byte limit.") from error
    if size <= 0:
        raise AppConfigError("max_content_length must be positive.")
    return size


def create_app(config=None, auth=None, routes=None):
    """Build a configured Flask application.

    ``config`` is a plain dict, e.g. ``{"secret_key": ..., "secure_cookies": True,
    "max_content_length": 10485760}``. Fails closed with ``AppConfigError`` on
    invalid values.

    ``auth`` is an optional dict with keys ``store``, ``verifier``, ``limiter``,
    ``idle_seconds``, ``absolute_seconds``, ``session_validator``, and
    ``session_epoch_provider`` (P6-T02).

    ``routes`` is an optional dict wiring the P6-T06 routes blueprint:
    ``profile_registry``, ``runner``, ``collections_root``, ``profile_root``,
    ``jobs_dir``, ``export_dir``, ``staging_root``. When present, a shared
    session store is created (if auth was not given with an explicit store) and
    stored under ``app.extensions["auth_store"]`` so routes and auth share it.
    """
    config = config or {}
    app = Flask(__name__)
    app.logger.setLevel(logging.INFO)

    _csrf.register_csrf(app)

    from .csrf import issue_csrf_token as _issue_csrf_token
    from .auth import SESSION_COOKIE as _SESSION_COOKIE
    from flask import request as _request

    @app.context_processor
    def _inject_csrf_token():
        return {
            "csrf_token": _issue_csrf_token(
                app.config.get("SECRET_KEY", ""),
                _request.cookies.get(_SESSION_COOKIE) or "",
            )
        }

    @app.context_processor
    def _inject_administrator_status():
        from .authorization import ADMIN_GROUP, get_session_uid

        auth_store = app.extensions.get("auth_store")
        admin_group_check = app.extensions.get("admin_group_check")
        uid = get_session_uid(auth_store) if auth_store is not None else None
        if uid is None or not callable(admin_group_check):
            return {"is_administrator": False}
        try:
            is_administrator = bool(admin_group_check(uid, ADMIN_GROUP))
        except Exception:
            is_administrator = False
        return {"is_administrator": is_administrator}

    @app.context_processor
    def _inject_current_username():
        from .authorization import get_session_uid

        auth_store = app.extensions.get("auth_store")
        account_manager = app.extensions.get("account_manager")
        uid = get_session_uid(auth_store) if auth_store is not None else None
        if uid is None or account_manager is None:
            return {"current_username": None}
        try:
            for account in account_manager.list_accounts():
                if isinstance(account, dict) and account.get("uid") == uid:
                    username = account.get("username")
                    if isinstance(username, str) and username.strip():
                        return {"current_username": username.strip()}
                    return {"current_username": None}
        except Exception:
            pass
        return {"current_username": None}

    auth_store = None
    if auth is not None:
        from .auth import SessionStore, create_auth_blueprint

        store = auth.get("store")
        if store is None:
            store = SessionStore(
                idle_seconds=auth.get("idle_seconds", 30 * 60),
                absolute_seconds=auth.get("absolute_seconds", 8 * 3600),
            )
        auth_store = store
        app.register_blueprint(
            create_auth_blueprint(**{**auth, "store": store})
        )

    if routes is not None:
        from .routes import create_routes_blueprint

        if auth_store is None:
            from .auth import SessionStore

            auth_store = SessionStore()
        app.extensions["auth_store"] = auth_store
        app.extensions["profile_registry"] = routes["profile_registry"]
        app.extensions["runner"] = routes["runner"]
        app.extensions["collections_root"] = routes["collections_root"]
        app.extensions["profile_root"] = routes["profile_root"]
        app.extensions["jobs_dir"] = routes["jobs_dir"]
        app.extensions["export_dir"] = routes["export_dir"]
        app.extensions["staging_root"] = routes.get("staging_root")
        app.extensions["admin_group_check"] = routes.get("admin_group_check")
        app.extensions["account_manager"] = routes.get("account_manager")
        app.extensions["setup_service"] = routes.get("setup_service")
        from .jobs import JobRunner

        app.extensions["jobs_manager"] = JobRunner(
            routes["jobs_dir"],
            routes["runner"],
            max_concurrent=routes.get("max_concurrent_jobs", 2),
        )
        app.register_blueprint(create_routes_blueprint())

    secret_key = config.get("secret_key")
    if secret_key is None:
        secret_key = secrets.token_urlsafe(DEFAULT_SECRET_BYTES)
    if not isinstance(secret_key, str) or len(secret_key) < 16:
        raise AppConfigError("secret_key must be a string of at least 16 characters.")

    max_content_length = _parse_max_content_length(config.get("max_content_length"))
    max_upload_bytes = _parse_max_upload_bytes(config.get("max_upload_bytes"))

    app.config["SECRET_KEY"] = secret_key
    app.config["SESSION_COOKIE_HTTPONLY"] = _SESSION_COOKIE_HTTPONLY
    app.config["SESSION_COOKIE_SAMESITE"] = _SESSION_COOKIE_SAMESITE
    app.config["SESSION_COOKIE_SECURE"] = bool(config.get("secure_cookies", False))
    app.config["MAX_CONTENT_LENGTH"] = max_content_length
    app.extensions["max_upload_bytes"] = max_upload_bytes

    # HTTPS boundary (P6-T03): secure cookies + HSTS + scheme hint.
    strict_https = bool(config.get("strict_https", False))
    app.config["STRICT_HTTPS"] = strict_https
    if strict_https:
        app.config["SESSION_COOKIE_SECURE"] = True
        app.config["PREFERRED_URL_SCHEME"] = "https"
        app.config["HSTS_MAX_AGE_SECONDS"] = int(config.get("hsts_max_age_seconds", 31536000))

    from .authorization import AuthorizationError as _AuthzError
    from .validation import ValidationError as _ValidationError
    import json as _json

    @app.errorhandler(_ValidationError)
    def _handle_validation_error(error):
        return _json.dumps({
            "schema_version": 1,
            "ok": False,
            "error": {"code": error.code, "message": error.message},
        }), 400, {"Content-Type": "application/json"}

    @app.errorhandler(_AuthzError)
    def _handle_authz_error(error):
        return _json.dumps({
            "schema_version": 1,
            "ok": False,
            "error": {"code": error.code, "message": error.message},
        }), error.status, {"Content-Type": "application/json"}

    @app.get("/healthz")
    def healthz():
        return jsonify({"status": "ok"}), 200

    return app
