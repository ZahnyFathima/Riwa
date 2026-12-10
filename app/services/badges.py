"""Badges, awarded automatically (brief §9) after a story session completes and whenever
volunteer hours are verified. Insert-if-missing, so re-running is harmless."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import Badge, Collaboration, StorySession, StudentProfile, VolunteerSignup
from app.services.common import now_utc
from app.services.notifications import notify_user

STORYTELLER_THRESHOLDS = ((1, "storyteller_1"), (5, "storyteller_5"))
VOLUNTEER_THRESHOLDS = ((10, "volunteer_10h"), (25, "volunteer_25h"))


def _award(db: Session, student_id: uuid.UUID, kinds: list[str]) -> list[str]:
    awarded = []
    for kind in kinds:
        res = db.execute(
            insert(Badge).values(id=uuid.uuid4(), student_id=student_id, kind=kind, awarded_at=now_utc())
            .on_conflict_do_nothing(index_elements=["student_id", "kind"]).returning(Badge.kind)
        ).scalar()
        if res:
            awarded.append(res)
    if awarded:
        uid = db.scalar(select(StudentProfile.user_id).where(StudentProfile.id == student_id))
        if uid:
            for k in awarded:
                notify_user(db, uid, "badge.awarded", kind=k)
    return awarded


def completed_sessions(db: Session, student_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count()).select_from(StorySession)
        .join(Collaboration, Collaboration.id == StorySession.collaboration_id)
        .where(Collaboration.student_id == student_id, StorySession.status == "completed")
    ) or 0


def verified_hours(db: Session, student_id: uuid.UUID):
    """Hours count only after verification: attended + verified_at set."""
    return db.scalar(
        select(func.coalesce(func.sum(VolunteerSignup.hours), 0))
        .where(VolunteerSignup.student_id == student_id, VolunteerSignup.status == "attended",
               VolunteerSignup.verified_at.is_not(None))
    )


def after_story_session(db: Session, student_id: uuid.UUID, topics: list[str]) -> list[str]:
    n = completed_sessions(db, student_id)
    kinds = [k for threshold, k in STORYTELLER_THRESHOLDS if n >= threshold]
    kinds += [f"heritage_{t}" for t in topics]
    return _award(db, student_id, kinds)


def after_volunteer_hours(db: Session, student_id: uuid.UUID) -> list[str]:
    hours = verified_hours(db, student_id)
    return _award(db, student_id, [k for threshold, k in VOLUNTEER_THRESHOLDS if hours >= threshold])
