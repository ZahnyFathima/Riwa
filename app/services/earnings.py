"""Student payments record. Payment is recorded only: no real payouts (brief §8, §14)."""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session

from app.errors import ApiError, check_transition, not_found
from app.models import Collaboration, Earning, Order, StudentProfile, User
from app.services.audit import audit
from app.services.common import now_utc
from app.services.notifications import notify_user

EARNING_TRANSITIONS: dict[str, set[str]] = {"owed": {"paid", "void"}}


def business_scope(business_id: uuid.UUID):
    """Earnings that belong to a business: from its collaborations or its orders."""
    return or_(
        Earning.collaboration_id.in_(select(Collaboration.id).where(Collaboration.business_id == business_id)),
        Earning.order_id.in_(select(Order.id).where(Order.business_id == business_id)),
    )


def filtered(status: str | None = None, student_id: uuid.UUID | None = None, funding_source: str | None = None,
             type_: str | None = None, business_id: uuid.UUID | None = None) -> Select:
    stmt = select(Earning)
    conds = []
    if status:
        conds.append(Earning.status == status)
    if student_id:
        conds.append(Earning.student_id == student_id)
    if funding_source:
        conds.append(Earning.funding_source == funding_source)
    if type_:
        conds.append(Earning.type == type_)
    if business_id:
        conds.append(business_scope(business_id))
    if conds:
        stmt = stmt.where(and_(*conds))
    return stmt.order_by(Earning.created_at.desc())


def totals(db: Session, stmt: Select) -> dict[str, str]:
    sub = stmt.order_by(None).subquery()
    rows = db.execute(select(sub.c.status, func.coalesce(func.sum(sub.c.amount_aed), 0)).group_by(sub.c.status)).all()
    out = {"owed": Decimal("0.00"), "paid": Decimal("0.00"), "void": Decimal("0.00")}
    out.update({s: Decimal(a) for s, a in rows})
    return {k: str(v.quantize(Decimal("0.01"))) for k, v in out.items()}


def earning_rows(db: Session, earnings: list[Earning]) -> list[dict[str, Any]]:
    names = dict(db.execute(
        select(StudentProfile.id, StudentProfile.full_name)
        .where(StudentProfile.id.in_({e.student_id for e in earnings}))
    ).all()) if earnings else {}
    return [{**{c.key: getattr(e, c.key) for c in Earning.__table__.columns}, "student_name": names.get(e.student_id)}
            for e in earnings]


def mark_paid(db: Session, actor: User, ids: list[uuid.UUID], funding_source: str, note: str | None,
              business_id: uuid.UUID | None = None) -> list[Earning]:
    """All-or-nothing: every id must exist (in scope) and be `owed`."""
    unique_ids = list(dict.fromkeys(ids))
    stmt = select(Earning).where(Earning.id.in_(unique_ids)).with_for_update()
    if business_id:
        stmt = stmt.where(business_scope(business_id))
    earnings = list(db.scalars(stmt).all())
    if len(earnings) != len(unique_ids):
        raise not_found("earning")
    for e in earnings:
        check_transition(EARNING_TRANSITIONS, e.status, "paid")
    now = now_utc()
    for e in earnings:
        e.status = "paid"
        e.funding_source = funding_source
        e.paid_marked_by = actor.id
        e.paid_at = now
        if note:
            e.note = note
        audit(db, actor.id, "earning.marked_paid", "earning", e.id,
              {"amount_aed": e.amount_aed, "funding_source": funding_source, "note": note, "role": actor.role})
        student_user = db.scalar(select(StudentProfile.user_id).where(StudentProfile.id == e.student_id))
        if student_user:
            notify_user(db, student_user, "earning.paid", amount_aed=str(e.amount_aed))
    db.commit()
    return earnings


def ensure_ids(ids: list[uuid.UUID]) -> None:
    if not ids or len(ids) > 500:
        raise ApiError(422, "VALIDATION_ERROR")
