# Appointment Scheduling API

A REST API for booking appointments against a provider's weekly availability, with
conflict detection, a cancellation policy, pagination, and a simulated email queue.

Built with FastAPI, SQLAlchemy 2.0, and PostgreSQL (SQLite by default so it runs with
no external services).

```
71 passed in 9.57s
```

## Why this exists

Most CRUD demos have no rules worth testing. This one is built around business logic that
can actually be wrong:

- A booking must fit entirely inside one of the provider's weekly availability windows.
- It must not overlap another active booking — but **back-to-back bookings are legal**
  (10:00–11:00 and 11:00–12:00 both fit).
- Cancelling frees the slot, so it can be rebooked.
- Cancellation is refused inside a configurable notice window.
- All times are UTC; aware datetimes sent by clients are normalized on the way in.

## Running it

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[test]"
.venv/Scripts/python -m uvicorn appointment_api.main:app --reload --app-dir src
```

Interactive documentation at `http://127.0.0.1:8000/docs`.

```bash
.venv/Scripts/python -m pytest -q
```

## Configuration

Copy `.env.example` to `.env` and edit. Every value has a working default except the
JWT secret, which is deliberately hostile in production.

| Variable | Default | Notes |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./appointments.db` | e.g. `postgresql+psycopg://user:pass@localhost:5432/appointments` |
| `JWT_SECRET` | development placeholder | Must be **≥32 bytes**; `assert_production_ready()` rejects the default |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | |
| `CANCELLATION_WINDOW_MINUTES` | `60` | Minimum notice required to cancel |
| `MAX_PAGE_SIZE` | `100` | Oversized `limit` values are clamped, not rejected |
| `BCRYPT_ROUNDS` | `12` | Tests use `4` to keep the suite fast |

## Endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `POST` | `/auth/register` | — | Create a customer or provider account |
| `POST` | `/auth/login` | — | Exchange credentials for a bearer token |
| `GET` | `/auth/me` | bearer | Current user |
| `POST` | `/services` | provider | Create a bookable service |
| `GET` | `/services` | — | Browse services (paginated, filterable) |
| `GET` | `/services/{id}` | — | One service |
| `PATCH` | `/services/{id}` | provider (owner) | Update a service |
| `POST` | `/availability` | provider | Add a weekly availability window |
| `GET` | `/availability/{provider_id}` | — | List a provider's windows |
| `DELETE` | `/availability/{id}` | provider (owner) | Remove a window |
| `POST` | `/appointments` | bearer | Book, subject to every scheduling rule |
| `GET` | `/appointments` | bearer | Own appointments (paginated, filterable) |
| `GET` | `/appointments/{id}` | bearer (party) | One appointment |
| `POST` | `/appointments/{id}/cancel` | bearer (party) | Cancel, subject to the notice window |
| `GET` | `/healthz` | — | Liveness |

## Design decisions

**Scheduling logic is separated from HTTP.** `scheduling.py` imports no FastAPI and takes
no request objects, so the rules are unit-tested directly rather than through the API.

**Half-open intervals `[start, end)`.** This is what makes back-to-back bookings work; a
closed interval would falsely report a conflict at the touching boundary.

**Naive UTC in the database.** SQLite has no timezone type, so storing aware datetimes
would behave differently on SQLite and PostgreSQL. Conversion happens once at the API
boundary, in `to_naive_utc`.

**404 instead of 403 for other people's appointments.** A 403 confirms the record exists,
which leaks information to anyone enumerating ids.

**Login gives one error for both failure modes.** "Incorrect email or password" for both
an unknown address and a wrong password, so the endpoint cannot enumerate registered users.

**Overlong passwords are rejected, not truncated.** bcrypt ignores bytes past 72; silently
truncating would make two different long passwords interchangeable.

**Scheduling failures return 409, not 422.** The request is well-formed; it conflicts with
the current state of the calendar.

**Pagination clamps rather than rejects.** An oversized `limit` returns the maximum instead
of a 422 — friendlier, and still bounds the query.

**Emails are rows, not sends.** `email_jobs` records what would be delivered and a
background task marks it sent. The delivery boundary stays visible and assertable; swapping
in a real transport means replacing one function.

## Test coverage

71 tests across six files:

| File | Covers |
|---|---|
| `test_auth.py` | Registration, login, token forgery, expiry, deleted-user tokens, password hashing |
| `test_booking.py` | Availability windows, past dates, overlaps, back-to-back, timezone normalization |
| `test_cancellation.py` | Notice window and its boundary, double cancellation, visibility |
| `test_scheduling_unit.py` | Interval arithmetic and UTC conversion, no HTTP or database |
| `test_services_and_availability.py` | Role enforcement, ownership, validation |
| `test_pagination_and_jobs.py` | Page slicing, clamping, filters, email queue side effects |

## Known limitations

- **No Alembic.** Tables are created at startup. A real deployment needs migrations.
- **Conflict detection is not concurrency-safe.** Two simultaneous requests for the same
  slot could both pass validation. Correct fix: a database-level exclusion constraint
  (PostgreSQL `EXCLUDE USING gist`), which is why PostgreSQL is the intended target.
- **No rate limiting** on login.
- **Availability rules do not handle timezones or holidays** — they are plain weekly UTC windows.
- **Email delivery is simulated.** Nothing is sent.

## Development note

Built with AI coding assistance. The design decisions above, the test strategy, and the
trade-offs documented here were the deliberate part; they are what the project is meant to
demonstrate.
