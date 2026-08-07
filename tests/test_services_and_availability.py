"""Service catalogue, availability rules, and role enforcement."""

from conftest import auth_header, login, register


def test_customer_cannot_create_a_service(client, customer_token):
    response = client.post(
        "/services",
        json={"name": "Not allowed", "duration_minutes": 30},
        headers=auth_header(customer_token),
    )
    assert response.status_code == 403


def test_provider_creates_and_updates_service(client):
    register(client, "p2@example.com", role="provider", full_name="Provider Two")
    token = login(client, "p2@example.com")

    created = client.post(
        "/services",
        json={"name": "Haircut", "duration_minutes": 45, "price_cents": 3000},
        headers=auth_header(token),
    )
    assert created.status_code == 201
    service_id = created.json()["id"]

    updated = client.patch(
        f"/services/{service_id}", json={"price_cents": 3500}, headers=auth_header(token)
    )
    assert updated.status_code == 200
    assert updated.json()["price_cents"] == 3500
    assert updated.json()["name"] == "Haircut"  # untouched fields survive


def test_provider_cannot_edit_another_providers_service(client, provider_setup):
    register(client, "p3@example.com", role="provider", full_name="Provider Three")
    other = login(client, "p3@example.com")

    response = client.patch(
        f"/services/{provider_setup['service']['id']}",
        json={"price_cents": 1},
        headers=auth_header(other),
    )
    assert response.status_code == 403


def test_zero_duration_service_rejected(client):
    register(client, "p4@example.com", role="provider", full_name="Provider Four")
    token = login(client, "p4@example.com")
    response = client.post(
        "/services",
        json={"name": "Instant", "duration_minutes": 0},
        headers=auth_header(token),
    )
    assert response.status_code == 422


def test_unknown_service_is_404(client):
    assert client.get("/services/999").status_code == 404


def test_availability_end_must_follow_start(client, provider_setup):
    response = client.post(
        "/availability",
        json={"weekday": 2, "start_time": "17:00:00", "end_time": "09:00:00"},
        headers=auth_header(provider_setup["token"]),
    )
    assert response.status_code == 422


def test_invalid_weekday_rejected(client, provider_setup):
    response = client.post(
        "/availability",
        json={"weekday": 7, "start_time": "09:00:00", "end_time": "17:00:00"},
        headers=auth_header(provider_setup["token"]),
    )
    assert response.status_code == 422


def test_duplicate_availability_slot_rejected(client, provider_setup):
    """The provider fixture already registered Monday 09:00."""
    response = client.post(
        "/availability",
        json={"weekday": 0, "start_time": "09:00:00", "end_time": "12:00:00"},
        headers=auth_header(provider_setup["token"]),
    )
    assert response.status_code == 409


def test_list_and_delete_availability(client, provider_setup):
    rules = client.get("/availability/1")
    assert rules.status_code == 200
    assert len(rules.json()) == 1

    rule_id = rules.json()[0]["id"]
    deleted = client.delete(
        f"/availability/{rule_id}", headers=auth_header(provider_setup["token"])
    )
    assert deleted.status_code == 204
    assert client.get("/availability/1").json() == []


def test_customer_cannot_delete_availability(client, provider_setup, customer_token):
    rule_id = client.get("/availability/1").json()[0]["id"]
    response = client.delete(f"/availability/{rule_id}", headers=auth_header(customer_token))
    assert response.status_code == 403
