"""Cancellation policy and appointment visibility."""

from datetime import timedelta

import pytest
from conftest import auth_header, login, register

from appointment_api.models import Appointment, AppointmentStatus
from appointment_api.scheduling import (
    AlreadyCancelledError,
    CancellationWindowError,
    utcnow,
    validate_cancellation,
)


def book(client, token, service_id, start_at):
    return client.post(
        "/appointments",
        json={"service_id": service_id, "start_at": start_at.isoformat()},
        headers=auth_header(token),
    )


def test_customer_can_cancel(client, provider_setup, customer_token):
    booked = book(client, customer_token, provider_setup["service"]["id"], provider_setup["slot"])
    appointment_id = booked.json()["id"]

    response = client.post(
        f"/appointments/{appointment_id}/cancel",
        json={"reason": "conflict came up"},
        headers=auth_header(customer_token),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert response.json()["cancellation_reason"] == "conflict came up"


def test_provider_can_cancel(client, provider_setup, customer_token):
    booked = book(client, customer_token, provider_setup["service"]["id"], provider_setup["slot"])
    response = client.post(
        f"/appointments/{booked.json()['id']}/cancel",
        json={"reason": "provider unavailable"},
        headers=auth_header(provider_setup["token"]),
    )
    assert response.status_code == 200


def test_cancelling_twice_rejected(client, provider_setup, customer_token):
    booked = book(client, customer_token, provider_setup["service"]["id"], provider_setup["slot"])
    appointment_id = booked.json()["id"]

    first = client.post(
        f"/appointments/{appointment_id}/cancel", json={}, headers=auth_header(customer_token)
    )
    assert first.status_code == 200

    second = client.post(
        f"/appointments/{appointment_id}/cancel", json={}, headers=auth_header(customer_token)
    )
    assert second.status_code == 409
    assert "already cancelled" in second.json()["detail"]


def test_unrelated_user_cannot_cancel_or_see(client, provider_setup, customer_token):
    """A stranger gets 404, not 403 — a 403 would confirm the id exists."""
    booked = book(client, customer_token, provider_setup["service"]["id"], provider_setup["slot"])
    appointment_id = booked.json()["id"]

    register(client, "stranger@example.com", full_name="Stranger")
    stranger = login(client, "stranger@example.com")

    assert client.get(
        f"/appointments/{appointment_id}", headers=auth_header(stranger)
    ).status_code == 404
    assert client.post(
        f"/appointments/{appointment_id}/cancel", json={}, headers=auth_header(stranger)
    ).status_code == 404


def test_cancel_unknown_appointment_is_404(client, customer_token):
    assert client.post(
        "/appointments/4242/cancel", json={}, headers=auth_header(customer_token)
    ).status_code == 404


def test_cancellation_inside_window_rejected_via_api(client, provider_setup, customer_token, db):
    """Move a booking to 10 minutes away; the 60-minute window must refuse it."""
    booked = book(client, customer_token, provider_setup["service"]["id"], provider_setup["slot"])
    appointment_id = booked.json()["id"]

    appointment = db.get(Appointment, appointment_id)
    appointment.start_at = utcnow() + timedelta(minutes=10)
    appointment.end_at = appointment.start_at + timedelta(minutes=60)
    db.commit()

    response = client.post(
        f"/appointments/{appointment_id}/cancel", json={}, headers=auth_header(customer_token)
    )
    assert response.status_code == 409
    assert "at least 60 minutes in advance" in response.json()["detail"]


# --- unit-level policy checks ----------------------------------------------

def test_validate_cancellation_allows_comfortable_notice():
    appointment = Appointment(
        start_at=utcnow() + timedelta(hours=5), status=AppointmentStatus.booked
    )
    validate_cancellation(appointment, window_minutes=60)


def test_validate_cancellation_rejects_inside_window():
    appointment = Appointment(
        start_at=utcnow() + timedelta(minutes=30), status=AppointmentStatus.booked
    )
    with pytest.raises(CancellationWindowError):
        validate_cancellation(appointment, window_minutes=60)


def test_validate_cancellation_rejects_already_cancelled():
    appointment = Appointment(
        start_at=utcnow() + timedelta(days=2), status=AppointmentStatus.cancelled
    )
    with pytest.raises(AlreadyCancelledError):
        validate_cancellation(appointment, window_minutes=60)


def test_boundary_exactly_at_window_is_allowed():
    """Exactly 60 minutes out is fine: the rule is 'at least 60', inclusive.

    `now` is passed explicitly so the assertion does not depend on how much
    time elapses between two clock reads.
    """
    now = utcnow()
    appointment = Appointment(
        start_at=now + timedelta(minutes=60), status=AppointmentStatus.booked
    )
    validate_cancellation(appointment, window_minutes=60, now=now)


def test_boundary_one_second_inside_window_is_rejected():
    now = utcnow()
    appointment = Appointment(
        start_at=now + timedelta(minutes=60) - timedelta(seconds=1),
        status=AppointmentStatus.booked,
    )
    with pytest.raises(CancellationWindowError):
        validate_cancellation(appointment, window_minutes=60, now=now)
