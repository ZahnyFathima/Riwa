"""Registration, login, refresh-token rotation, logout, /me."""

import uuid
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import ratelimit
from app.auth.hashing import hash_password, needs_rehash, verify_password
from app.auth.tokens import create_access_token, new_opaque_token
from app.config import get_settings
from app.errors import ApiError, check_transition
from app.models import BusinessProfile, RefreshToken, StudentProfile, User
from app.schemas.auth import MePatch, RegisterIn
from app.services.audit import audit
from app.services.common import age_on, dubai_today, now_utc, sha256_hex

MIN_STUDENT_AGE = 13

# User status transitions (brief §4, §6). Who may trigger each is enforced by the callers.
USER_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"active", "rejected"},
    "rejected": {"pending"},           # resubmit
    "active": {"suspended", "pending"},  # pending: guardian consent revoked
    "suspended": {"active"},
}


def set_user_status(db: Session, user: User, target: str, actor_id: uuid.UUID | None, note: str | None,
                    action: str) -> None:
    check_transition(USER_TRANSITIONS, user.status, target)
    previous = user.status
    user.status = target
    user.status_note = note
    if target == "suspended":
        revoke_all_refresh_tokens(db, user.id)
    audit(db, actor_id, action, "user", user.id, {"from": previous, "to": target, "note": note})


def register(db: Session, data: RegisterIn) -> User:
    if data.role == "student":
        assert data.student is not None
        today = dubai_today()
        if data.student.date_of_birth >= today:
            raise ApiError(422, "INVALID_DATE_OF_BIRTH")
        if age_on(data.student.date_of_birth, today) < MIN_STUDENT_AGE:
            raise ApiError(422, "TOO_YOUNG", min_age=MIN_STUDENT_AGE)

    if db.scalar(select(User.id).where(User.email == data.email)) is not None:
        raise ApiError(409, "EMAIL_TAKEN")

    user = User(
        email=data.email,
        phone=data.phone,
        password_hash=hash_password(data.password),
        role=data.role,
        status="pending",
        preferred_lang=data.preferred_lang,
    )
    db.add(user)
    db.flush()
    if data.role == "business":
        assert data.business is not None
        db.add(BusinessProfile(user_id=user.id, **data.business.model_dump()))
    else:
        assert data.student is not None
        db.add(StudentProfile(user_id=user.id, **data.student.model_dump()))
    audit(db, user.id, "user.registered", "user", user.id, {"role": data.role})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "EMAIL_TAKEN") from None
    return user


def _issue_refresh(db: Session, user_id: uuid.UUID) -> str:
    raw = new_opaque_token()
    db.add(RefreshToken(
        user_id=user_id,
        token_hash=sha256_hex(raw),
        expires_at=now_utc() + timedelta(days=get_settings().refresh_token_days),
    ))
    return raw


def issue_tokens(db: Session, user: User) -> dict:
    access, expires_in = create_access_token(user.id, user.role)
    refresh = _issue_refresh(db, user.id)
    db.commit()
    return {"access_token": access, "expires_in": expires_in, "refresh_token": refresh, "user": user}


def login(db: Session, email: str, password: str) -> dict:
    if ratelimit.login_locked(email):
        raise ApiError(429, "LOGIN_LOCKED")
    user = db.scalars(select(User).where(User.email == email)).first()
    # verify_password always runs (dummy hash for unknown emails) to keep timing uniform.
    if not verify_password(user.password_hash if user else None, password) or user is None:
        ratelimit.record_login_failure(email)
        raise ApiError(401, "INVALID_CREDENTIALS")
    ratelimit.clear_login_failures(email)
    if user.status == "suspended":
        raise ApiError(403, "ACCOUNT_SUSPENDED")
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = now_utc()
    return issue_tokens(db, user)


def refresh(db: Session, raw_token: str) -> dict:
    """Rotate: the presented token is revoked and a new one issued. Re-use of an already
    revoked token is treated as theft and revokes every token of that user."""
    token = db.scalars(
        select(RefreshToken).where(RefreshToken.token_hash == sha256_hex(raw_token)).with_for_update()
    ).first()
    if token is None:
        raise ApiError(401, "INVALID_TOKEN")
    if token.revoked_at is not None:
        revoke_all_refresh_tokens(db, token.user_id)
        audit(db, token.user_id, "auth.refresh_reuse_detected", "user", token.user_id)
        db.commit()
        raise ApiError(401, "INVALID_TOKEN")
    if token.expires_at <= now_utc():
        raise ApiError(401, "INVALID_TOKEN")
    user = db.get(User, token.user_id)
    if user is None:
        raise ApiError(401, "INVALID_TOKEN")
    if user.status == "suspended":
        raise ApiError(403, "ACCOUNT_SUSPENDED")
    token.revoked_at = now_utc()
    return issue_tokens(db, user)


def logout(db: Session, raw_token: str | None) -> None:
    if not raw_token:
        return
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.token_hash == sha256_hex(raw_token), RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now_utc())
    )
    db.commit()


def revoke_all_refresh_tokens(db: Session, user_id: uuid.UUID) -> None:
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=now_utc())
    )


def update_me(db: Session, user: User, data: MePatch) -> User:
    fields = data.model_fields_set
    if "phone" in fields:
        user.phone = data.phone
    if data.preferred_lang:
        user.preferred_lang = data.preferred_lang
    if data.new_password:
        if not verify_password(user.password_hash, data.current_password or ""):
            raise ApiError(403, "INVALID_CREDENTIALS")
        user.password_hash = hash_password(data.new_password)
        revoke_all_refresh_tokens(db, user.id)
        audit(db, user.id, "user.password_changed", "user", user.id)
    db.commit()
    return user


def resubmit(db: Session, user: User) -> User:
    """A rejected account goes back to the approval queue."""
    set_user_status(db, user, "pending", user.id, None, "user.resubmitted")
    db.commit()
    return user
