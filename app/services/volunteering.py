"""Volunteering at events (brief §8 Volunteers, §9 Volunteering, rules 2, 6, 7)."""

import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.errors import ApiError, check_transition, not_found
from app.models import BusinessProfile, Event, StudentProfile, User, VolunteerSignup
from app.services import badges
from app.services.audit import audit
from app.services.common import is_minor, now_utc
from app.services.notifications import notify_guardian, notify_user

SIGNUP_TRANSITIONS: dict[str, set[str]] = {
    "applied": {"approved", "rejected"},
    "approved": {"attended", "no_show", "rejected"},
}


def taken_slots(db: Session, event_id: uuid.UUID) -> int:
    return db.scalar(select(func.count()).select_from(VolunteerSignup).where(
        VolunteerSignup.event_id == event_id, VolunteerSignup.status.in_(("approved", "attended")))) or 0


def open_events_stmt():
    """Published, upcoming events with free volunteer slots."""
    taken = (select(func.count()).select_from(VolunteerSignup)
             .where(VolunteerSignup.event_id == Event.id, VolunteerSignup.status.in_(("approved", "attended")))
             .correlate(Event).scalar_subquery())
    return (select(Event, taken.label("taken"))
            .join(BusinessProfile, BusinessProfile.id == Event.host_business_id)
            .join(User, User.id == BusinessProfile.user_id)
            .where(Event.status == "published", Event.starts_at > now_utc(), Event.volunteer_slots > taken,
                   User.status == "active")
            .order_by(Event.starts_at))


def sign_up(db: Session, actor: User, student: StudentProfile, event_id: uuid.UUID, role_text: str | None) -> VolunteerSignup:
    e = db.scalars(select(Event).where(Event.id == event_id).with_for_update()).first()
    if e is None:
        raise not_found("event")
    # Rule 6: minors only at published events (and nobody volunteers at unpublished ones here).
    if e.status != "published" or e.starts_at <= now_utc() or e.volunteer_slots <= 0:
        raise ApiError(409, "EVENT_NOT_OPEN_FOR_VOLUNTEERS")
    if taken_slots(db, e.id) >= e.volunteer_slots:
        raise ApiError(409, "VOLUNTEER_SLOTS_FULL")
    if db.scalar(select(VolunteerSignup.id).where(VolunteerSignup.event_id == e.id,
                                                  VolunteerSignup.student_id == student.id)):
        raise ApiError(409, "ALREADY_APPLIED")
    s = VolunteerSignup(event_id=e.id, student_id=student.id, role_text=role_text, status="applied")
    db.add(s)
    db.flush()
    host_user = db.scalar(select(BusinessProfile.user_id).where(BusinessProfile.id == e.host_business_id))
    if host_user:
        notify_user(db, host_user, "volunteer.signup", event_id=str(e.id))
    db.commit()
    return s


def review(db: Session, actor: User, business: BusinessProfile, signup_id: uuid.UUID, target: str,
           hours: Decimal | None) -> VolunteerSignup:
    row = db.execute(
        select(VolunteerSignup, Event).join(Event, Event.id == VolunteerSignup.event_id)
        .where(VolunteerSignup.id == signup_id, Event.host_business_id == business.id)
        .with_for_update(of=VolunteerSignup)
    ).first()
    if row is None:
        raise not_found("volunteer_signup")
    s, e = row
    check_transition(SIGNUP_TRANSITIONS, s.status, target)
    student = db.get(StudentProfile, s.student_id)
    assert student is not None

    if target == "approved":
        if e.status != "published":  # rule 6 (and generally: only live events)
            raise ApiError(409, "EVENT_NOT_OPEN_FOR_VOLUNTEERS")
        db.execute(select(Event.id).where(Event.id == e.id).with_for_update())  # serialise slot counting
        if taken_slots(db, e.id) >= e.volunteer_slots:
            raise ApiError(409, "VOLUNTEER_SLOTS_FULL")
        s.status = "approved"
        notify_user(db, student.user_id, "volunteer.approved", event_id=str(e.id))
        if is_minor(student.date_of_birth):  # rule 7
            notify_guardian(db, student, "guardian.volunteer_approved", event_title=e.title_en or e.title_ar,
                            starts_at=e.starts_at.isoformat(), location=e.location_text)
    elif target in ("attended", "no_show"):
        if e.starts_at > now_utc():
            raise ApiError(409, "EVENT_NOT_STARTED")
        if target == "attended":
            if hours is None or hours <= 0:
                raise ApiError(422, "HOURS_REQUIRED")
            s.hours = hours
        s.status = target
        s.verified_by = actor.id
        s.verified_at = now_utc()
        audit(db, actor.id, f"volunteer.{target}", "volunteer_signup", s.id, {"hours": hours})
        if target == "attended":
            db.flush()
            badges.after_volunteer_hours(db, student.id)
        notify_user(db, student.user_id, f"volunteer.{target}", event_id=str(e.id))
    else:
        s.status = target
        notify_user(db, student.user_id, "volunteer.rejected", event_id=str(e.id))
    db.commit()
    return s
