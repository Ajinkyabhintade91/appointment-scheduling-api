"""Scheduling rules.

Deliberately free of FastAPI and HTTP concerns so the rules can be unit-tested
directly. Every function here works in naive UTC (see `models.py`).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Appointment, AppointmentStatus, AvailabilityRule


class SchedulingError(Exception):
    """A booking or cancellation that violates a business rule."""


class PastBookingError(SchedulingError):
    pass


class OutsideAvailabilityError(SchedulingError):
    pass


class ConflictError(SchedulingError):
    pass


class CancellationWindowError(SchedulingError):
    pass


class AlreadyCancelledError(SchedulingError):
    pass


def utcnow() -> datetime:
    """Naive UTC 'now', matching how datetimes are stored."""
    return datetime.now(UTC).replace(tzinfo=None)


def to_naive_utc(value: datetime) -> datetime:
    """Normalize an incoming datetime to naive UTC.

    Aware values are converted; naive values are assumed to already be UTC.
    """
    if value.tzinfo is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


def compute_end(start_at: datetime, duration_minutes: int) -> datetime:
    return start_at + timedelta(minutes=duration_minutes)


def overlaps(start_a: datetime, end_a: datetime, start_b: datetime, end_b: datetime) -> bool:
    """Half-open interval overlap: [start, end).

    Back-to-back bookings do not overlap — an appointment ending at 10:00 and
    one starting at 10:00 are both valid.
    """
    return start_a < end_b and start_b < end_a


def is_within_availability(
    db: Session, provider_id: int, start_at: datetime, end_at: datetime
) -> bool:
    """True if the whole interval fits inside one availability rule.

    An interval spanning midnight cannot fit a single weekday rule and is
    therefore rejected.
    """
    if start_at.date() != end_at.date():
        return False

    rules = db.scalars(
        select(AvailabilityRule).where(
            AvailabilityRule.provider_id == provider_id,
            AvailabilityRule.weekday == start_at.weekday(),
        )
    ).all()

    return any(
        rule.start_time <= start_at.time() and end_at.time() <= rule.end_time for rule in rules
    )


def find_conflict(
    db: Session,
    provider_id: int,
    start_at: datetime,
    end_at: datetime,
    exclude_appointment_id: int | None = None,
) -> Appointment | None:
    """Return an existing active appointment overlapping this interval, if any.

    Cancelled appointments free their slot and are ignored.
    """
    stmt = select(Appointment).where(
        Appointment.provider_id == provider_id,
        Appointment.status != AppointmentStatus.cancelled,
        Appointment.start_at < end_at,
        Appointment.end_at > start_at,
    )
    if exclude_appointment_id is not None:
        stmt = stmt.where(Appointment.id != exclude_appointment_id)
    return db.scalars(stmt).first()


def validate_booking(
    db: Session,
    provider_id: int,
    start_at: datetime,
    duration_minutes: int,
    now: datetime | None = None,
    exclude_appointment_id: int | None = None,
) -> datetime:
    """Run every booking rule. Returns the computed end time, or raises.

    Order matters: the cheapest and most obvious failure is reported first so
    the caller gets the most actionable message.
    """
    now = now or utcnow()
    end_at = compute_end(start_at, duration_minutes)

    if start_at < now:
        raise PastBookingError("cannot book an appointment in the past")

    if not is_within_availability(db, provider_id, start_at, end_at):
        raise OutsideAvailabilityError(
            "requested time falls outside the provider's availability"
        )

    conflict = find_conflict(db, provider_id, start_at, end_at, exclude_appointment_id)
    if conflict is not None:
        raise ConflictError(
            f"provider already has an appointment from {conflict.start_at} to {conflict.end_at}"
        )

    return end_at


def validate_cancellation(
    appointment: Appointment, window_minutes: int, now: datetime | None = None
) -> None:
    """Raise if this appointment may not be cancelled right now."""
    now = now or utcnow()

    if appointment.status == AppointmentStatus.cancelled:
        raise AlreadyCancelledError("appointment is already cancelled")

    if appointment.start_at - now < timedelta(minutes=window_minutes):
        raise CancellationWindowError(
            f"appointments must be cancelled at least {window_minutes} minutes in advance"
        )
