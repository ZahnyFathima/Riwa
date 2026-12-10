"""Public endpoints (no login) and the /r/{code} attribution redirect."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import ratelimit
from app.config import get_settings
from app.db import get_db
from app.models import BusinessProfile, ContentPost, Event, StudentProfile, User
from app.models.enums import AREAS, BUSINESS_CATEGORIES, EVENT_TYPES
from app.routers.common import PageParams
from app.schemas.business import ProductOut
from app.schemas.common import In, Page, Phone
from app.schemas.views import BusinessPublic, EventPublic
from app.schemas.creator import ConsentDecisionIn, ConsentView, VerifyOut
from app.services import attribution
from app.services import certificates as cert_svc
from app.services import consent as consent_svc
from app.services import business as biz_svc
from app.services.common import dubai_day_after, dubai_day_start, escape_like, now_utc, paginate
from app.services.notifications import first_name

router = APIRouter(prefix="/api/v1/public", tags=["public"])
top_level = APIRouter(include_in_schema=False)


def _active_businesses():
    return select(BusinessProfile).join(User, User.id == BusinessProfile.user_id).where(User.status == "active")


@router.get("/businesses", response_model=Page[BusinessPublic])
def list_businesses(category: Literal[BUSINESS_CATEGORIES] | None = None,  # type: ignore[valid-type]
                    area: Literal[AREAS] | None = None,  # type: ignore[valid-type]
                    q: str | None = Query(default=None, max_length=100), pg: PageParams = Depends(),
                    db: Session = Depends(get_db)):
    stmt = _active_businesses()
    if category:
        stmt = stmt.where(BusinessProfile.category == category)
    if area:
        stmt = stmt.where(BusinessProfile.area == area)
    if q:
        like = f"%{escape_like(q.strip())}%"
        stmt = stmt.where(or_(BusinessProfile.name_en.ilike(like, escape="\\"),
                              BusinessProfile.name_ar.ilike(like, escape="\\"),
                              BusinessProfile.story_en.ilike(like, escape="\\")))
    return paginate(db, stmt.order_by(BusinessProfile.name_en), pg.page, pg.page_size)


class PublicPost(BaseModel):
    id: uuid.UUID
    platform: str
    url: str
    caption_en: str | None
    caption_ar: str | None
    posted_at: datetime
    creator_first_name: str


class StorefrontOut(BaseModel):
    business: BusinessPublic
    products: list[ProductOut]
    content_posts: list[PublicPost]


@router.get("/businesses/{business_id}", response_model=StorefrontOut)
def storefront(business_id: uuid.UUID, db: Session = Depends(get_db)):
    """Profile, available products and recent content posts (creators shown by first name only)."""
    b = attribution.active_business_or_404(db, business_id)
    posts = db.execute(
        select(ContentPost, StudentProfile.full_name).join(StudentProfile, StudentProfile.id == ContentPost.student_id)
        .where(ContentPost.business_id == b.id).order_by(ContentPost.posted_at.desc()).limit(12)
    ).all()
    return StorefrontOut(
        business=BusinessPublic.model_validate(b),
        products=[ProductOut.model_validate(p) for p in biz_svc.list_products(db, b, available_only=True)],
        content_posts=[PublicPost(id=p.id, platform=p.platform, url=p.url, caption_en=p.caption_en,
                                  caption_ar=p.caption_ar, posted_at=p.posted_at, creator_first_name=first_name(n))
                       for p, n in posts],
    )


@router.get("/events", response_model=Page[EventPublic])
def list_events(from_: date | None = Query(default=None, alias="from"), to: date | None = None,
                type: Literal[EVENT_TYPES] | None = None,  # type: ignore[valid-type]
                area: Literal[AREAS] | None = None,  # type: ignore[valid-type]
                pg: PageParams = Depends(), db: Session = Depends(get_db)):
    """Published events only. Without ?from= only events that haven't ended are listed."""
    stmt = (select(Event, BusinessProfile.name_en, BusinessProfile.name_ar)
            .join(BusinessProfile, BusinessProfile.id == Event.host_business_id)
            .join(User, User.id == BusinessProfile.user_id)
            .where(Event.status == "published", User.status == "active"))
    stmt = stmt.where(Event.ends_at >= (dubai_day_start(from_) if from_ else now_utc()))
    if to:
        stmt = stmt.where(Event.starts_at < dubai_day_after(to))
    if type:
        stmt = stmt.where(Event.type == type)
    if area:
        stmt = stmt.where(Event.area == area)

    def row(r):
        e, name_en, name_ar = r
        return EventPublic.model_validate(e).model_copy(update={"host_name_en": name_en, "host_name_ar": name_ar})

    return paginate(db, stmt.order_by(Event.starts_at), pg.page, pg.page_size, transform=row, scalars=False)


