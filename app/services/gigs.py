"""Gigs and applications/invitations (brief §8 "Gig logic", §9)."""

import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.errors import ApiError, check_transition, not_found
from app.models import (
    BusinessProfile, Collaboration, Gig, GigApplication, StudentProfile, User,
)
from app.services import consent as consent_svc
from app.services.attribution import get_or_create_code
from app.services.audit import audit
from app.services.common import is_minor, now_utc
from app.services.messaging import create_collaboration_thread
from app.services.notifications import notify_guardian, notify_user

GIG_TRANSITIONS: dict[str, set[str]] = {
    "draft": {"open", "cancelled"},
    "open": {"filled", "cancelled"},
    "filled": {"completed", "cancelled"},
}
APPLICATION_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"accepted", "rejected", "withdrawn", "declined"},
}
EDITABLE_GIG_STATES = ("draft", "open")


def _gig_title(g: Gig) -> str:
    return g.title_en or g.title_ar or ""


def own_gig(db: Session, business: BusinessProfile, gig_id: uuid.UUID, lock: bool = False) -> Gig:
    stmt = select(Gig).where(Gig.id == gig_id, Gig.business_id == business.id)
    if lock:
        stmt = stmt.with_for_update()
    gig = db.scalars(stmt).first()
    if gig is None:
        raise not_found("gig")
    return gig


def set_gig_status(gig: Gig, target: str) -> str:
    previous = gig.status
    check_transition(GIG_TRANSITIONS, previous, target)
    gig.status = target
    return previous


# ------------------------------------------------------------------ business side

def create_gig(db: Session, actor: User, business: BusinessProfile, data: dict[str, Any]) -> Gig:
    gig = Gig(business_id=business.id, status="draft", **data)
    db.add(gig)
    db.flush()
    audit(db, actor.id, "gig.created", "gig", gig.id)
    db.commit()
    return gig


def update_gig(db: Session, actor: User, business: BusinessProfile, gig_id: uuid.UUID, data: dict[str, Any]) -> Gig:
    gig = own_gig(db, business, gig_id, lock=True)
    if gig.status not in EDITABLE_GIG_STATES:
        raise ApiError(409, "NOT_ALLOWED_IN_STATE", status=gig.status)
    for k, v in data.items():
        setattr(gig, k, v)
    if not (gig.title_en or gig.title_ar):
        raise ApiError(422, "VALIDATION_ERROR")
    db.commit()
    return gig


def delete_gig(db: Session, business: BusinessProfile, gig_id: uuid.UUID) -> None:
    gig = own_gig(db, business, gig_id, lock=True)
    if gig.status != "draft":
        raise ApiError(409, "NOT_ALLOWED_IN_STATE", status=gig.status)
    db.delete(gig)
    db.commit()


def open_gig(db: Session, actor: User, business: BusinessProfile, gig_id: uuid.UUID) -> Gig:
    gig = own_gig(db, business, gig_id, lock=True)
    set_gig_status(gig, "open")
    audit(db, actor.id, "gig.opened", "gig", gig.id)
    db.commit()
    return gig


def cancel_gig(db: Session, actor: User, business: BusinessProfile, gig_id: uuid.UUID) -> Gig:
    gig = own_gig(db, business, gig_id, lock=True)
    set_gig_status(gig, "cancelled")
    rejected = db.execute(
        update(GigApplication).where(GigApplication.gig_id == gig.id, GigApplication.status == "pending")
        .values(status="rejected").returning(GigApplication.student_id)
    ).scalars().all()
    collab = db.scalars(select(Collaboration).where(Collaboration.gig_id == gig.id).with_for_update()).first()
    affected = set(rejected)
    if collab and collab.status not in ("approved", "cancelled"):
        collab.status = "cancelled"
        affected.add(collab.student_id)
    for sid in affected:
        uid = db.scalar(select(StudentProfile.user_id).where(StudentProfile.id == sid))
        if uid:
            notify_user(db, uid, "gig.cancelled", gig_title=_gig_title(gig))
    audit(db, actor.id, "gig.cancelled", "gig", gig.id)
    db.commit()
    return gig


