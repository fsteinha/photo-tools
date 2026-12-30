"""Tests for the P6-T01 web application skeleton (Flask app factory + health endpoint)."""

import pytest

from websrv.app import AppConfigError, create_app


def test_healthz_returns_ok():
    app = create_app()
    response = app.test_client().get("/healthz")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_healthz_leaks_no_paths_or_secrets():
    app = create_app()
    body = app.test_client().get("/healthz").get_data(as_text=True)
    assert "/var/" not in body
    assert "/tmp" not in body
    assert "secret" not in body.lower()


def test_create_app_fails_closed_on_invalid_max_content_length():
    with pytest.raises(AppConfigError):
        create_app({"max_content_length": "not-a-number"})
    with pytest.raises(AppConfigError):
        create_app({"max_content_length": 0})


def test_create_app_fails_closed_on_weak_secret():
    with pytest.raises(AppConfigError):
        create_app({"secret_key": "short"})


def test_secure_cookies_default_off_and_opt_in():
    app = create_app()
    assert app.config["SESSION_COOKIE_SECURE"] is False
    app = create_app({"secure_cookies": True})
    assert app.config["SESSION_COOKIE_SECURE"] is True


def test_max_content_length_default_and_explicit():
    app = create_app()
    assert app.config["MAX_CONTENT_LENGTH"] > 0
    app = create_app({"max_content_length": 1024})
    assert app.config["MAX_CONTENT_LENGTH"] == 1024


def test_secret_key_is_generated_when_not_supplied():
    app = create_app()
    assert app.config["SECRET_KEY"]
    app2 = create_app()
    assert app2.config["SECRET_KEY"] != app.config["SECRET_KEY"]
