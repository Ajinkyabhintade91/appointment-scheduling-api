# Appointment Scheduling API

[![CI](https://github.com/Ajinkyabhintade91/appointment-scheduling-api/actions/workflows/ci.yml/badge.svg)](https://github.com/Ajinkyabhintade91/appointment-scheduling-api/actions/workflows/ci.yml)

A REST API for booking appointments against a provider's weekly availability, with conflict
detection that holds under concurrent requests, a cancellation policy, pagination, and a
simulated email queue.

FastAPI · SQLAlchemy 2.0 · PostgreSQL (SQLite for zero-setup local runs) · pytest

```
PostgreSQL: 86 passed        SQLite: 85 passed, 1 skipped (PostgreSQL-only concurrency test)
```

## Why this exists

Most CRUD demos have no rules worth testing. This one is built around business logic that can
actually be wrong:

- A booking must fit entirely inside one of the provider's weekly availability windows.
- It must not overlap another active booking — but **back-to-back bookings are legal**
  (10:00–11:00 and 11:00–12:00 both fit).
- **Two people booking the same slot at the same instant get exactly one booking**, not two.
- Cancelling frees the slot; cancellation is refused inside a configurable notice window.
- All times are UTC. Clients may send any timezone; responses always end in `Z`.

## Running it

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[test]"        # Windows; use .venv/bin on macOS/Linux

# Local development only: allows the built-in development JWT secret
ENVIRONMENT=development .venv/Scripts/python -m uvicorn appointment_api.main:app --reload --app-dir src
```

Interactive docs at `http://127.0.0.1:8000/docs`.

For anything other than your own machine, copy `.env.example` to `.env` and set a real
`JWT_SECRET`. **With `ENVIRONMENT=production` (the default) the app refuses to start** if the secret
is shorter than 32 bytes, is the built-in default, or is the `.env.example` placeholder.

### Tests

```bash
.venv/Scripts/python -m pytest -q                       # SQLite

# Against PostgreSQL (runs the concurrency test too):
docker run -d --rm --name appt-pg -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=test -p 55432:5432 postgres:16-alpine
TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:55432/test .venv/Scripts/python -m pytest -q
```

CI runs lint (ruff, including bandit security rules), a dependency vulnerability audit
(pip-audit), and the full suite on both SQLite and PostgreSQL for every push and pull request.

## Configuration

| Variable | Default | Notes |
|---|---|---|
| `ENVIRONMENT` | `production` | `production` enforces a safe JWT secret at startup; `development` allows the built-in one |
| `DATABASE_URL` | `sqlite:///./appointments.db` | e.g. `postgresql+psycopg://user:pass@host:5432/appointments` |
| `JWT_SECRET` | development placeholder | ≥32 bytes (RFC 7518 §3.2); known public values are refused |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | |
| `CANCELLATION_WINDOW_MINUTES` | `60` | Minimum notice required to cancel |
| `MAX_PAGE_SIZE` | `100` | Oversized `limit` values are clamped, not rejected |
| `BCRYPT_ROUNDS` | `12` | Validated to bcrypt's legal range 4–31; tests use 4 |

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

**Scheduling logic is separated from HTTP.** `scheduling.py` imports no FastAPI, so the rules are
unit-tested directly rather than only through the API.

**Half-open intervals `[start, end)`.** This is what makes back-to-back bookings work; a closed
interval would report a false conflict at the touching boundary.

**Bookings are serialized per provider.** The conflict check and the insert are two steps; without
coordination, simultaneous requests can all pass the check. The booking endpoint takes a row lock on
the provider (`SELECT … FOR UPDATE`) so requests for the same provider queue up. A dedicated test
fires 8 simultaneous requests at one slot and requires exactly one success; with the lock removed,
all 8 succeed.

**Naive UTC in the database, explicit UTC on the wire.** SQLite has no timezone type, so storage is
naive UTC; responses attach the zone so clients can't misread times as local.

**Emails are case-insensitive.** Addresses are lowercased on registration and login, so
`Ana@x.com` and `ana@x.com` are one account.

**404 instead of 403 for other people's appointments**, so ids can't be probed for existence.
**One login error for both failure modes**, so the endpoint can't enumerate registered users.
**Overlong passwords are rejected, not truncated** past bcrypt's 72-byte limit.
**Scheduling failures return 409** — the request is valid; it conflicts with the calendar's state.

**Emails are rows, not sends.** `email_jobs` records what would be delivered and a background task
marks it sent. Swapping in a real transport means replacing one function.

## Review history

A pre-publication review (November 2026) found and fixed these defects, each now covered by a
regression test in `tests/test_review_fixes.py` or `tests/test_concurrency.py` that failed before
its fix:

| Defect | Fix |
|---|---|
| The startup secret check existed but **was never called** | Wired into application startup; refuses to run in production with a weak or known secret |
| Simultaneous bookings for one slot **all succeeded** (proven on PostgreSQL: 8 of 8) | Per-provider row lock; exactly one now succeeds |
| `A@x.com` and `a@x.com` created **two accounts** | Emails normalized to lowercase |
| Updating a service field to `null` caused a **500** | Explicit nulls rejected with 422 |
| Concurrent duplicate registration could cause a **500** | Database constraint violation mapped to 409 |
| Response times had **no timezone** | Always returned as UTC with `Z` |
| A provider could **book their own service** | Rejected with 409 |
| An invalid `BCRYPT_ROUNDS` was accepted, then **crashed the first login** | Validated at startup |
| `pyjwt` 2.13 and two transitive packages had **published security advisories** | Upgraded; minimum safe versions pinned |

## Known limitations

- **No Alembic.** Tables are created at startup; a real deployment needs migrations.
- **The concurrency guarantee is PostgreSQL-only.** SQLite ignores row locks — another reason
  PostgreSQL is the production target.
- **Anyone can register as a provider.** Fine for a demo; a real system would verify providers.
- **No login rate limiting.**
- **Availability windows don't merge:** a booking spanning two adjacent windows (09–12 and 12–17)
  is rejected. No timezones or holidays in availability rules.
- **Email delivery is simulated.** Nothing is sent.

## Development note

Built with AI coding assistance (Claude Code). The design decisions, test strategy, the review
above, and the documented trade-offs are what this project is meant to demonstrate: AI-generated
code treated as a draft to be verified, not a finished answer.