def invite(db: Session, actor: User, business: BusinessProfile, gig_id: uuid.UUID, student_id: uuid.UUID,
           message: str | None) -> GigApplication:
    gig = own_gig(db, business, gig_id, lock=True)
    if gig.status != "open":
        raise ApiError(409, "GIG_NOT_OPEN")
    student = db.get(StudentProfile, student_id)
    if student is None:
        raise not_found("student")
    if db.scalar(select(User.status).where(User.id == student.user_id)) != "active":
        raise ApiError(409, "STUDENT_NOT_ACTIVE")
    if db.scalar(select(GigApplication.id).where(GigApplication.gig_id == gig.id,
                                                  GigApplication.student_id == student.id)):
        raise ApiError(409, "ALREADY_APPLIED")
    app = GigApplication(gig_id=gig.id, student_id=student.id, initiated_by="business", message=message,
                         status="pending")
    db.add(app)
    db.flush()
    notify_user(db, student.user_id, "gig.invited", gig_id=str(gig.id), gig_title=_gig_title(gig))
    audit(db, actor.id, "gig.invited", "gig_application", app.id, {"gig_id": gig.id, "student_id": student.id})
    db.commit()
    return app


def business_decide(db: Session, actor: User, business: BusinessProfile, application_id: uuid.UUID,
                    target: str) -> GigApplication:
    """Business accepts or rejects a student's application (not its own invitations)."""
    app = db.scalars(
        select(GigApplication).join(Gig, Gig.id == GigApplication.gig_id)
        .where(GigApplication.id == application_id, Gig.business_id == business.id)
        .with_for_update(of=GigApplication)
    ).first()
    if app is None:
        raise not_found("application")
    if app.initiated_by != "student":
        raise ApiError(409, "NOT_ALLOWED_IN_STATE", status="invitation")
    if target == "accepted":
        accept_application(db, actor, app)
    elif target == "rejected":
        check_transition(APPLICATION_TRANSITIONS, app.status, "rejected")
        app.status = "rejected"
        uid = db.scalar(select(StudentProfile.user_id).where(StudentProfile.id == app.student_id))
        if uid:
            notify_user(db, uid, "application.rejected", gig_id=str(app.gig_id))
        audit(db, actor.id, "application.rejected", "gig_application", app.id)
    else:
        raise ApiError(422, "VALIDATION_ERROR")
    db.commit()
    return app


# ------------------------------------------------------------------ student side

def apply(db: Session, actor: User, student: StudentProfile, gig_id: uuid.UUID, message: str | None) -> GigApplication:
    gig = db.scalars(select(Gig).where(Gig.id == gig_id).with_for_update()).first()
    if gig is None or gig.status != "open":
        raise ApiError(409, "GIG_NOT_OPEN") if gig else not_found("gig")
    if gig.deadline is not None and gig.deadline <= now_utc():
        raise ApiError(409, "GIG_NOT_OPEN")
    if db.scalar(select(User.status).join(BusinessProfile, BusinessProfile.user_id == User.id)
                 .where(BusinessProfile.id == gig.business_id)) != "active":
        raise ApiError(409, "GIG_NOT_OPEN")
    if db.scalar(select(GigApplication.id).where(GigApplication.gig_id == gig.id,
                                                  GigApplication.student_id == student.id)):
        raise ApiError(409, "ALREADY_APPLIED")
    app = GigApplication(gig_id=gig.id, student_id=student.id, initiated_by="student", message=message,
                         status="pending")
    db.add(app)
    db.flush()
    biz_user = db.scalar(select(BusinessProfile.user_id).where(BusinessProfile.id == gig.business_id))
    if biz_user:
        notify_user(db, biz_user, "application.new", gig_id=str(gig.id), application_id=str(app.id))
    db.commit()
    return app


