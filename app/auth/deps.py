"""Authentication and role/status dependencies: require_role(...), require_active()."""

import uuid
from collections.abc import Callable

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.tokens import decode_access_token
from app.db import get_db
from app.errors import ApiError
from app.models import BusinessProfile, StudentProfile, User

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None or creds.scheme.lower() != "bearer":
        raise ApiError(401, "NOT_AUTHENTICATED")
    payload = decode_access_token(creds.credentials)
    if payload is None:
        raise ApiError(401, "INVALID_TOKEN")
    try:
        user_id = uuid.UUID(payload["sub"])
    except (ValueError, KeyError):
        raise ApiError(401, "INVALID_TOKEN") from None
    user = db.get(User, user_id)
    if user is None:
        raise ApiError(401, "INVALID_TOKEN")
    # Status is checked on every request, so a suspension takes effect immediately.
    if user.status == "suspended":
        raise ApiError(403, "ACCOUNT_SUSPENDED")
    request.state.lang = user.preferred_lang
    return user


def require_role(*roles: str) -> Callable[..., User]:
    def _dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise ApiError(403, "WRONG_ROLE")
        return user

    return _dep


def require_active() -> Callable[..., User]:
    def _dep(user: User = Depends(get_current_user)) -> User:
        if user.status != "active":
            raise ApiError(403, "ACCOUNT_NOT_ACTIVE")
        return user

    return _dep


# ---- portal-specific helpers returning (user, profile)

def _business_profile(db: Session, user: User) -> BusinessProfile:
    profile = db.scalars(select(BusinessProfile).where(BusinessProfile.user_id == user.id)).first()
    if profile is None:
        raise ApiError(404, "NOT_FOUND", what="business_profile")
    return profile


def _student_profile(db: Session, user: User) -> StudentProfile:
    profile = db.scalars(select(StudentProfile).where(StudentProfile.user_id == user.id)).first()
    if profile is None:
        raise ApiError(404, "NOT_FOUND", what="student_profile")
    return profile


organiser_user = require_role("organiser")
business_user = require_role("business")
student_user = require_role("student")


def business_any(user: User = Depends(business_user), db: Session = Depends(get_db)) -> tuple[User, BusinessProfile]:
    """Business of any status (pending accounts may view/edit their profile)."""
    return user, _business_profile(db, user)


def business_active(user: User = Depends(business_user), db: Session = Depends(get_db)) -> tuple[User, BusinessProfile]:
    if user.status != "active":
        raise ApiError(403, "ACCOUNT_NOT_ACTIVE")
    return user, _business_profile(db, user)


def student_any(user: User = Depends(student_user), db: Session = Depends(get_db)) -> tuple[User, StudentProfile]:
    return user, _student_profile(db, user)


def student_active(user: User = Depends(student_user), db: Session = Depends(get_db)) -> tuple[User, StudentProfile]:
    if user.status != "active":
        raise ApiError(403, "ACCOUNT_NOT_ACTIVE")
    return user, _student_profile(db, user)


def active_user(user: User = Depends(get_current_user)) -> User:
    if user.status != "active":
        raise ApiError(403, "ACCOUNT_NOT_ACTIVE")
    return user
