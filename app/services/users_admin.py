"""Organiser user management: list, suspend/reactivate, create organisers."""

import uuid

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.auth.hashing import hash_password
from app.errors import ApiError, not_found
from app.models import BusinessProfile, StudentProfile, User
from app.services import consent as consent_svc
from app.services.audit import audit
from app.services.auth import set_user_status
from app.services.common import escape_like, is_minor
from app.services.notifications import notify_user
from app.services.reports import FLAG_THRESHOLD, open_counts_subquery


def list_users_stmt(role: str | None, status: str | None, q: str | None) -> Select:
    counts = open_counts_subquery()
    stmt = (
        select(User, BusinessProfile.name_en, BusinessProfile.name_ar, StudentProfile.full_name,
               func.coalesce(counts.c.open_reports, 0).label("open_reports"))
        .outerjoin(BusinessProfile, BusinessProfile.user_id == User.id)
        .outerjoin(StudentProfile, StudentProfile.user_id == User.id)
        .outerjoin(counts, counts.c.uid == User.id)
    )
    if role:
        stmt = stmt.where(User.role == role)
    if status:
        stmt = stmt.where(User.status == status)
    if q:
        like = f"%{escape_like(q.strip().lower())}%"
        stmt = stmt.where(or_(
            func.lower(User.email).like(like, escape="\\"),
            func.lower(BusinessProfile.name_en).like(like, escape="\\"),
            BusinessProfile.name_ar.like(f"%{escape_like(q.strip())}%", escape="\\"),
            func.lower(StudentProfile.full_name).like(like, escape="\\"),
        ))
    return stmt.order_by(func.coalesce(counts.c.open_reports, 0).desc(), User.created_at.desc())


def user_row(row) -> dict:
    u, bname_en, bname_ar, sname, open_reports = row
    return {
        "id": u.id, "email": u.email, "phone": u.phone, "role": u.role, "status": u.status,
        "status_note": u.status_note, "created_at": u.created_at, "last_login_at": u.last_login_at,
        "display_name": bname_en or bname_ar or sname or u.email,
        "open_reports": open_reports, "flagged": open_reports >= FLAG_THRESHOLD,
    }


def change_status(db: Session, organiser: User, user_id: uuid.UUID, target: str, reason: str) -> User:
    if target not in ("suspended", "active"):
        raise ApiError(422, "VALIDATION_ERROR")
    if user_id == organiser.id:
        raise ApiError(409, "CANNOT_MODIFY_SELF")
    user = db.get(User, user_id, with_for_update=True)
    if user is None:
        raise not_found("user")
    if target == "active":
        if user.status != "suspended":
            raise ApiError(409, "INVALID_TRANSITION", current=user.status, target=target)
        if user.role == "student":
            profile = db.scalars(select(StudentProfile).where(StudentProfile.user_id == user.id)).first()
            if profile and is_minor(profile.date_of_birth) and not consent_svc.has_approved_consent(db, profile):
                raise ApiError(409, "CONSENT_REQUIRED")
        set_user_status(db, user, "active", organiser.id, reason, "user.reactivated")
        notify_user(db, user.id, "account.reactivated")
    else:
        set_user_status(db, user, "suspended", organiser.id, reason, "user.suspended")
    db.commit()
    return user


def create_organiser(db: Session, actor: User, email: str, password: str, phone: str | None) -> User:
    if db.scalar(select(User.id).where(User.email == email)):
        raise ApiError(409, "EMAIL_TAKEN")
    u = User(email=email, password_hash=hash_password(password), role="organiser", status="active", phone=phone)
    db.add(u)
    db.flush()
    audit(db, actor.id, "organiser.created", "user", u.id, {"email": email})
    db.commit()
    return u
