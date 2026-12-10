from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import ratelimit
from app.auth.deps import get_current_user
from app.config import get_settings
from app.db import get_db
from app.errors import ApiError
from app.models import NotificationOutbox, User
from app.schemas.auth import LoginIn, MePatch, NotificationOut, RefreshIn, RegisterIn, TokenOut, UserMe
from app.routers.common import PageParams
from app.schemas.common import Page
from app.services import auth as auth_service
from app.services.common import now_utc, paginate

router = APIRouter(prefix="/api/v1", tags=["auth"])

REFRESH_COOKIE = "rawi_refresh"
REFRESH_COOKIE_PATH = "/api/v1/auth"


def _set_refresh_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=s.refresh_token_days * 86400,
        path=REFRESH_COOKIE_PATH,
        httponly=True,
        secure=s.cookies_secure,
        samesite="strict",
    )


def _tokens_response(response: Response, result: dict) -> TokenOut:
    _set_refresh_cookie(response, result["refresh_token"])
    response.headers["Cache-Control"] = "no-store"
    return TokenOut(
        access_token=result["access_token"],
        expires_in=result["expires_in"],
        refresh_token=result["refresh_token"],
        user=UserMe.model_validate(result["user"]),
    )


@router.post("/auth/register", response_model=TokenOut, status_code=201,
             dependencies=[Depends(ratelimit.limit("register", 10, 3600))])
def register(data: RegisterIn, response: Response, db: Session = Depends(get_db)):
    """Self-registration for businesses and students only (organisers can't self-register)."""
    user = auth_service.register(db, data)
    return _tokens_response(response, auth_service.issue_tokens(db, user))


@router.post("/auth/login", response_model=TokenOut,
             dependencies=[Depends(ratelimit.limit("login", 20, 300))])
def login(data: LoginIn, response: Response, db: Session = Depends(get_db)):
    return _tokens_response(response, auth_service.login(db, data.email, data.password))


@router.post("/auth/refresh", response_model=TokenOut,
             dependencies=[Depends(ratelimit.limit("refresh", 60, 300))])
def refresh(request: Request, response: Response, data: RefreshIn | None = None, db: Session = Depends(get_db)):
    raw = (data.refresh_token if data else None) or request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise ApiError(401, "INVALID_TOKEN")
    return _tokens_response(response, auth_service.refresh(db, raw))


@router.post("/auth/logout", status_code=204)
def logout(request: Request, data: RefreshIn | None = None, db: Session = Depends(get_db)):
    raw = (data.refresh_token if data else None) or request.cookies.get(REFRESH_COOKIE)
    auth_service.logout(db, raw)
    out = Response(status_code=204)
    out.delete_cookie(REFRESH_COOKIE, path=REFRESH_COOKIE_PATH, httponly=True, samesite="strict",
                      secure=get_settings().cookies_secure)
    return out


@router.get("/me", response_model=UserMe, tags=["me"])
def get_me(user: User = Depends(get_current_user)):
    return user


@router.patch("/me", response_model=UserMe, tags=["me"])
def patch_me(data: MePatch, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return auth_service.update_me(db, user, data)


@router.post("/me/resubmit", response_model=UserMe, tags=["me"])
def resubmit(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """A rejected business or student sends their (edited) profile back for approval."""
    return auth_service.resubmit(db, user)


@router.get("/me/notifications", response_model=Page[NotificationOut], tags=["me"])
def notifications(
    unread_only: bool = False, pg: PageParams = Depends(),
    user: User = Depends(get_current_user), db: Session = Depends(get_db),
):
    stmt = (
        select(NotificationOutbox)
        .where(NotificationOutbox.user_id == user.id, NotificationOutbox.channel == "in_app")
        .order_by(NotificationOutbox.created_at.desc())
    )
    if unread_only:
        stmt = stmt.where(NotificationOutbox.read_at.is_(None))
    return paginate(db, stmt, pg.page, pg.page_size)


@router.post("/me/notifications/read", status_code=204, tags=["me"])
def mark_notifications_read(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.execute(
        update(NotificationOutbox)
        .where(NotificationOutbox.user_id == user.id, NotificationOutbox.read_at.is_(None))
        .values(read_at=now_utc())
    )
    db.commit()
    return Response(status_code=204)
