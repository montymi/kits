"""A bad production registration stops the server before it can issue a cookie."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from reference_app import config
from reference_app.app import app

PRODUCTION = {
    "DEVELOPMENT": False,
    "PUBLIC_URL": "https://app.test",
    "AUTH_CLIENT_ID": "browser",
    "AUTH_PROJECT_ID": "project",
    "AUTH_ORG_ID": "players",
    "AUTH_ISSUER": "https://issuer.test",
    "AUTH_STATE_SECRET": "ab" * 32,
    "GATEWAY_CLIENTS": ("gateway",),
    "SECURE_COOKIES": True,
    "DEV_USER": None,
}


@pytest.fixture
def settings(monkeypatch):
    for key, value in PRODUCTION.items():
        monkeypatch.setattr(config, key, value, raising=False)
    return monkeypatch


def test_valid_production_config_starts_offline(settings):
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200


@pytest.mark.parametrize(
    "key,value",
    [
        ("AUTH_CLIENT_ID", ""),
        ("AUTH_PROJECT_ID", ""),
        ("AUTH_ORG_ID", ""),
        ("AUTH_ISSUER", ""),
        ("AUTH_ISSUER", "http://issuer.test"),
        ("AUTH_STATE_SECRET", "ab" * 31),
        ("AUTH_STATE_SECRET", "xx" * 32),
        ("PUBLIC_URL", "https://name@app.test"),
        ("PUBLIC_URL", "https://app.test/bad"),
        ("PUBLIC_URL", "http://127.0.0.1:3010"),
        ("PUBLIC_URL", ""),
        ("GATEWAY_CLIENTS", ()),
        ("GATEWAY_CLIENTS", ("*",)),
        ("GATEWAY_CLIENTS", ("browser",)),
        ("GATEWAY_CLIENTS", ("gateway", "")),
        ("DEV_USER", "test-user"),
        ("SECURE_COOKIES", False),
        ("DEVELOPMENT", True),
    ],
)
def test_production_settings_fail_before_serving(settings, key, value):
    settings.setattr(config, key, value)
    with pytest.raises(ValueError), TestClient(app):
        pytest.fail("unusable registration accepted")


def test_parent_domain_is_forbidden(settings):
    settings.setenv("SESSION_COOKIE_DOMAIN", ".test")
    with pytest.raises(ValueError), TestClient(app):
        pytest.fail("cookie domain accepted")


def test_local_development_is_explicit_and_cannot_run_on_railway(settings):
    settings.setattr(config, "PUBLIC_URL", "http://127.0.0.1:3000")
    settings.setattr(config, "AUTH_ISSUER", "http://127.0.0.1:3200")
    settings.setattr(config, "DEVELOPMENT", True)
    settings.setattr(config, "SECURE_COOKIES", False)
    settings.setattr(config, "DEV_USER", "local")
    with TestClient(app) as client:
        assert client.get("/api/auth/me").json()["dev"] is True
    settings.setenv("RAILWAY_ENVIRONMENT", "production")
    with pytest.raises(ValueError), TestClient(app):
        pytest.fail("development mode accepted on host")