class OrderLine(In):
    product_id: uuid.UUID
    qty: int = Field(ge=1, le=100)


class PublicOrderIn(In):
    customer_name: str = Field(min_length=2, max_length=100)
    customer_phone: Phone
    items: list[OrderLine] = Field(min_length=1, max_length=50)
    channel: Literal["whatsapp", "pickup", "in_person"] = "whatsapp"
    creator_code: str | None = Field(default=None, max_length=40)


class PublicOrderOut(BaseModel):
    reference: str
    total_aed: Decimal
    whatsapp_url: str | None


@router.post("/businesses/{business_id}/orders", response_model=PublicOrderOut, status_code=201,
             dependencies=[Depends(ratelimit.limit("public_order", 10, 600))])
def place_order(business_id: uuid.UUID, data: PublicOrderIn, request: Request, db: Session = Depends(get_db)):
    """Creator code: from the body, else the rawi_ref cookie; ignored unless it belongs to this business."""
    if not data.customer_phone:
        from app.errors import ApiError
        raise ApiError(422, "INVALID_PHONE")
    order, wa = attribution.create_order(
        db, business_id, data.customer_name, data.customer_phone,
        [line.model_dump() for line in data.items], data.channel, data.creator_code,
        request.cookies.get(attribution.REF_COOKIE),
    )
    return PublicOrderOut(reference=order.reference, total_aed=order.total_aed, whatsapp_url=wa)


# ------------------------------------------------------------------ guardian consent & certificate verification

@router.get("/consent/{token}", response_model=ConsentView,
            dependencies=[Depends(ratelimit.limit("consent", 30, 600))])
def view_consent(token: str, db: Session = Depends(get_db)):
    """What the guardian needs to decide. The link is one-time and expires after CONSENT_TOKEN_DAYS."""
    return consent_svc.view_by_token(db, token)


@router.post("/consent/{token}", dependencies=[Depends(ratelimit.limit("consent", 30, 600))])
def decide_consent(token: str, data: ConsentDecisionIn, db: Session = Depends(get_db)):
    c = consent_svc.decide(db, token, data.decision)
    return {"status": c.status}


@router.get("/verify/{code}", response_model=VerifyOut,
            dependencies=[Depends(ratelimit.limit("verify", 30, 60))])
def verify_certificate(code: str, db: Session = Depends(get_db)):
    return cert_svc.verify(db, code)


@top_level.get("/r/{code}")
def referral(code: str, request: Request, db: Session = Depends(get_db)):
    """Log a code visit, remember the code for 30 days, and send the visitor to the storefront."""
    ratelimit.enforce(f"r:{ratelimit.client_ip(request)}", 60, 60)
    cc = attribution.record_visit(db, code, request.headers.get("user-agent"), ratelimit.client_ip(request))
    if cc is None:
        return RedirectResponse("/", status_code=302)
    resp = RedirectResponse(f"/b/{cc.business_id}", status_code=302)
    resp.set_cookie(attribution.REF_COOKIE, cc.code, max_age=attribution.REF_COOKIE_DAYS * 86400, path="/",
                    httponly=True, samesite="lax", secure=get_settings().cookies_secure)
    return resp
