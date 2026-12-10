"""Young creators portal (brief §9): profile, portfolio, gig board, codes, earnings, volunteering."""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, case, func, literal, or_, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import not_found
from app.models import (
    BusinessProfile, CodeVisit, Collaboration, CreatorCode, Earning, Event, Gig, GigApplication, Order,
    PortfolioItem, StudentProfile, User, VolunteerSignup,
)
from app.services import badges
from app.services.common import now_utc
from app.services.uploads import assert_owned_image, assert_owned_private_doc

Q2 = Decimal("0.01")


# ------------------------------------------------------------------ profile

def update_profile(db: Session, user: User, profile: StudentProfile, data: dict[str, Any]) -> StudentProfile:
    """Full replace of the editable fields. date_of_birth can't change (it drives the minor rules)."""
    assert_owned_image(db, user, data.get("avatar_url"))
    assert_owned_private_doc(db, user, data.get("proof_of_enrolment_url"))
    for k, v in data.items():
        setattr(profile, k, v)
    db.commit()
    return profile


# ------------------------------------------------------------------ portfolio

def list_portfolio(db: Session, student: StudentProfile) -> list[PortfolioItem]:
    return list(db.scalars(select(PortfolioItem).where(PortfolioItem.student_id == student.id)
                           .order_by(PortfolioItem.created_at.desc())).all())


def own_item(db: Session, student: StudentProfile, item_id: uuid.UUID) -> PortfolioItem:
    item = db.get(PortfolioItem, item_id)
    if item is None or item.student_id != student.id:
        raise not_found("portfolio_item")
    return item


def create_item(db: Session, user: User, student: StudentProfile, data: dict[str, Any]) -> PortfolioItem:
    assert_owned_image(db, user, data.get("thumbnail_url"))
    item = PortfolioItem(student_id=student.id, **data)
    db.add(item)
    db.commit()
    return item


def update_item(db: Session, user: User, student: StudentProfile, item_id: uuid.UUID,
                changes: dict[str, Any]) -> PortfolioItem:
    item = own_item(db, student, item_id)
    if "thumbnail_url" in changes:
        assert_owned_image(db, user, changes["thumbnail_url"])
    for k, v in changes.items():
        setattr(item, k, v)
    db.commit()
    return item


def delete_item(db: Session, student: StudentProfile, item_id: uuid.UUID) -> None:
    db.delete(own_item(db, student, item_id))
    db.commit()


# ------------------------------------------------------------------ gig board

def gig_board_stmt(student: StudentProfile, skills: list[str] | None, platforms: list[str] | None,
                   area: str | None):
    """Open gigs from active businesses whose deadline hasn't passed, with my application status."""
    mine = (select(GigApplication.status)
            .where(GigApplication.gig_id == Gig.id, GigApplication.student_id == student.id)
            .correlate(Gig).scalar_subquery())
    stmt = (select(Gig, BusinessProfile, mine.label("my_status"))
            .join(BusinessProfile, BusinessProfile.id == Gig.business_id)
            .join(User, User.id == BusinessProfile.user_id)
            .where(Gig.status == "open", User.status == "active",
                   or_(Gig.deadline.is_(None), Gig.deadline > now_utc())))
    if skills:
        stmt = stmt.where(Gig.skills_needed.overlap(skills))
    if platforms:
        # deliverables is a JSONB list of {type, count, platform}; @> matches any element with that platform.
        stmt = stmt.where(or_(*[Gig.deliverables.contains([{"platform": p}]) for p in platforms]))
    if area:
        stmt = stmt.where(BusinessProfile.area == area)
    return stmt.order_by(Gig.deadline.asc().nulls_last(), Gig.created_at.desc())


def business_brief(b: BusinessProfile) -> dict[str, Any]:
    return {"id": b.id, "name_en": b.name_en, "name_ar": b.name_ar, "category": b.category, "area": b.area,
            "logo_url": b.logo_url}


def applications(db: Session, student: StudentProfile) -> list[dict[str, Any]]:
    collab = (select(Collaboration.id).where(Collaboration.gig_id == GigApplication.gig_id,
                                             Collaboration.student_id == GigApplication.student_id)
              .correlate(GigApplication).scalar_subquery())
    rows = db.execute(
        select(GigApplication, Gig, BusinessProfile, collab.label("collaboration_id"))
        .join(Gig, Gig.id == GigApplication.gig_id)
        .join(BusinessProfile, BusinessProfile.id == Gig.business_id)
        .where(GigApplication.student_id == student.id)
        .order_by(GigApplication.created_at.desc())
    ).all()
    return [{"id": a.id, "gig_id": g.id, "gig_title_en": g.title_en, "gig_title_ar": g.title_ar,
             "gig_status": g.status, "fee_aed": g.fee_aed, "commission_percent": g.commission_percent,
             "business": business_brief(b), "initiated_by": a.initiated_by, "message": a.message,
             "status": a.status, "created_at": a.created_at, "collaboration_id": cid}
            for a, g, b, cid in rows]


# ------------------------------------------------------------------ codes

def share_link(code: str) -> str:
    return f"{get_settings().app_base_url}/r/{code}"


