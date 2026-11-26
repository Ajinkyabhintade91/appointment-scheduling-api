"""Double-booking under real concurrency.

Fires many simultaneous requests for the same slot from separate threads, each
with its own database connection. Exactly one may succeed.

PostgreSQL only: SQLite ignores SELECT ... FOR UPDATE and serializes writes at
the file level, so it can neither exhibit nor prevent this race faithfully.
"""

import os
import threading
import time

import pytest
from conftest import auth_header, login, register

pytestmark = pytest.mark.skipif(
    not os.environ["DATABASE_URL"].startswith("postgresql"),
    reason="requires PostgreSQL (set TEST_DATABASE_URL)",
)

ATTEMPTS = 8


def test_simultaneous_bookings_for_one_slot_yield_exactly_one(client, provider_setup, monkeypatch):
    from fastapi.testclient import TestClient

    from appointment_api import scheduling
    from appointment_api.main import app

    tokens = []
    for i in range(ATTEMPTS):
        register(client, f"racer{i}@example.com", full_name=f"Racer {i}")
        tokens.append(login(client, f"racer{i}@example.com"))

    # Widen the gap between "check for a conflict" and "insert the booking".
    # Without a lock, every request sees an empty slot during this pause and
    # all of them insert; with the lock, they queue and only the first wins.
    # This makes the race deterministic instead of depending on luck.
    original = scheduling.find_conflict

    def slow_find_conflict(*args, **kwargs):
        result = original(*args, **kwargs)
        time.sleep(0.3)
        return result

    monkeypatch.setattr(scheduling, "find_conflict", slow_find_conflict)

    payload = {
        "service_id": provider_setup["service"]["id"],
        "start_at": provider_setup["slot"].isoformat(),
    }
    barrier = threading.Barrier(ATTEMPTS)
    statuses: list[int] = []
    lock = threading.Lock()

    def attempt(token: str) -> None:
        # A client per thread: one shared TestClient funnels requests through a
        # single event-loop portal, which quietly serializes them and hides the race.
        own_client = TestClient(app)
        barrier.wait()  # release every thread at the same instant
        r = own_client.post("/appointments", json=payload, headers=auth_header(token))
        with lock:
            statuses.append(r.status_code)

    threads = [threading.Thread(target=attempt, args=(t,)) for t in tokens]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(statuses).count(201) == 1, f"expected one booking, got {sorted(statuses)}"
    assert statuses.count(409) == ATTEMPTS - 1
