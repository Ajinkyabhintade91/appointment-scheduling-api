"""Pagination behaviour and the simulated email queue."""

from datetime import timedelta

from conftest import auth_header
from sqlalchemy import select

from appointment_api.config import settings
from appointment_api.models import EmailJob, EmailJobStatus


def test_pagination_reports_total_and_slices(client, provider_setup):
    token = provider_setup["token"]
    for i in range(7):
        client.post(
            "/services",
            json={"name": f"Service {i}", "duration_minutes": 30},
            headers=auth_header(token),
        )

    first = client.get("/services?limit=3&offset=0").json()
    assert first["total"] == 8  # 7 here plus the fixture's service
    assert len(first["items"]) == 3
    assert first["limit"] == 3 and first["offset"] == 0

    second = client.get("/services?limit=3&offset=3").json()
    assert len(second["items"]) == 3

    # Pages must not repeat rows.
    assert {i["id"] for i in first["items"]}.isdisjoint({i["id"] for i in second["items"]})

    last = client.get("/services?limit=3&offset=6").json()
    assert len(last["items"]) == 2


def test_limit_is_clamped_to_maximum(client, provider_setup):
    response = client.get(f"/services?limit={settings.max_page_size + 500}")
    assert response.status_code == 200
    assert response.json()["limit"] == settings.max_page_size


def test_negative_pagination_rejected(client):
    assert client.get("/services?limit=0").status_code == 422
    assert client.get("/services?offset=-1").status_code == 422


def test_services_filterable_by_provider(client, provider_setup):
    response = client.get("/services?provider_id=1").json()
    assert response["total"] >= 1
    assert all(item["provider_id"] == 1 for item in response["items"])


def test_appointment_list_only_shows_own(client, provider_setup, customer_token):
    from conftest import login, register

    slot = provider_setup["slot"]
    client.post(
        "/appointments",
        json={"service_id": provider_setup["service"]["id"], "start_at": slot.isoformat()},
        headers=auth_header(customer_token),
    )

    register(client, "outsider@example.com", full_name="Outsider")
    outsider = login(client, "outsider@example.com")

    assert client.get("/appointments", headers=auth_header(outsider)).json()["total"] == 0
    assert client.get("/appointments", headers=auth_header(customer_token)).json()["total"] == 1
    # The provider is party to the same appointment.
    assert client.get(
        "/appointments", headers=auth_header(provider_setup["token"])
    ).json()["total"] == 1


def test_appointments_filterable_by_status(client, provider_setup, customer_token):
    slot = provider_setup["slot"]
    service_id = provider_setup["service"]["id"]

    first = client.post(
        "/appointments",
        json={"service_id": service_id, "start_at": slot.isoformat()},
        headers=auth_header(customer_token),
    )
    client.post(
        "/appointments",
        json={
            "service_id": service_id,
            "start_at": (slot + timedelta(hours=2)).isoformat(),
        },
        headers=auth_header(customer_token),
    )
    client.post(
        f"/appointments/{first.json()['id']}/cancel",
        json={},
        headers=auth_header(customer_token),
    )

    booked = client.get(
        "/appointments?status_filter=booked", headers=auth_header(customer_token)
    ).json()
    cancelled = client.get(
        "/appointments?status_filter=cancelled", headers=auth_header(customer_token)
    ).json()

    assert booked["total"] == 1
    assert cancelled["total"] == 1


def test_booking_enqueues_and_sends_confirmation_email(
    client, provider_setup, customer_token, db
):
    """TestClient runs background tasks before returning, so the job is sent."""
    response = client.post(
        "/appointments",
        json={
            "service_id": provider_setup["service"]["id"],
            "start_at": provider_setup["slot"].isoformat(),
        },
        headers=auth_header(customer_token),
    )
    assert response.status_code == 201

    jobs = db.scalars(select(EmailJob)).all()
    assert len(jobs) == 1
    assert jobs[0].to_email == "customer@example.com"
    assert jobs[0].status is EmailJobStatus.sent
    assert jobs[0].sent_at is not None
    assert jobs[0].appointment_id == response.json()["id"]


def test_cancellation_enqueues_second_email(client, provider_setup, customer_token, db):
    booked = client.post(
        "/appointments",
        json={
            "service_id": provider_setup["service"]["id"],
            "start_at": provider_setup["slot"].isoformat(),
        },
        headers=auth_header(customer_token),
    )
    client.post(
        f"/appointments/{booked.json()['id']}/cancel",
        json={"reason": "no longer needed"},
        headers=auth_header(customer_token),
    )

    subjects = [j.subject for j in db.scalars(select(EmailJob)).all()]
    assert "Your appointment is confirmed" in subjects
    assert "Your appointment was cancelled" in subjects


def test_failed_booking_enqueues_no_email(client, provider_setup, customer_token, db):
    """A rejected booking must not generate a confirmation."""
    evening = provider_setup["slot"].replace(hour=22)
    response = client.post(
        "/appointments",
        json={"service_id": provider_setup["service"]["id"], "start_at": evening.isoformat()},
        headers=auth_header(customer_token),
    )
    assert response.status_code == 409
    assert db.scalars(select(EmailJob)).all() == []
