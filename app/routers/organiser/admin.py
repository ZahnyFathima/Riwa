"""Users, organisers, reports, payments record, audit log."""

import uuid
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.auth.deps import organiser_user
from app.db import get_db
from app.models import (
    AuditLog, BusinessProfile, ContentPost, Event, Gig, Message, Report, StudentProfile, User,
)
from app.models.enums import EARNING_STATUSES, EARNING_TYPES, FUNDING_SOURCES, REPORT_STATUSES, ROLES, USER_STATUSES
from app.routers.common import PageParams
from app.schemas.auth import UserMe
from app.schemas.common import Page
from app.schemas.organiser import (
    AuditRow, EarningsPage, MarkPaidIn, OrganiserCreateIn, ReportPatch, ReportRow, UserRow, UserStatusIn,
)
from app.services import earnings as earnings_svc
from app.services import reports as reports_svc
from app.services import users_admin
from app.services.common import dubai_day_after, dubai_day_start, paginate

router = APIRouter()


# ------------------------------------------------------------------ users

@router.get("/users", response_model=Page[UserRow])
def list_users(role: Literal[ROLES] | None = None, status: Literal[USER_STATUSES] | None = None,  # type: ignore[valid-type]
               q: str | None = Query(default=None, max_length=100), pg: PageParams = Depends(),
               db: Session = Depends(get_db)):
    return paginate(db, users_admin.list_users_stmt(role, status, q), pg.page, pg.page_size,
                    transform=users_admin.user_row, scalars=False)


@router.patch("/users/{user_id}", response_model=UserMe)
def change_user_status(user_id: uuid.UUID, data: UserStatusIn, user: User = Depends(organiser_user),
                       db: Session = Depends(get_db)):
    return users_admin.change_status(db, user, user_id, data.status, data.reason)


@router.post("/organisers", response_model=UserMe, status_code=201)
def create_organiser(data: OrganiserCreateIn, user: User = Depends(organiser_user), db: Session = Depends(get_db)):
    return users_admin.create_organiser(db, user, data.email, data.password, data.phone)


# ------------------------------------------------------------------ reports

def _display(db: Session, user_id: uuid.UUID | None) -> str | None:
    if user_id is None:
        return None
    name = db.scalar(select(BusinessProfile.name_en).where(BusinessProfile.user_id == user_id)) or db.scalar(
        select(StudentProfile.full_name).where(StudentProfile.user_id == user_id))
    return name or db.scalar(select(User.email).where(User.id == user_id))


def _snapshot(db: Session, r: Report) -> dict[str, Any] | None:
    if r.target_type == "message":
        m = db.get(Message, r.target_id)
        return {"thread_id": str(m.thread_id), "sender_user_id": str(m.sender_user_id), "body": m.body,
                "was_redacted": m.was_redacted} if m else None
    if r.target_type == "user":
        u = db.get(User, r.target_id)
        return {"email": u.email, "role": u.role, "status": u.status} if u else None
    if r.target_type == "gig":
        g = db.get(Gig, r.target_id)
        return {"title_en": g.title_en, "title_ar": g.title_ar, "status": g.status} if g else None
    if r.target_type == "event":
        e = db.get(Event, r.target_id)
        return {"title_en": e.title_en, "title_ar": e.title_ar, "status": e.status} if e else None
    if r.target_type == "content_post":
        c = db.get(ContentPost, r.target_id)
        return {"url": c.url, "platform": c.platform} if c else None
    return None


@router.get("/reports", response_model=Page[ReportRow])
def list_reports(status: Literal[REPORT_STATUSES] | None = None, pg: PageParams = Depends(),  # type: ignore[valid-type]
                 db: Session = Depends(get_db)):
    """Reports about flagged users (3+ unresolved reports) come first. Nobody is auto-suspended."""
    counts = reports_svc.open_counts_subquery()
    open_reports = func.coalesce(counts.c.open_reports, 0)
    stmt = (select(Report, open_reports.label("open_reports"))
            .outerjoin(counts, counts.c.uid == Report.subject_user_id)
            .order_by(case((open_reports >= reports_svc.FLAG_THRESHOLD, 0), else_=1),
                      case((Report.status.in_(reports_svc.UNRESOLVED), 0), else_=1), Report.created_at.desc()))
    if status:
        stmt = stmt.where(Report.status == status)

    def row(r):
        report, n = r
        return {**{c.key: getattr(report, c.key) for c in Report.__table__.columns},
                "subject_display": _display(db, report.subject_user_id), "subject_open_reports": n,
                "flagged": n >= reports_svc.FLAG_THRESHOLD, "target_snapshot": _snapshot(db, report)}

    return paginate(db, stmt, pg.page, pg.page_size, transform=row, scalars=False)


@router.patch("/reports/{report_id}")
def update_report(report_id: uuid.UUID, data: ReportPatch, user: User = Depends(organiser_user),
                  db: Session = Depends(get_db)):
    r = reports_svc.update_report(db, user, report_id, data.status, data.note)
    return {"id": r.id, "status": r.status, "resolution_note": r.resolution_note}


# ------------------------------------------------------------------ earnings

@router.get("/earnings", response_model=EarningsPage)
def list_earnings(status: Literal[EARNING_STATUSES] | None = None,  # type: ignore[valid-type]
                  student_id: uuid.UUID | None = None,
                  funding_source: Literal[FUNDING_SOURCES] | None = None,  # type: ignore[valid-type]
                  type: Literal[EARNING_TYPES] | None = None,  # type: ignore[valid-type]
                  pg: PageParams = Depends(), db: Session = Depends(get_db)):
    stmt = earnings_svc.filtered(status, student_id, funding_source, type)
    page = paginate(db, stmt, pg.page, pg.page_size)
    page["items"] = earnings_svc.earning_rows(db, page["items"])
    page["totals_aed"] = earnings_svc.totals(db, stmt)
    return page


@router.post("/earnings/mark-paid")
def mark_paid(data: MarkPaidIn, user: User = Depends(organiser_user), db: Session = Depends(get_db)):
    """Record a payout (e.g. committee-funded). Nothing is actually paid by the system."""
    paid = earnings_svc.mark_paid(db, user, data.ids, data.funding_source, data.note)
    return {"marked_paid": [e.id for e in paid]}


# ------------------------------------------------------------------ audit log

@router.get("/audit-log", response_model=Page[AuditRow])
def audit_log(action: str | None = Query(default=None, max_length=64), actor_user_id: uuid.UUID | None = None,
              target_type: str | None = Query(default=None, max_length=32), target_id: uuid.UUID | None = None,
              from_: date | None = Query(default=None, alias="from"), to: date | None = None,
              pg: PageParams = Depends(), db: Session = Depends(get_db)):
    conds = []
    if action:
        conds.append(AuditLog.action == action)
    if actor_user_id:
        conds.append(AuditLog.actor_user_id == actor_user_id)
    if target_type:
        conds.append(AuditLog.target_type == target_type)
    if target_id:
        conds.append(AuditLog.target_id == target_id)
    if from_:
        conds.append(AuditLog.at >= dubai_day_start(from_))
    if to:
        conds.append(AuditLog.at < dubai_day_after(to))
    stmt = select(AuditLog).order_by(AuditLog.at.desc())
    if conds:
        stmt = stmt.where(and_(*conds))
    return paginate(db, stmt, pg.page, pg.page_size)