def student_action(db: Session, actor: User, student: StudentProfile, application_id: uuid.UUID,
                   action: str) -> GigApplication:
    app = db.scalars(
        select(GigApplication).where(GigApplication.id == application_id, GigApplication.student_id == student.id)
        .with_for_update()
    ).first()
    if app is None:
        raise not_found("application")
    if action == "withdraw":
        if app.initiated_by != "student":
            raise ApiError(409, "NOT_ALLOWED_IN_STATE", status="invitation")
        check_transition(APPLICATION_TRANSITIONS, app.status, "withdrawn")
        app.status = "withdrawn"
    elif action == "decline":
        if app.initiated_by != "business":
            raise ApiError(409, "NOT_ALLOWED_IN_STATE", status="application")
        check_transition(APPLICATION_TRANSITIONS, app.status, "declined")
        app.status = "declined"
    elif action == "accept":
        if app.initiated_by != "business":
            raise ApiError(409, "NOT_ALLOWED_IN_STATE", status="application")
        accept_application(db, actor, app)
    else:
        raise ApiError(422, "VALIDATION_ERROR")
    db.commit()
    return app


# ------------------------------------------------------------------ acceptance (one transaction)

def accept_application(db: Session, actor: User, app: GigApplication) -> Collaboration:
    """Creates the collaboration, creator code and message thread, fills the gig, rejects the
    other pending applications and notifies the guardian of a minor. The caller commits."""
    check_transition(APPLICATION_TRANSITIONS, app.status, "accepted")
    gig = db.scalars(select(Gig).where(Gig.id == app.gig_id).with_for_update()).first()
    if gig is None or gig.status != "open":
        raise ApiError(409, "GIG_NOT_OPEN")
    business = db.get(BusinessProfile, gig.business_id)
    student = db.get(StudentProfile, app.student_id)
    assert business is not None and student is not None
    student_user = db.get(User, student.user_id)
    business_user = db.get(User, business.user_id)
    if student_user is None or student_user.status != "active":
        raise ApiError(409, "STUDENT_NOT_ACTIVE")
    if business_user is None or business_user.status != "active":
        raise ApiError(403, "ACCOUNT_NOT_ACTIVE")
    minor = is_minor(student.date_of_birth)
    if minor and not consent_svc.has_approved_consent(db, student):  # defence in depth (rule 1)
        raise ApiError(409, "CONSENT_REQUIRED")

    app.status = "accepted"
    collab = Collaboration(gig_id=gig.id, business_id=business.id, student_id=student.id,
                           status="story_session" if gig.requires_story_session else "creating")
    db.add(collab)
    db.flush()
    code = get_or_create_code(db, student, business, collab, gig.commission_percent)
    create_collaboration_thread(db, collab)
    set_gig_status(gig, "filled")

    others = db.execute(
        update(GigApplication)
        .where(GigApplication.gig_id == gig.id, GigApplication.id != app.id, GigApplication.status == "pending")
        .values(status="rejected").returning(GigApplication.student_id)
    ).scalars().all()
    for sid in others:
        uid = db.scalar(select(StudentProfile.user_id).where(StudentProfile.id == sid))
        if uid:
            notify_user(db, uid, "application.rejected", gig_id=str(gig.id), reason="gig_filled")

    notify_user(db, student.user_id, "collaboration.started", collaboration_id=str(collab.id), code=code.code)
    notify_user(db, business.user_id, "collaboration.started", collaboration_id=str(collab.id))
    if minor:
        notify_guardian(db, student, "guardian.collaboration_accepted",
                        business_name=business.name_en or business.name_ar, gig_title=_gig_title(gig))
    audit(db, actor.id, "application.accepted", "gig_application", app.id,
          {"collaboration_id": collab.id, "creator_code": code.code, "gig_id": gig.id, "at": now_utc()})
    return collab