def codes(db: Session, student: StudentProfile) -> list[dict[str, Any]]:
    visits = (select(func.count()).select_from(CodeVisit).where(CodeVisit.creator_code_id == CreatorCode.id)
              .correlate(CreatorCode).scalar_subquery())
    confirmed = and_(Order.creator_code_id == CreatorCode.id, Order.status.in_(("confirmed", "fulfilled")))
    orders = select(func.count()).select_from(Order).where(confirmed).correlate(CreatorCode).scalar_subquery()

    def commission(status: str):
        return (select(func.coalesce(func.sum(Earning.amount_aed), 0))
                .join(Order, Order.id == Earning.order_id)
                .where(Order.creator_code_id == CreatorCode.id, Earning.type == "commission",
                       Earning.student_id == CreatorCode.student_id, Earning.status == status)
                .correlate(CreatorCode).scalar_subquery())

    rows = db.execute(
        select(CreatorCode, BusinessProfile, visits, orders, commission("owed"), commission("paid"))
        .join(BusinessProfile, BusinessProfile.id == CreatorCode.business_id)
        .where(CreatorCode.student_id == student.id).order_by(CreatorCode.created_at)
    ).all()
    return [{"id": c.id, "code": c.code, "share_link": share_link(c.code), "business": business_brief(b),
             "commission_percent": c.commission_percent, "is_active": c.is_active, "visits": v,
             "confirmed_orders": o, "commission_owed_aed": Decimal(owed).quantize(Q2),
             "commission_paid_aed": Decimal(paid).quantize(Q2)}
            for c, b, v, o, owed, paid in rows]


# ------------------------------------------------------------------ earnings

def _earning_context():
    """Earning → collaboration (gig fee) or order (commission) → business + gig."""
    collab_business = func.coalesce(Collaboration.business_id, Order.business_id)
    return (select(Earning, Gig.title_en, Gig.title_ar, BusinessProfile.name_en, BusinessProfile.name_ar,
                   Order.reference)
            .outerjoin(Collaboration, Collaboration.id == Earning.collaboration_id)
            .outerjoin(Gig, Gig.id == Collaboration.gig_id)
            .outerjoin(Order, Order.id == Earning.order_id)
            .outerjoin(BusinessProfile, BusinessProfile.id == collab_business))


def earnings_stmt(student: StudentProfile, status: str | None, type_: str | None):
    stmt = _earning_context().where(Earning.student_id == student.id)
    if status:
        stmt = stmt.where(Earning.status == status)
    if type_:
        stmt = stmt.where(Earning.type == type_)
    return stmt.order_by(Earning.created_at.desc(), Earning.id)


def earning_row(row) -> dict[str, Any]:
    e, gt_en, gt_ar, bn_en, bn_ar, ref = row
    return {"id": e.id, "type": e.type, "amount_aed": e.amount_aed, "status": e.status,
            "collaboration_id": e.collaboration_id, "order_reference": ref, "gig_title_en": gt_en,
            "gig_title_ar": gt_ar, "business_name_en": bn_en, "business_name_ar": bn_ar,
            "funding_source": e.funding_source, "paid_at": e.paid_at, "created_at": e.created_at}


def earnings_summary(db: Session, student: StudentProfile) -> dict[str, Any]:
    """Owed and paid, overall and by collaboration and type (void excluded)."""
    def amount(status: str):
        return func.coalesce(func.sum(case((Earning.status == status, Earning.amount_aed), else_=literal(0))), 0)

    totals = db.execute(select(amount("owed"), amount("paid")).where(Earning.student_id == student.id)).one()
    rows = db.execute(
        select(Earning.collaboration_id, Earning.type, Gig.title_en, Gig.title_ar, amount("owed"), amount("paid"))
        .outerjoin(Collaboration, Collaboration.id == Earning.collaboration_id)
        .outerjoin(Gig, Gig.id == Collaboration.gig_id)
        .where(Earning.student_id == student.id, Earning.status != "void")
        .group_by(Earning.collaboration_id, Earning.type, Gig.title_en, Gig.title_ar)
        .order_by(Gig.title_en.nulls_last(), Earning.type)
    ).all()
    return {
        "owed_aed": Decimal(totals[0]).quantize(Q2), "paid_aed": Decimal(totals[1]).quantize(Q2),
        "by_collaboration": [{"collaboration_id": cid, "type": t, "gig_title_en": ten, "gig_title_ar": tar,
                              "owed_aed": Decimal(o).quantize(Q2), "paid_aed": Decimal(p).quantize(Q2)}
                             for cid, t, ten, tar, o, p in rows],
    }


# ------------------------------------------------------------------ volunteering

def my_signups(db: Session, student: StudentProfile) -> dict[str, Any]:
    rows = db.execute(
        select(VolunteerSignup, Event, BusinessProfile.name_en, BusinessProfile.name_ar)
        .join(Event, Event.id == VolunteerSignup.event_id)
        .join(BusinessProfile, BusinessProfile.id == Event.host_business_id)
        .where(VolunteerSignup.student_id == student.id)
        .order_by(Event.starts_at.desc())
    ).all()
    items = [{"id": s.id, "event_id": e.id, "event_title_en": e.title_en, "event_title_ar": e.title_ar,
              "host_name_en": hn_en, "host_name_ar": hn_ar, "starts_at": e.starts_at, "ends_at": e.ends_at,
              "location_text": e.location_text, "role_text": s.role_text, "status": s.status,
              # Hours count only once verified.
              "hours": s.hours if s.status == "attended" and s.verified_at else None,
              "verified_at": s.verified_at, "created_at": s.created_at}
             for s, e, hn_en, hn_ar in rows]
    return {"verified_hours": Decimal(badges.verified_hours(db, student.id)).quantize(Decimal("0.1")),
            "items": items}


def signup_status_subquery(student: StudentProfile):
    return (select(VolunteerSignup.status)
            .where(VolunteerSignup.event_id == Event.id, VolunteerSignup.student_id == student.id)
            .correlate(Event).scalar_subquery())

