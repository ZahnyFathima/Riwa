"""Reports (safeguarding rule 8): anyone can report; 3+ open reports flag a user. Never auto-suspend."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import ApiError, check_transition, not_found
from app.models import (
    BusinessProfile, ContentPost, Event, Gig, Message, MessageThread, Report, StudentProfile, User,
)
from app.services.audit import audit

FLAG_THRESHOLD = 3
UNRESOLVED = ("open", "reviewing")

REPORT_TRANSITIONS: dict[str, set[str]] = {
    "open": {"reviewing", "resolved", "dismissed"},
    "reviewing": {"resolved", "dismissed"},
}


def _subject_user(db: Session, reporter: User, target_type: str, target_id: uuid.UUID) -> uuid.UUID | None:
    if target_type == "user":
        target = db.get(User, target_id)
        if target is None:
            raise not_found("user")
        return target.id
    if target_type == "message":
        msg = db.get(Message, target_id)
        thread = db.get(MessageThread, msg.thread_id) if msg else None
        # Only participants of the thread can report one of its messages.
        if msg is None or thread is None or reporter.id not in (thread.business_user_id, thread.student_user_id):
            raise not_found("message")
        return msg.sender_user_id
    if target_type == "gig":
        gig = db.get(Gig, target_id)
        if gig is None:
            raise not_found("gig")
        return db.scalar(select(BusinessProfile.user_id).where(BusinessProfile.id == gig.business_id))
    if target_type == "event":
        event = db.get(Event, target_id)
        if event is None:
            raise not_found("event")
        return db.scalar(select(BusinessProfile.user_id).where(BusinessProfile.id == event.host_business_id))
    if target_type == "content_post":
        post = db.get(ContentPost, target_id)
        if post is None:
            raise not_found("content_post")
        return db.scalar(select(StudentProfile.user_id).where(StudentProfile.id == post.student_id))
    raise ApiError(422, "VALIDATION_ERROR")


def file_report(db: Session, reporter: User, target_type: str, target_id: uuid.UUID, reason: str,
                details: str | None) -> Report:
    subject = _subject_user(db, reporter, target_type, target_id)
    if subject == reporter.id:
        raise ApiError(422, "CANNOT_REPORT_SELF")
    report = Report(reporter_user_id=reporter.id, target_type=target_type, target_id=target_id,
                    subject_user_id=subject, reason=reason, details=details)
    db.add(report)
    db.flush()
    audit(db, reporter.id, "report.filed", "report", report.id, {"target_type": target_type})
    db.commit()
    return report


def open_counts_subquery():
    return (
        select(Report.subject_user_id.label("uid"), func.count().label("open_reports"))
        .where(Report.status.in_(UNRESOLVED), Report.subject_user_id.is_not(None))
        .group_by(Report.subject_user_id)
        .subquery()
    )


def open_report_count(db: Session, user_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count()).select_from(Report)
        .where(Report.subject_user_id == user_id, Report.status.in_(UNRESOLVED))
    ) or 0


def update_report(db: Session, organiser: User, report_id: uuid.UUID, status: str, note: str | None) -> Report:
    report = db.get(Report, report_id, with_for_update=True)
    if report is None:
        raise not_found("report")
    check_transition(REPORT_TRANSITIONS, report.status, status)
    if status in ("resolved", "dismissed"):
        if not note:
            raise ApiError(422, "NOTE_REQUIRED")
        report.resolved_by = organiser.id
    previous = report.status
    report.status = status
    if note:
        report.resolution_note = note
    audit(db, organiser.id, f"report.{status}", "report", report.id, {"from": previous, "note": note})
    db.commit()
    return report
