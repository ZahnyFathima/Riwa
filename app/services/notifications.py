"""Notifications outbox. Nothing is really sent: a dev worker logs each item and marks it sent.

In-app items are shown at GET /me/notifications."""

import logging
import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import GuardianConsent, NotificationOutbox, StudentProfile
from app.services.audit import _jsonable
from app.services.common import now_utc

log = logging.getLogger("rawi.outbox")

# Payload keys holding one-time secrets (e.g. the consent link). After the worker "sends"
# an item, these are scrubbed so the secret doesn't sit in the database.
SECRET_KEYS = ("link",)


def enqueue(
    db: Session,
    template_key: str,
    payload: dict[str, Any] | None = None,
    *,
    user_id: uuid.UUID | None = None,
    recipient: str | None = None,
    channel: str = "in_app",
) -> NotificationOutbox:
    if user_id is None and recipient is None:
        raise ValueError("notification needs a user_id or recipient")
    item = NotificationOutbox(
        user_id=user_id,
        recipient=recipient,
        channel=channel,
        template_key=template_key,
        payload=_jsonable(payload or {}),
        # In-app notifications are "delivered" by being stored.
        status="sent" if channel == "in_app" else "pending",
        sent_at=now_utc() if channel == "in_app" else None,
    )
    db.add(item)
    return item


def notify_user(db: Session, user_id: uuid.UUID, template_key: str, **payload: Any) -> None:
    enqueue(db, template_key, payload, user_id=user_id, channel="in_app")


def notify_guardian(db: Session, student: StudentProfile, template_key: str, **payload: Any) -> None:
    """Rule 7: tell the guardian of a minor (via the latest approved consent's contacts)."""
    consent = db.scalars(
        select(GuardianConsent)
        .where(GuardianConsent.student_id == student.id, GuardianConsent.status == "approved")
        .order_by(GuardianConsent.decided_at.desc())
    ).first()
    if consent is None:
        return
    payload = {"student_first_name": first_name(student.full_name), **payload}
    if consent.guardian_phone:
        enqueue(db, template_key, payload, recipient=consent.guardian_phone, channel="sms")
    if consent.guardian_email:
        enqueue(db, template_key, payload, recipient=consent.guardian_email, channel="email")


def first_name(full_name: str) -> str:
    return (full_name or "").strip().split(" ")[0]


def process_outbox(db: Session, batch: int = 50) -> int:
    """Dev worker: log pending items, mark them sent, scrub one-time secrets. Returns count."""
    items = list(
        db.scalars(
            select(NotificationOutbox)
            .where(NotificationOutbox.status == "pending")
            .order_by(NotificationOutbox.created_at)
            .limit(batch)
            .with_for_update(skip_locked=True)
        ).all()
    )
    for item in items:
        log.info(
            "[outbox] %s -> %s via %s: %s",
            item.template_key,
            item.recipient or item.user_id,
            item.channel,
            item.payload,
        )
        scrubbed = dict(item.payload or {})
        for key in SECRET_KEYS:
            if key in scrubbed:
                scrubbed[key] = "[sent]"
        db.execute(
            update(NotificationOutbox)
            .where(NotificationOutbox.id == item.id)
            .values(status="sent", sent_at=now_utc(), payload=scrubbed)
        )
    db.commit()
    return len(items)
