"""Tests for the P6-T03 CSRF protection and HTTPS boundary."""

import time

import pytest
from flask import Blueprint

from websrv.app import create_app
from websrv.auth import create_auth_blueprint, SESSION_COOKIE
from websrv.csrf import issue_csrf_token, validate_csrf_token


def _app_with_csrf(*, strict_https=False, accounts=None):
    accounts = accounts if accounts is not None else {"alice": (1000, "pw")}
    verifier = lambda username, password: (
        accounts[username][0]
        if username in accounts and accounts[username][1] == password
        else None
    )
    app = create_app(
        {"secret_key": "s" * 32, "strict_https": strict_https},
        auth={"verifier": verifier},
    )

    bp = Blueprint("test", __name__)

    @bp.post("/ping")
    def ping():
        return "pong", 200

    @bp.get("/ping-get")
    def ping_get():
        return "pong", 200

    app.register_blueprint(bp)
    return app


def _login_cookie(app):
    client = app.test_client()
    response = client.post("/login", data={"username": "alice", "password": "pw"})
    cookie_header = response.headers["Set-Cookie"]
    token = cookie_header.split("=", 1)[1].split(";", 1)[0]
    return client, token


def test_unsigned_post_without_token_is_rejected():
    app = _app_with_csrf()
    client = app.test_client()
    response = client.post("/ping")
    assert response.status_code == 400


def test_get_requests_pass_through():
    app = _app_with_csrf()
    client = app.test_client()
    assert client.get("/ping-get").status_code == 200


def test_valid_token_allows_post():
    app = _app_with_csrf()
    client, token = _login_cookie(app)
    csrf = issue_csrf_token(app.config["SECRET_KEY"], token)
    response = client.post(
        "/ping", headers={"X-CSRF-Token": csrf}
    )
    assert response.status_code == 200


def test_token_from_another_session_does_not_validate():
    app = _app_with_csrf()
    client, token = _login_cookie(app)
    # attacker crafts a token for a different session
    attacker_token = "a" * 32
    attacker_csrf = issue_csrf_token(app.config["SECRET_KEY"], attacker_token)
    response = client.post("/ping", headers={"X-CSRF-Token": attacker_csrf})
    assert response.status_code == 400


def test_expired_session_token_uses_stale_token():
    from websrv.auth import SessionStore

    now_holder = [time.time()]

    def fake_now():
        return now_holder[0]

    store = SessionStore(idle_seconds=10, absolute_seconds=100, now=fake_now)
    stale_token = store.create(1000)
    now_holder[0] += 11
    assert store.get(stale_token) is None
    # validation itself is stateless; expiry is enforced by SessionStore.get()
    assert validate_csrf_token("s" * 32, stale_token, issue_csrf_token("s" * 32, stale_token))



def test_strict_https_sets_hsts_and_secure_cookie():
    app = _app_with_csrf(strict_https=True)
    client = app.test_client()
    response = client.get("/healthz")
    assert "Strict-Transport-Security" in response.headers
    assert "max-age=" in response.headers["Strict-Transport-Security"]
    # login response sets secure cookie flag
    response = client.post("/login", data={"username": "alice", "password": "pw"})
    assert "Secure" in response.headers["Set-Cookie"]


def test_no_hsts_when_not_strict_https():
    app = _app_with_csrf(strict_https=False)
    client = app.test_client()
    response = client.get("/healthz")
    assert "Strict-Transport-Security" not in response.headers


def test_csrf_token_never_exposed_in_healthz_response():
    app = _app_with_csrf()
    body = app.test_client().get("/healthz").get_data(as_text=True)
    assert "csrf" not in body.lower()
