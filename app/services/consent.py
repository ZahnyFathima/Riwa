"""Guardian consent for students under 18 (brief §4, §6 rule 1, §9).

Guardians don't log in: they get a one-time link /consent/{token} (only its hash is stored).
Revoking consent sends the student back to `pending` and withdraws their open applications."""

import uuid
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth.tokens import new_opaque_token
from app.config import get_settings
from app.errors import ApiError, check_transition, not_found
from app.models import GigApplication, GuardianConsent, StudentProfile, User
from app.services.audit import audit
from app.services.common import is_minor, now_utc, sha256_hex
from app.services.notifications import enqueue, first_name, notify_user

CONSENT_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"approved", "declined", "revoked"},
    "approved": {"revoked"},
}


def latest(db: Session, student_id: uuid.UUID) -> GuardianConsent | None:
    return db.scalars(
        select(GuardianConsent).where(GuardianConsent.student_id == student_id)
        .order_by(GuardianConsent.created_at.desc())
    ).first()


def status_for(db: Session, student: StudentProfile) -> str | None:
    """None for adults; otherwise the latest consent status or 'none'."""
    if not is_minor(student.date_of_birth):
        return None
    c = latest(db, student.id)
    return c.status if c else "none"


def has_approved_consent(db: Session, student: StudentProfile) -> bool:
    c = latest(db, student.id)
    return c is not None and c.status == "approved"


def request_consent(db: Session, user: User, student: StudentProfile, guardian_name: str, relationship: str,
                    guardian_phone: str | None, guardian_email: str | None) -> GuardianConsent:
    if not is_minor(student.date_of_birth):
        raise ApiError(409, "CONSENT_NOT_REQUIRED")
    if not guardian_phone and not guardian_email:
        raise ApiError(422, "GUARDIAN_CONTACT_REQUIRED")
    current = latest(db, student.id)
    if current and current.status == "approved":
        raise ApiError(409, "CONSENT_ALREADY_APPROVED")
    if current and current.status == "pending":
        # Superseded by the new request; its link stops working.
        current.status = "revoked"
        current.token_hash = None
        current.decided_at = now_utc()

    raw = new_opaque_token()
    consent = GuardianConsent(
        student_id=student.id, guardian_name=guardian_name, guardian_phone=guardian_phone,
        guardian_email=guardian_email, relationship=relationship, token_hash=sha256_hex(raw),
        token_expires_at=now_utc() + timedelta(days=get_settings().consent_token_days), status="pending",
    )
    db.add(consent)
    db.flush()
    link = f"{get_settings().app_base_url}/consent/{raw}"
    payload = {"student_first_name": first_name(student.full_name), "guardian_name": guardian_name, "link": link}
    if guardian_phone:
        enqueue(db, "guardian.consent_request", payload, recipient=guardian_phone, channel="sms")
    if guardian_email:
        enqueue(db, "guardian.consent_request", payload, recipient=guardian_email, channel="email")
    audit(db, user.id, "consent.requested", "guardian_consent", consent.id, {"student_id": student.id})
    db.commit()
    return consent


def _by_token(db: Session, raw: str, lock: bool = False) -> GuardianConsent:
    if not raw or len(raw) > 200:
        raise ApiError(404, "CONSENT_LINK_INVALID")
    stmt = select(GuardianConsent).where(GuardianConsent.token_hash == sha256_hex(raw))
    if lock:
        stmt = stmt.with_for_update()
    c = db.scalars(stmt).first()
    if c is None or c.status != "pending" or (c.token_expires_at and c.token_expires_at <= now_utc()):
        raise ApiError(404, "CONSENT_LINK_INVALID")
    return c


def view_by_token(db: Session, raw: str) -> dict:
    c = _by_token(db, raw)
    student = db.get(StudentProfile, c.student_id)
    assert student is not None
    # Only what the guardian needs to decide; no contact details are echoed back.
    return {
        "student_first_name": first_name(student.full_name),
        "institution_name": student.institution_name,
        "guardian_name": c.guardian_name,
        "relationship": c.relationship,
        "status": c.status,
        "expires_at": c.token_expires_at,
    }


def decide(db: Session, raw: str, decision: str) -> GuardianConsent:
    c = _by_token(db, raw, lock=True)
    target = "approved" if decision == "approve" else "declined"
    check_transition(CONSENT_TRANSITIONS, c.status, target)
    c.status = target
    c.decided_at = now_utc()
    c.token_hash = None  # one-time link
    student = db.get(StudentProfile, c.student_id)
    assert student is not None
    audit(db, None, f"consent.{target}", "guardian_consent", c.id, {"student_id": student.id, "via": "guardian_link"})
    notify_user(db, student.user_id, f"consent.{target}")
    db.commit()
    return c


def revoke(db: Session, actor: User, student: StudentProfile, reason: str) -> GuardianConsent:
    """Consent withdrawn (e.g. the guardian contacted the committee)."""
    from app.services.auth import set_user_status  # avoid import cycle

    c = latest(db, student.id)
    if c is None or c.status != "approved":
        raise ApiError(409, "INVALID_TRANSITION", current=c.status if c else "none", target="revoked")
    check_transition(CONSENT_TRANSITIONS, c.status, "revoked")
    c.status = "revoked"
    c.decided_at = now_utc()
    audit(db, actor.id, "consent.revoked", "guardian_consent", c.id, {"student_id": student.id, "reason": reason})

    user = db.get(User, student.user_id)
    assert user is not None
    if user.status == "active":
        set_user_status(db, user, "pending", actor.id, "Guardian consent was revoked.", "user.pending_consent_revoked")
    withdrawn = db.execute(
        update(GigApplication)
        .where(GigApplication.student_id == student.id, GigApplication.status == "pending")
        .values(status="withdrawn")
        .returning(GigApplication.id)
    ).scalars().all()
    if withdrawn:
        audit(db, actor.id, "applications.withdrawn_consent_revoked", "student", student.id,
              {"application_ids": list(withdrawn)})
    notify_user(db, user.id, "consent.revoked")
    db.commit()
    return c


def get_student_or_404(db: Session, student_id: uuid.UUID) -> StudentProfile:
    s = db.get(StudentProfile, student_id)
    if s is None:
        raise not_found("student")
    return s
