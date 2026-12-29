"""Security tests for login rate limiting, security headers, and logging (Task L6a)."""

import pytest

from app.auth import (
    get_login_max_failed_attempts,
    get_login_window_minutes,
    login_rate_limiter,
)
from tests.conftest import DUMMY_OWNER_PASSWORD


def test_repeated_failed_logins_trigger_429_with_retry_after(client, owner_user):
    for _ in range(5):
        resp = client.post(
            "/api/auth/login",
            json={"username": owner_user.username, "password": "WrongPassword!"},
        )
        assert resp.status_code == 401
        assert resp.json()["detail"] == "Invalid username or password"

    blocked = client.post(
        "/api/auth/login",
        json={"username": owner_user.username, "password": "WrongPassword!"},
    )
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers
    assert int(blocked.headers["Retry-After"]) >= 1
    assert "Too many failed login attempts" in blocked.json()["detail"]

    # Even valid password stays blocked while rate-limited
    valid_while_blocked = client.post(
        "/api/auth/login",
        json={"username": owner_user.username, "password": DUMMY_OWNER_PASSWORD},
    )
    assert valid_while_blocked.status_code == 429


def test_unknown_username_rate_limited_identically(client):
    for _ in range(5):
        resp = client.post(
            "/api/auth/login",
            json={"username": "no_such_user_rate", "password": "WrongPassword!"},
        )
        assert resp.status_code == 401
        assert resp.json()["detail"] == "Invalid username or password"

    blocked = client.post(
        "/api/auth/login",
        json={"username": "no_such_user_rate", "password": "WrongPassword!"},
    )
    assert blocked.status_code == 429
    assert "Too many failed login attempts" in blocked.json()["detail"]


def test_successful_login_resets_failure_counter(client, owner_user):
    for _ in range(4):
        resp = client.post(
            "/api/auth/login",
            json={"username": owner_user.username, "password": "WrongPassword!"},
        )
        assert resp.status_code == 401

    ok = client.post(
        "/api/auth/login",
        json={"username": owner_user.username, "password": DUMMY_OWNER_PASSWORD},
    )
    assert ok.status_code == 200

    # After reset, 4 more failures still return 401 (not 429)
    for _ in range(4):
        resp = client.post(
            "/api/auth/login",
            json={"username": owner_user.username, "password": "WrongPassword!"},
        )
        assert resp.status_code == 401


def test_different_username_not_blocked(client, owner_user, staff_user):
    for _ in range(5):
        assert (
            client.post(
                "/api/auth/login",
                json={"username": owner_user.username, "password": "WrongPassword!"},
            ).status_code
            == 401
        )
    assert (
        client.post(
            "/api/auth/login",
            json={"username": owner_user.username, "password": "WrongPassword!"},
        ).status_code
        == 429
    )
    # Different username can still attempt login
    other = client.post(
        "/api/auth/login",
        json={"username": staff_user.username, "password": "WrongPassword!"},
    )
    assert other.status_code == 401


def test_x_forwarded_for_ignored_unless_trusted(client, owner_user, monkeypatch):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "false")
    for idx in range(5):
        resp = client.post(
            "/api/auth/login",
            json={"username": owner_user.username, "password": "WrongPassword!"},
            headers={"X-Forwarded-For": f"203.0.113.{idx + 1}"},
        )
        assert resp.status_code == 401

    blocked = client.post(
        "/api/auth/login",
        json={"username": owner_user.username, "password": "WrongPassword!"},
        headers={"X-Forwarded-For": "203.0.113.99"},
    )
    assert blocked.status_code == 429


def test_x_forwarded_for_separates_ips_when_trusted(client, owner_user, monkeypatch):
    monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
    login_rate_limiter.reset()
    for _ in range(5):
        assert (
            client.post(
                "/api/auth/login",
                json={"username": owner_user.username, "password": "WrongPassword!"},
                headers={"X-Forwarded-For": "198.51.100.1"},
            ).status_code
            == 401
        )
    assert (
        client.post(
            "/api/auth/login",
            json={"username": owner_user.username, "password": "WrongPassword!"},
            headers={"X-Forwarded-For": "198.51.100.1"},
        ).status_code
        == 429
    )
    other_ip = client.post(
        "/api/auth/login",
        json={"username": owner_user.username, "password": "WrongPassword!"},
        headers={"X-Forwarded-For": "198.51.100.2"},
    )
    assert other_ip.status_code == 401


def test_security_headers_on_health_and_auth_error(client, monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    health = client.get("/health")
    assert health.status_code == 200
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["x-frame-options"] == "DENY"
    assert health.headers["referrer-policy"] == "no-referrer"
    assert "camera=()" in health.headers["permissions-policy"]
    assert "strict-transport-security" not in health.headers

    unauth = client.get("/api/parts")
    assert unauth.status_code == 401
    assert unauth.headers["x-content-type-options"] == "nosniff"
    assert unauth.headers["x-frame-options"] == "DENY"

    monkeypatch.setenv("APP_ENV", "production")
    prod_health = client.get("/health")
    assert prod_health.status_code == 200
    assert "max-age=31536000" in prod_health.headers["strict-transport-security"]


@pytest.mark.parametrize("bad_value", ["0", "-3", "abc"])
def test_rate_limit_env_validation(monkeypatch, bad_value):
    monkeypatch.setenv("LOGIN_MAX_FAILED_ATTEMPTS", bad_value)
    with pytest.raises(RuntimeError):
        get_login_max_failed_attempts()

    monkeypatch.setenv("LOGIN_WINDOW_MINUTES", bad_value)
    with pytest.raises(RuntimeError):
        get_login_window_minutes()
