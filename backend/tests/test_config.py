"""Configuration and startup validation tests (Task L2)."""

import pytest

from app.auth import get_auth_secret_key, is_cookie_secure, validate_auth_config
from app.main import DEFAULT_DEV_CORS_ORIGINS, get_cors_allowed_origins, validate_startup_config

VALID_TEST_SECRET = "unit-test-secret-value-at-least-32-chars-long"


def test_cors_non_production_defaults_include_localhost(monkeypatch):
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("CORS_ALLOWED_ORIGINS", raising=False)
    origins = get_cors_allowed_origins()
    assert origins == DEFAULT_DEV_CORS_ORIGINS
    assert "http://localhost:5173" in origins
    assert "http://127.0.0.1:5173" in origins


def test_cors_trims_and_ignores_empty_entries(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv(
        "CORS_ALLOWED_ORIGINS",
        " https://shop.example.com , , https://admin.example.com ",
    )
    assert get_cors_allowed_origins() == [
        "https://shop.example.com",
        "https://admin.example.com",
    ]


def test_cors_production_missing_fails(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("CORS_ALLOWED_ORIGINS", raising=False)
    with pytest.raises(RuntimeError, match="CORS_ALLOWED_ORIGINS"):
        get_cors_allowed_origins()


@pytest.mark.parametrize("bad_value", ["*", "https://shop.example.com,*", "https://*.example.com"])
def test_cors_wildcard_fails(monkeypatch, bad_value):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", bad_value)
    with pytest.raises(RuntimeError, match="Wildcard"):
        get_cors_allowed_origins()


@pytest.mark.parametrize(
    "bad_secret",
    [
        "",
        "   ",
        "too-short-secret",
        "replace-with-a-random-string-at-least-32-chars",
        "changeme-1234567890-1234567890-1234567890",
    ],
)
def test_invalid_auth_secret_fails_without_echoing_value(monkeypatch, bad_secret):
    monkeypatch.setenv("AUTH_SECRET_KEY", bad_secret)
    with pytest.raises(RuntimeError) as exc_info:
        get_auth_secret_key()
    if bad_secret.strip():
        assert bad_secret not in str(exc_info.value)


def test_production_insecure_cookie_fails(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("AUTH_SECRET_KEY", VALID_TEST_SECRET)
    monkeypatch.setenv("AUTH_COOKIE_SECURE", "false")
    with pytest.raises(RuntimeError, match="AUTH_COOKIE_SECURE"):
        validate_auth_config()


def test_production_cookie_defaults_secure(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("AUTH_SECRET_KEY", VALID_TEST_SECRET)
    monkeypatch.delenv("AUTH_COOKIE_SECURE", raising=False)
    assert is_cookie_secure() is True


def test_validate_startup_config_passes_with_valid_production_env(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("AUTH_SECRET_KEY", VALID_TEST_SECRET)
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://shop.example.com")
    monkeypatch.delenv("AUTH_COOKIE_SECURE", raising=False)
    validate_startup_config()
