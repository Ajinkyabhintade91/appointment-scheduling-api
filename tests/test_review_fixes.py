"""Regression tests for defects found in the pre-publication review (2026-11).

Each test was written to fail against the original code before the fix landed.
"""

from datetime import timedelta

import pytest
from conftest import auth_header, login, register
from fastapi.testclient import TestClient

from appointment_api.config import DEV_JWT_SECRET, InsecureConfigurationError, Settings, settings
from appointment_api.main import app

# --- startup safety: the production check must actually run ----------------


def test_startup_refuses_dev_secret_in_production(monkeypatch):
    """README and config promised this; the original code never called the check."""
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "jwt_secret", DEV_JWT_SECRET)
    with pytest.raises(InsecureConfigurationError):
        with TestClient(app):
            pass


def test_startup_refuses_short_secret_in_production(monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "jwt_secret", "too-short")
    with pytest.raises(InsecureConfigurationError):
        with TestClient(app):
            pass


def test_startup_allows_dev_secret_in_development(monkeypatch):
    monkeypatch.setattr(settings, "environment", "development")
    monkeypatch.setattr(settings, "jwt_secret", DEV_JWT_SECRET)
    with TestClient(app) as c:
        assert c.get("/healthz").status_code == 200


def test_env_example_placeholder_secret_is_rejected():
    """Copying .env.example without editing it must not yield a 'valid' secret."""
    from appointment_api.config import ENV_EXAMPLE_PLACEHOLDER, assert_production_ready

    with pytest.raises(InsecureConfigurationError):
        assert_production_ready(Settings(jwt_secret=ENV_EXAMPLE_PLACEHOLDER))


# --- account identity --------------------------------------------------------


def test_email_is_case_insensitive_for_registration(client):
    register(client, "Mixed.Case@Example.com")
    again = client.post(
        "/auth/register",
        json={"email": "mixed.case@example.com", "password": "password123",
              "full_name": "Dup", "role": "customer"},
    )
    assert again.status_code == 409


def test_login_works_regardless_of_email_case(client):
    register(client, "Someone@Example.com")
    assert login(client, "someone@EXAMPLE.com")


def test_concurrent_duplicate_registration_returns_409_not_500(client, monkeypatch):
    """If two requests pass the 'already registered?' check at once, the database's
    unique constraint is the real guard; its error must become a 409, not a crash."""
    from appointment_api.routers import auth

    register(client, "race@example.com")
    monkeypatch.setattr(auth, "_email_taken", lambda db, email: False)
    response = client.post(
        "/auth/register",
        json={"email": "race@example.com", "password": "password123",
              "full_name": "Second", "role": "customer"},
    )
    assert response.status_code == 409


# --- input validation --------------------------------------------------------


@pytest.mark.parametrize("field", ["name", "duration_minutes", "price_cents", "is_active"])
def test_patching_required_field_to_null_is_422_not_500(client, provider_setup, field):
    response = client.patch(
        f"/services/{provider_setup['service']['id']}",
        json={field: None},
        headers=auth_header(provider_setup["token"]),
    )
    assert response.status_code == 422


def test_bcrypt_rounds_below_minimum_rejected_at_config_time():
    with pytest.raises(ValueError):
        Settings(bcrypt_rounds=2)


# --- API contract ------------------------------------------------------------


def test_returned_timestamps_are_explicitly_utc(client, provider_setup, customer_token):
    """A bare '2026-12-14T10:00:00' is ambiguous to clients in other timezones."""
    response = client.post(
        "/appointments",
        json={"service_id": provider_setup["service"]["id"],
              "start_at": provider_setup["slot"].isoformat()},
        headers=auth_header(customer_token),
    )
    body = response.json()
    assert body["start_at"].endswith("Z")
    assert body["end_at"].endswith("Z")


def test_provider_cannot_book_own_service(client, provider_setup):
    response = client.post(
        "/appointments",
        json={"service_id": provider_setup["service"]["id"],
              "start_at": (provider_setup["slot"] + timedelta(hours=1)).isoformat()},
        headers=auth_header(provider_setup["token"]),
    )
    assert response.status_code == 409
    assert "own service" in response.json()["detail"]
