"""Application entrypoint."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .config import DEV_JWT_SECRET, assert_production_ready, settings
from .db import Base, engine
from .routers import appointments, auth, availability, services

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Refuse to serve with a known or weak signing key. Runs before anything
    # else so a misconfigured deployment fails at startup, not after it has
    # issued forgeable tokens.
    if settings.environment == "production":
        assert_production_ready(settings)
    elif settings.jwt_secret == DEV_JWT_SECRET:
        logger.warning("Running with the built-in development JWT secret (ENVIRONMENT=development)")

    # Fine for a single-service project. A real deployment would use Alembic
    # so schema changes are reviewable and reversible.
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    lifespan=lifespan,
    title="Appointment Scheduling API",
    version="0.1.0",
    description=(
        "Users, services, weekly availability, bookings with conflict detection, "
        "and a cancellation policy. All times are UTC."
    ),
)

app.include_router(auth.router)
app.include_router(services.router)
app.include_router(availability.router)
app.include_router(appointments.router)


@app.get("/healthz", tags=["meta"])
def healthz() -> dict[str, str]:
    return {"status": "ok"}
