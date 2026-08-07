"""Simulated email delivery.

Nothing is actually sent. Notifications are written to `email_jobs` and marked
sent by a background task, which keeps the delivery boundary explicit and
assertable in tests. Swapping in a real transport means replacing `_deliver`.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from .db import SessionLocal
from .models import Appointment, EmailJob, EmailJobStatus, User
from .scheduling import utcnow


def enqueue_email(
    db: Session, to_email: str, subject: str, body: str, appointment_id: int | None = None
) -> EmailJob:
    job = EmailJob(
        to_email=to_email,
        subject=subject,
        body=body,
        appointment_id=appointment_id,
        status=EmailJobStatus.queued,
    )
    db.add(job)
    db.flush()
    return job


def _deliver(job: EmailJob) -> None:
    """Where a real mail transport would go."""
    return None


def process_email_job(job_id: int) -> None:
    """Background task: deliver one queued job and record the outcome.

    Opens its own session — the request's session is closed by the time
    FastAPI runs background tasks.
    """
    db = SessionLocal()
    try:
        job = db.get(EmailJob, job_id)
        if job is None or job.status is not EmailJobStatus.queued:
            return
        try:
            _deliver(job)
        except Exception:
            job.status = EmailJobStatus.failed
        else:
            job.status = EmailJobStatus.sent
            job.sent_at = utcnow()
        db.commit()
    finally:
        db.close()


def booking_confirmation(db: Session, appointment: Appointment, customer: User) -> EmailJob:
    return enqueue_email(
        db,
        to_email=customer.email,
        subject="Your appointment is confirmed",
        body=(
            f"Hi {customer.full_name}, your appointment is booked for "
            f"{appointment.start_at:%Y-%m-%d %H:%M} UTC."
        ),
        appointment_id=appointment.id,
    )


def cancellation_notice(db: Session, appointment: Appointment, customer: User) -> EmailJob:
    return enqueue_email(
        db,
        to_email=customer.email,
        subject="Your appointment was cancelled",
        body=(
            f"Hi {customer.full_name}, your appointment on "
            f"{appointment.start_at:%Y-%m-%d %H:%M} UTC has been cancelled."
        ),
        appointment_id=appointment.id,
    )
