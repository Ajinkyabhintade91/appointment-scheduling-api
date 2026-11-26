"""Booking rules: availability, conflicts, and past-dating."""

from datetime import timedelta

from conftest import auth_header, login, next_weekday, register


def book(client, token, service_id, start_at, notes=None):
    return client.post(
        "/appointments",
        json={"service_id": service_id, "start_at": start_at.isoformat(), "notes": notes},
        headers=auth_header(token),
    )


def test_book_within_availability(client, provider_setup, customer_token):
    slot = provider_setup["slot"]
    response = book(client, customer_token, provider_setup["service"]["id"], slot)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "booked"
    # A 60-minute service ends an hour after it starts, reported in UTC.
    assert body["end_at"] == (slot + timedelta(minutes=60)).isoformat() + "Z"


def test_booking_in_the_past_rejected(client, provider_setup, customer_token):
    past = provider_setup["slot"] - timedelta(weeks=8)
    response = book(client, customer_token, provider_setup["service"]["id"], past)
    assert response.status_code == 409
    assert "past" in response.json()["detail"]


def test_booking_outside_availability_rejected(client, provider_setup, customer_token):
    """Provider works Monday 09:00-17:00; 20:00 is outside it."""
    evening = provider_setup["slot"].replace(hour=20)
    response = book(client, customer_token, provider_setup["service"]["id"], evening)
    assert response.status_code == 409
    assert "availability" in response.json()["detail"]


def test_booking_on_unavailable_weekday_rejected(client, provider_setup, customer_token):
    """Only Monday has a rule; Tuesday must be refused."""
    tuesday = provider_setup["slot"] + timedelta(days=1)
    response = book(client, customer_token, provider_setup["service"]["id"], tuesday)
    assert response.status_code == 409
    assert "availability" in response.json()["detail"]


def test_booking_running_past_closing_time_rejected(client, provider_setup, customer_token):
    """A 60-minute service starting at 16:30 would end at 17:30, past 17:00."""
    late = provider_setup["slot"].replace(hour=16, minute=30)
    response = book(client, customer_token, provider_setup["service"]["id"], late)
    assert response.status_code == 409
    assert "availability" in response.json()["detail"]


def test_overlapping_booking_rejected(client, provider_setup, customer_token):
    slot = provider_setup["slot"]
    service_id = provider_setup["service"]["id"]
    assert book(client, customer_token, service_id, slot).status_code == 201

    overlapping = book(client, customer_token, service_id, slot + timedelta(minutes=30))
    assert overlapping.status_code == 409
    assert "already has an appointment" in overlapping.json()["detail"]


def test_identical_double_booking_rejected(client, provider_setup, customer_token):
    slot = provider_setup["slot"]
    service_id = provider_setup["service"]["id"]
    assert book(client, customer_token, service_id, slot).status_code == 201
    assert book(client, customer_token, service_id, slot).status_code == 409


def test_conflict_applies_across_different_customers(client, provider_setup, customer_token):
    """The provider's calendar is shared; a second customer cannot take the slot."""
    slot = provider_setup["slot"]
    service_id = provider_setup["service"]["id"]
    assert book(client, customer_token, service_id, slot).status_code == 201

    register(client, "second@example.com", full_name="Second Customer")
    other = login(client, "second@example.com")
    assert book(client, other, service_id, slot).status_code == 409


def test_back_to_back_bookings_allowed(client, provider_setup, customer_token):
    """10:00-11:00 and 11:00-12:00 must both succeed."""
    slot = provider_setup["slot"]
    service_id = provider_setup["service"]["id"]
    assert book(client, customer_token, service_id, slot).status_code == 201
    assert book(client, customer_token, service_id, slot + timedelta(hours=1)).status_code == 201


def test_cancelled_appointment_frees_the_slot(client, provider_setup, customer_token):
    slot = provider_setup["slot"]
    service_id = provider_setup["service"]["id"]

    first = book(client, customer_token, service_id, slot)
    assert first.status_code == 201

    cancelled = client.post(
        f"/appointments/{first.json()['id']}/cancel",
        json={"reason": "changed my mind"},
        headers=auth_header(customer_token),
    )
    assert cancelled.status_code == 200

    assert book(client, customer_token, service_id, slot).status_code == 201


def test_booking_unknown_service_is_404(client, customer_token):
    response = book(client, customer_token, 9999, next_weekday())
    assert response.status_code == 404


def test_inactive_service_not_bookable(client, provider_setup, customer_token):
    service_id = provider_setup["service"]["id"]
    deactivated = client.patch(
        f"/services/{service_id}",
        json={"is_active": False},
        headers=auth_header(provider_setup["token"]),
    )
    assert deactivated.status_code == 200

    response = book(client, customer_token, service_id, provider_setup["slot"])
    assert response.status_code == 409
    assert "not bookable" in response.json()["detail"]


def test_booking_requires_authentication(client, provider_setup):
    response = client.post(
        "/appointments",
        json={
            "service_id": provider_setup["service"]["id"],
            "start_at": provider_setup["slot"].isoformat(),
        },
    )
    assert response.status_code == 401


def test_timezone_aware_start_is_normalized_to_utc(client, provider_setup, customer_token):
    """13:00-04:00 is 17:00 UTC, which is outside the 09:00-17:00 UTC window."""
    slot = provider_setup["slot"].replace(hour=13)
    aware = slot.isoformat() + "-04:00"

    response = client.post(
        "/appointments",
        json={"service_id": provider_setup["service"]["id"], "start_at": aware},
        headers=auth_header(customer_token),
    )
    assert response.status_code == 409
    assert "availability" in response.json()["detail"]
