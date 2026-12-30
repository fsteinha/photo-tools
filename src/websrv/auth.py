"""Container-local authentication, server-side sessions, and rate limiting (P6-T02).

Sessions are opaque opaque IDs held server-side. The cookie carries only the opaque
token; the Flask session never holds credentials, identity beyond the UID, or any
path-like data. Login attempts go through an injected verifier (the PAM helper is
wired in the deployment layer); this module never reads host account databases.
"""

import secrets
import threading
import time
from dataclasses import dataclass
from typing import Optional

from flask import Blueprint, current_app, redirect, render_template, request, url_for

SESSION_COOKIE = "photo_tools_session"
DEFAULT_IDLE_SECONDS = 30 * 60
DEFAULT_ABSOLUTE_SECONDS = 8 * 3600
GENERIC_LOGIN_ERROR = "Invalid username or password."
GENERIC_RATE_LIMIT_ERROR = "Too many login attempts. Try again later."


def _utc_now():
    return time.time()


@dataclass(frozen=True)
class SessionRecord:
    uid: int
    created_at: float
    idle_expires_at: float
    absolute_expires_at: float
    auth_epoch: Optional[int] = None


class SessionStore:
    """Ephemeral, in-memory session store. Never persisted to disk."""

    def __init__(self, idle_seconds=DEFAULT_IDLE_SECONDS, absolute_seconds=DEFAULT_ABSOLUTE_SECONDS, now=None):
        if idle_seconds < 1:
            raise ValueError("idle_seconds must be at least 1.")
        if absolute_seconds < 1:
            raise ValueError("absolute_seconds must be at least 1.")
        self.idle_seconds = idle_seconds
        self.absolute_seconds = absolute_seconds
        self._now = now or _utc_now
        self._sessions = {}
        self._lock = threading.Lock()

    def create(self, uid, auth_epoch=None):
        with self._lock:
            token = secrets.token_urlsafe(32)
            now = self._now()
            record = SessionRecord(
                uid=int(uid),
                created_at=now,
                idle_expires_at=now + self.idle_seconds,
                absolute_expires_at=now + self.absolute_seconds,
                auth_epoch=auth_epoch,
            )
            self._sessions[token] = record
            return token

    def get(self, token):
        with self._lock:
            record = self._sessions.get(token)
            if record is None:
                return None
            now = self._now()
            if now >= record.absolute_expires_at or now >= record.idle_expires_at:
                del self._sessions[token]
                return None
            refreshed = SessionRecord(
                uid=record.uid,
                created_at=record.created_at,
                idle_expires_at=now + self.idle_seconds,
                absolute_expires_at=record.absolute_expires_at,
                auth_epoch=record.auth_epoch,
            )
            self._sessions[token] = refreshed
            return refreshed

    def invalidate(self, token):
        with self._lock:
            return self._sessions.pop(token, None) is not None

    def invalidate_uid(self, uid):
        with self._lock:
            tokens = [
                token for token, record in self._sessions.items()
                if record.uid == uid
            ]
            for token in tokens:
                del self._sessions[token]
            return len(tokens)


def verify_credentials(verifier, username, password):
    """Verify credentials with the injected verifier; return the uid or None.

    The verifier must return the container-local UID (int) or None for a failure.
    Raises are swallowed so callers never see verifier internals.
    """
    if not username or not password:
        return None
    try:
        uid = verifier(username, password)
    except Exception:
        return None
    try:
        uid = int(uid)
    except (TypeError, ValueError):
        return None
    if uid <= 0:
        return None
    return uid


def login_rate_limiter():
    from .login_limit import LoginRateLimiter

    return LoginRateLimiter()


def create_auth_blueprint(
    store=None,
    verifier=None,
    limiter=None,
    idle_seconds=DEFAULT_IDLE_SECONDS,
    absolute_seconds=DEFAULT_ABSOLUTE_SECONDS,
    session_validator=None,
    session_epoch_provider=None,
):
    """Build the /login and /logout blueprint.

    ``verifier`` is a callable ``(username, password) -> uid|None`` (the deployment
    layer wires the container-local PAM helper). ``limiter`` is a sliding-window
    limiter or None to disable rate limiting (tests only).
    """
    store = store if store is not None else SessionStore(idle_seconds, absolute_seconds)
    limiter = limiter if limiter is not None else login_rate_limiter()
    bp = Blueprint("auth", __name__)

    def _current_uid():
        token = request.cookies.get(SESSION_COOKIE)
        if token is None:
            return None
        record = store.get(token)
        if record is None:
            return None
        if session_validator is not None:
            try:
                if session_epoch_provider is not None:
                    active = (
                        record.auth_epoch is not None
                        and session_validator(record.uid, record.auth_epoch)
                    )
                else:
                    active = session_validator(record.uid)
            except Exception:
                current_app.logger.error(
                    "Account session validation failed for uid=%d.",
                    record.uid,
                    exc_info=True,
                )
                active = False
            if not active:
                store.invalidate(token)
                return None
        return record.uid

    @bp.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "GET":
            return render_template("login.html", notice=request.args.get("notice"))

        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        key = f"{request.remote_addr or 'unknown'}:{username}"
        if not limiter.allow(key):
            return _reject(GENERIC_RATE_LIMIT_ERROR), 429
        uid = verify_credentials(verifier or _default_verifier, username, password)
        if uid is None:
            return _reject(GENERIC_LOGIN_ERROR), 401
        auth_epoch = None
        if session_epoch_provider is not None:
            try:
                auth_epoch = session_epoch_provider(uid)
                if type(auth_epoch) is not int or auth_epoch < 1:
                    raise ValueError("Invalid account session epoch.")
            except Exception:
                current_app.logger.error(
                    "Account session state lookup failed for uid=%d.",
                    uid,
                    exc_info=True,
                )
                return _reject("Account status is unavailable."), 503
        token = store.create(uid, auth_epoch)
        response = redirect(url_for("index") if "index" in _blueprint_names() else "/")
        response.set_cookie(
            SESSION_COOKIE,
            token,
            httponly=True,
            samesite="Lax",
            secure=bool(_secure_flag()),
            max_age=int(store.absolute_seconds),
        )
        return response

    @bp.post("/logout")
    def logout():
        token = request.cookies.get(SESSION_COOKIE)
        if token is not None:
            store.invalidate(token)
        response = redirect(url_for("auth.login"))
        response.delete_cookie(SESSION_COOKIE)
        return response

    @bp.get("/me")
    def me():
        uid = _current_uid()
        if uid is None:
            return redirect(url_for("auth.login"))
        return {"uid": uid}

    return bp


def _secure_flag():
    from flask import current_app

    return bool(current_app.config.get("SESSION_COOKIE_SECURE", False))


def _default_verifier(username, password):
    raise RuntimeError("No verifier wired; container-local auth is not configured.")


def _blueprint_names():
    # Flask Blueprint names are not readily enumerable outside create_app; the
    # redirect target is simply "/" which exists after P6-T06 registers routes.
    return set()


def _reject(message):
    return render_template("login.html", error_message=message)


def _current_uid_from_request(store):
    token = request.cookies.get(SESSION_COOKIE)
    if token is None:
        return None
    record = store.get(token)
    return record.uid if record is not None else None
