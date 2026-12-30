"""Tests for the P6-T02 auth/session module."""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from websrv.app import create_app
from websrv.auth import (
    GENERIC_LOGIN_ERROR,
    SESSION_COOKIE,
    SessionStore,
    create_auth_blueprint,
    verify_credentials,
)
from websrv.login_limit import LoginRateLimiter


def _uid_for(accounts):
    # accounts: {username: (uid, password)}
    return lambda username, password: (
        accounts[username][0]
        if username in accounts and accounts[username][1] == password
        else None
    )


def _app_with_auth(monkeypatch=None, accounts=None, idle_seconds=1800, absolute_seconds=28800, limiter=None):
    accounts = accounts if accounts is not None else {"alice": (1000, "pw")}
    verifier = _uid_for(accounts)
    app = create_app({"secret_key": "x" * 32}, auth={
        "verifier": verifier,
        "idle_seconds": idle_seconds,
        "absolute_seconds": absolute_seconds,
        "limiter": limiter or LoginRateLimiter(max_attempts=10, window_seconds=60),
    })
    return app


def test_get_login_renders_sign_in_form():
    app = _app_with_auth()
    response = app.test_client().get("/login")
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert 'action="/login"' in body
    assert 'name="username"' in body
    assert 'name="password"' in body


def test_successful_login_sets_cookie_and_me_returns_uid():
    app = _app_with_auth()
    client = app.test_client()
    response = client.post("/login", data={"username": "alice", "password": "pw"})
    assert response.status_code == 302
    assert response.headers.get("Set-Cookie")
    cookie = response.headers["Set-Cookie"]
    assert SESSION_COOKIE in cookie
    assert "HttpOnly" in cookie
    me = client.get("/me")
    assert me.status_code == 200
    assert me.get_json() == {"uid": 1000}


def test_logout_invalidates_session():
    app = _app_with_auth()
    client = app.test_client()
    client.post("/login", data={"username": "alice", "password": "pw"})
    response = client.post("/logout")
    assert response.status_code == 302
    me = client.get("/me", follow_redirects=True)
    assert me.status_code != 200 or me.get_json(silent=True) is None


def test_wrong_password_is_generic_and_unauthenticated():
    app = _app_with_auth()
    client = app.test_client()
    response = client.post("/login", data={"username": "alice", "password": "wrong"})
    assert response.status_code == 401
    assert GENERIC_LOGIN_ERROR in response.get_data(as_text=True)
    # no session cookie on failure
    assert SESSION_COOKIE not in response.headers.get("Set-Cookie", "")


def test_unknown_user_and_wrong_password_look_identical():
    app = _app_with_auth()
    client = app.test_client()
    r1 = client.post("/login", data={"username": "alice", "password": "wrong"})
    r2 = client.post("/login", data={"username": "nonexistent", "password": "wrong"})
    assert r1.status_code == r2.status_code == 401
    assert r1.get_data(as_text=True) == r2.get_data(as_text=True)


def test_rate_limit_blocks_repeated_failures_with_429():
    app = _app_with_auth(
        limiter=LoginRateLimiter(max_attempts=2, window_seconds=60),
    )
    client = app.test_client()
    r1 = client.post("/login", data={"username": "alice", "password": "wrong"})
    r2 = client.post("/login", data={"username": "alice", "password": "wrong"})
    r3 = client.post("/login", data={"username": "alice", "password": "wrong"})
    assert r1.status_code == 401
    assert r2.status_code == 401
    assert r3.status_code == 429


def test_rate_limiter_enforces_attempt_limit_across_threads():
    limiter = LoginRateLimiter(max_attempts=7, window_seconds=60)
    with ThreadPoolExecutor(max_workers=16) as executor:
        results = list(executor.map(limiter.allow, ["same-user"] * 64))
    assert sum(results) == 7


def test_expired_idle_session_is_rejected():
    now_holder = [time.time()]

    def fake_now():
        return now_holder[0]

    store = SessionStore(idle_seconds=10, absolute_seconds=3600, now=fake_now)
    token = store.create(1000)
    now_holder[0] += 11
    assert store.get(token) is None


def test_expired_absolute_session_is_rejected():
    now_holder = [time.time()]

    def fake_now():
        return now_holder[0]

    store = SessionStore(idle_seconds=3600, absolute_seconds=100, now=fake_now)
    token = store.create(1000)
    now_holder[0] += 101
    assert store.get(token) is None


def test_session_store_never_stores_credentials():
    store = SessionStore()
    token = store.create(1000)
    record = store.get(token)
    assert record.uid == 1000
    assert record.created_at > 0
    assert record.idle_expires_at > record.created_at
    assert record.absolute_expires_at > record.created_at


def test_account_auth_epoch_invalidates_sessions_after_cli_style_role_change():
    current_epoch = [4]
    app = create_app(
        {"secret_key": "x" * 32},
        auth={
            "verifier": lambda username, password: (
                20000 if username == "alice" and password == "pw" else None
            ),
            "session_epoch_provider": lambda _uid: current_epoch[0],
            "session_validator": lambda _uid, epoch: epoch == current_epoch[0],
            "limiter": LoginRateLimiter(max_attempts=10, window_seconds=60),
        },
    )
    client = app.test_client()

    assert client.post("/login", data={"username": "alice", "password": "pw"}).status_code == 302
    assert client.get("/me").json == {"uid": 20000}
    current_epoch[0] += 1

    assert client.get("/me").status_code == 302


def test_login_fails_closed_when_account_session_state_is_unavailable():
    def unavailable_epoch(_uid):
        raise RuntimeError("private account-state diagnostic")

    app = create_app(
        {"secret_key": "x" * 32},
        auth={
            "verifier": lambda _username, _password: 20000,
            "session_epoch_provider": unavailable_epoch,
            "session_validator": lambda _uid, _epoch: True,
            "limiter": LoginRateLimiter(max_attempts=10, window_seconds=60),
        },
    )
    client = app.test_client()

    response = client.post("/login", data={"username": "alice", "password": "pw"})

    assert response.status_code == 503
    assert "private account-state diagnostic" not in response.get_data(as_text=True)
    assert SESSION_COOKIE not in response.headers.get("Set-Cookie", "")


def test_verify_credentials_swallows_verifier_exception():
    def bad_verifier(username, password):
        raise RuntimeError("boom")

    assert verify_credentials(bad_verifier, "alice", "pw") is None


def test_verify_credentials_returns_none_for_bad_uid():
    assert verify_credentials(lambda u, p: "not-a-uid", "alice", "pw") is None
    assert verify_credentials(lambda u, p: 0, "alice", "pw") is None


def test_invalid_uid_rejected_at_creation():
    store = SessionStore()
    with pytest.raises(ValueError):
        store.create("not-a-uid")
