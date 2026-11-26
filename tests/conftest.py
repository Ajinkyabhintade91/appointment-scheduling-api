"""Test fixtures.

The environment is configured *before* importing the application, because
settings are read at import time and the app must never touch a developer's
real database during a test run.
"""

from __future__ import annotations

import os
import pathlib
import tempfile
from datetime import UTC, datetime, timedelta

_tmpdir = tempfile.mkdtemp(prefix="appointment-api-tests-")
# SQLite by default. Set TEST_DATABASE_URL to run the same suite against
# PostgreSQL, e.g. postgresql+psycopg://postgres:postgres@localhost:55432/test
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", f"sqlite:///{pathlib.Path(_tmpdir, 'test.db').as_posix()}"
)
# At least 32 bytes, so tests exercise a key length the algorithm actually
# permits rather than emitting an InsecureKeyLengthWarning on every call.
os.environ["JWT_SECRET"] = "test-secret-that-is-long-enough-for-hs256-abcdef"
os.environ["CANCELLATION_WINDOW_MINUTES"] = "60"
# Lowest legal bcrypt work factor: keeps the suite fast without changing
# behaviour. Production uses the default of 12.
os.environ["BCRYPT_ROUNDS"] = "4"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from appointment_api.db import Base, SessionLocal, engine  # noqa: E402
from appointment_api.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_database():
    """Every test starts from an empty schema."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


# --- helpers ---------------------------------------------------------------

def register(client, email: str, password: str = "password123", role: str = "customer",
             full_name: str = "Test User"):
    response = client.post(
        "/auth/register",
        json={"email": email, "password": password, "full_name": full_name, "role": role},
    )
    assert response.status_code == 201, response.text
    return response.json()


def login(client, email: str, password: str = "password123") -> str:
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()["access_token"]


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def next_weekday(weekday: int = 0, hour: int = 10, weeks_ahead: int = 2) -> datetime:
    """A deterministic naive-UTC datetime comfortably in the future.

    Far enough ahead that the cancellation window never interferes.
    """
    base = datetime.now(UTC).replace(tzinfo=None, hour=hour, minute=0, second=0, microsecond=0)
    days = (weekday - base.weekday()) % 7
    return base + timedelta(days=days, weeks=weeks_ahead)


@pytest.fixture
def provider_setup(client):
    """A provider with a 60-minute service and Monday 09:00-17:00 availability."""
    register(client, "provider@example.com", role="provider", full_name="Pat Provider")
    token = login(client, "provider@example.com")

    service = client.post(
        "/services",
        json={"name": "Consultation", "duration_minutes": 60, "price_cents": 5000},
        headers=auth_header(token),
    )
    assert service.status_code == 201, service.text

    slot = next_weekday(weekday=0, hour=10)
    rule = client.post(
        "/availability",
        json={"weekday": 0, "start_time": "09:00:00", "end_time": "17:00:00"},
        headers=auth_header(token),
    )
    assert rule.status_code == 201, rule.text

    return {"token": token, "service": service.json(), "slot": slot}


@pytest.fixture
def customer_token(client):
    register(client, "customer@example.com", full_name="Casey Customer")
    return login(client, "customer@example.com")
