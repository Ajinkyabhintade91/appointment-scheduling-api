"""Booking, listing, and cancelling appointments."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from sqlalchemy import func, select

from ..config import settings
from ..deps import CurrentUser, DbSession, PageParams
from ..jobs import booking_confirmation, cancellation_notice, process_email_job
from ..models import Appointment, AppointmentStatus, Service, User
from ..scheduling import (
    SchedulingError,
    to_naive_utc,
    utcnow,
    validate_booking,
    validate_cancellation,
)
from ..schemas import AppointmentCancel, AppointmentCreate, AppointmentOut, Page

router = APIRouter(prefix="/appointments", tags=["appointments"])


@router.post("", response_model=AppointmentOut, status_code=status.HTTP_201_CREATED)
def book(
    payload: AppointmentCreate,
    user: CurrentUser,
    db: DbSession,
    background: BackgroundTasks,
) -> Appointment:
    service = db.get(Service, payload.service_id)
    if service is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="service not found")
    if not service.is_active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="service is not bookable"
        )
    if service.provider_id == user.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="you cannot book your own service"
        )

    # Serialize bookings per provider. Without this, two simultaneous requests
    # for the same slot can both pass the conflict check and both insert.
    # On PostgreSQL this takes a row lock on the provider until commit; SQLite
    # ignores FOR UPDATE, which is one reason PostgreSQL is the production target.
    db.execute(select(User.id).where(User.id == service.provider_id).with_for_update())

    start_at = to_naive_utc(payload.start_at)

    try:
        end_at = validate_booking(
            db,
            provider_id=service.provider_id,
            start_at=start_at,
            duration_minutes=service.duration_minutes,
        )
    except SchedulingError as exc:
        # Every scheduling rule failure is a conflict with the current state
        # of the calendar rather than a malformed request.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    appointment = Appointment(
        service_id=service.id,
        provider_id=service.provider_id,
        customer_id=user.id,
        start_at=start_at,
        end_at=end_at,
        notes=payload.notes,
        status=AppointmentStatus.booked,
    )
    db.add(appointment)
    db.flush()

    job = booking_confirmation(db, appointment, user)
    db.commit()
    db.refresh(appointment)

    background.add_task(process_email_job, job.id)
    return appointment


@router.get("", response_model=Page[AppointmentOut])
def list_appointments(
    user: CurrentUser,
    db: DbSession,
    page: PageParams,
    status_filter: AppointmentStatus | None = None,
) -> Page[AppointmentOut]:
    """Appointments visible to the caller: their own, as customer or provider."""
    filters = [
        (Appointment.customer_id == user.id) | (Appointment.provider_id == user.id)
    ]
    if status_filter is not None:
        filters.append(Appointment.status == status_filter)

    total = db.scalar(select(func.count()).select_from(Appointment).where(*filters)) or 0
    rows = db.scalars(
        select(Appointment)
        .where(*filters)
        .order_by(Appointment.start_at)
        .limit(page.limit)
        .offset(page.offset)
    ).all()

    return Page[AppointmentOut](
        items=[AppointmentOut.model_validate(r) for r in rows],
        total=total,
        limit=page.limit,
        offset=page.offset,
    )


@router.get("/{appointment_id}", response_model=AppointmentOut)
def get_appointment(appointment_id: int, user: CurrentUser, db: DbSession) -> Appointment:
    appointment = _load_visible(appointment_id, user, db)
    return appointment


@router.post("/{appointment_id}/cancel", response_model=AppointmentOut)
def cancel(
    appointment_id: int,
    payload: AppointmentCancel,
    user: CurrentUser,
    db: DbSession,
    background: BackgroundTasks,
) -> Appointment:
    appointment = _load_visible(appointment_id, user, db)

    try:
        validate_cancellation(appointment, settings.cancellation_window_minutes)
    except SchedulingError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    appointment.status = AppointmentStatus.cancelled
    appointment.cancellation_reason = payload.reason
    appointment.cancelled_at = utcnow()

    customer = db.get(User, appointment.customer_id)
    job = cancellation_notice(db, appointment, customer)
    db.commit()
    db.refresh(appointment)

    background.add_task(process_email_job, job.id)
    return appointment


def _load_visible(appointment_id: int, user: User, db: DbSession) -> Appointment:
    """Fetch an appointment the caller is party to.

    Returns 404 rather than 403 for someone else's appointment — a 403 would
    confirm that the id exists.
    """
    appointment = db.get(Appointment, appointment_id)
    if appointment is None or user.id not in (appointment.customer_id, appointment.provider_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="appointment not found"
        )
    return appointment
