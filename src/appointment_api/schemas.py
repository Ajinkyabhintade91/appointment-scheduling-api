"""Request and response models."""

from __future__ import annotations

from datetime import UTC, datetime, time
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from .models import AppointmentStatus, Role

T = TypeVar("T")


class _NormalizedEmail(BaseModel):
    """Mixin: addresses are compared case-insensitively in practice, so store
    them lowercased - otherwise 'A@x.com' and 'a@x.com' become two accounts."""

    @field_validator("email", mode="before", check_fields=False)
    @classmethod
    def normalize_email(cls, v):
        return v.strip().lower() if isinstance(v, str) else v


class Page(BaseModel, Generic[T]):
    """Envelope for paginated list responses."""

    items: list[T]
    total: int
    limit: int
    offset: int


# --- users / auth -----------------------------------------------------------

class UserCreate(_NormalizedEmail):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)
    full_name: str = Field(min_length=1, max_length=255)
    role: Role = Role.customer


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str
    role: Role


class LoginRequest(_NormalizedEmail):
    email: EmailStr
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105 - OAuth token type, not a secret


# --- services ---------------------------------------------------------------

class ServiceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    duration_minutes: int = Field(gt=0, le=24 * 60)
    price_cents: int = Field(default=0, ge=0)


class ServiceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    duration_minutes: int | None = Field(default=None, gt=0, le=24 * 60)
    price_cents: int | None = Field(default=None, ge=0)
    is_active: bool | None = None

    @field_validator("name", "duration_minutes", "price_cents", "is_active")
    @classmethod
    def reject_explicit_null(cls, v):
        # Omitting a field leaves it unchanged; sending null would try to write
        # NULL into a NOT NULL column. Validators don't run for omitted fields,
        # so this only fires on an explicit null.
        if v is None:
            raise ValueError("may be omitted, but cannot be set to null")
        return v


class ServiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    provider_id: int
    name: str
    duration_minutes: int
    price_cents: int
    is_active: bool


# --- availability -----------------------------------------------------------

class AvailabilityCreate(BaseModel):
    weekday: int = Field(ge=0, le=6, description="Monday is 0, Sunday is 6")
    start_time: time
    end_time: time

    @field_validator("end_time")
    @classmethod
    def end_after_start(cls, v: time, info):
        start = info.data.get("start_time")
        if start is not None and v <= start:
            raise ValueError("end_time must be after start_time")
        return v


class AvailabilityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    provider_id: int
    weekday: int
    start_time: time
    end_time: time


# --- appointments -----------------------------------------------------------

class AppointmentCreate(BaseModel):
    service_id: int
    start_at: datetime
    notes: str | None = Field(default=None, max_length=1000)


class AppointmentCancel(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


class AppointmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    service_id: int
    provider_id: int
    customer_id: int
    start_at: datetime
    end_at: datetime
    status: AppointmentStatus
    notes: str | None
    cancellation_reason: str | None

    @field_validator("start_at", "end_at")
    @classmethod
    def mark_as_utc(cls, v: datetime) -> datetime:
        # Stored as naive UTC (see models.py). Attaching the zone means the JSON
        # carries a trailing 'Z', so clients cannot misread it as local time.
        return v.replace(tzinfo=UTC) if v.tzinfo is None else v.astimezone(UTC)
