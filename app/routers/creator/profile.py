"""Creator profile, guardian consent, portfolio, volunteering, certificates and badges."""

import uuid

from fastapi import APIRouter, Depends, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import ratelimit
from app.auth.deps import student_active, student_any
from app.config import get_settings
from app.db import get_db
from app.models import Badge, Certificate
from app.routers.common import PageParams
from app.schemas.creator import (
    BadgeOut, CertificateOut, GuardianIn, GuardianOut, PortfolioIn, PortfolioOut, PortfolioPatch, SignupIn,
    StudentProfileIn,
)
from app.schemas.views import EventPublic, StudentSelf, student_self
from app.services import certificates as cert_svc
from app.services import consent as consent_svc
from app.services import creator as svc
from app.services import volunteering as vol_svc
from app.services.common import is_minor, paginate

router = APIRouter()


# ------------------------------------------------------------------ profile (pending accounts allowed)

@router.get("/profile", response_model=StudentSelf)
def get_profile(ctx=Depends(student_any), db: Session = Depends(get_db)):
    user, profile = ctx
    return student_self(profile, user, consent_svc.status_for(db, profile))


@router.put("/profile", response_model=StudentSelf)
def put_profile(data: StudentProfileIn, ctx=Depends(student_any), db: Session = Depends(get_db)):
    user, profile = ctx
    svc.update_profile(db, user, profile, data.model_dump())
    return student_self(profile, user, consent_svc.status_for(db, profile))


# ------------------------------------------------------------------ guardian consent (pending accounts allowed)

def _guardian_out(db: Session, profile) -> GuardianOut:
    if not is_minor(profile.date_of_birth):
        return GuardianOut(consent_required=False, status=None)
    c = consent_svc.latest(db, profile.id)
    if c is None:
        return GuardianOut(consent_required=True, status="none")
    # The student's own guardian details, as the student entered them.
    return GuardianOut(consent_required=True, status=c.status, guardian_name=c.guardian_name,
                       relationship=c.relationship, guardian_phone=c.guardian_phone, guardian_email=c.guardian_email,
                       link_expires_at=c.token_expires_at if c.status == "pending" else None,
                       decided_at=c.decided_at, requested_at=c.created_at)


@router.get("/guardian", response_model=GuardianOut)
def get_guardian(ctx=Depends(student_any), db: Session = Depends(get_db)):
    return _guardian_out(db, ctx[1])


@router.post("/guardian", response_model=GuardianOut, status_code=201)
def request_guardian_consent(data: GuardianIn, ctx=Depends(student_any), db: Session = Depends(get_db)):
    """Queues a one-time consent link to the guardian (SMS and/or email via the outbox).
    Sending again replaces a pending request; the old link stops working."""
    user, profile = ctx
    ratelimit.enforce(f"guardian:{user.id}", 5, 3600)
    consent_svc.request_consent(db, user, profile, data.guardian_name, data.relationship, data.guardian_phone,
                                data.guardian_email)
    return _guardian_out(db, profile)


# ------------------------------------------------------------------ portfolio

@router.get("/portfolio", response_model=list[PortfolioOut])
def list_portfolio(ctx=Depends(student_active), db: Session = Depends(get_db)):
    return svc.list_portfolio(db, ctx[1])


@router.post("/portfolio", response_model=PortfolioOut, status_code=201)
def create_portfolio_item(data: PortfolioIn, ctx=Depends(student_active), db: Session = Depends(get_db)):
    return svc.create_item(db, ctx[0], ctx[1], data.model_dump())


@router.get("/portfolio/{item_id}", response_model=PortfolioOut)
def get_portfolio_item(item_id: uuid.UUID, ctx=Depends(student_active), db: Session = Depends(get_db)):
    return svc.own_item(db, ctx[1], item_id)


@router.patch("/portfolio/{item_id}", response_model=PortfolioOut)
def update_portfolio_item(item_id: uuid.UUID, data: PortfolioPatch, ctx=Depends(student_active),
                          db: Session = Depends(get_db)):
    nullable = {"platform", "thumbnail_url"}
    changes = {k: v for k, v in data.model_dump(exclude_unset=True).items() if v is not None or k in nullable}
    return svc.update_item(db, ctx[0], ctx[1], item_id, changes)


@router.delete("/portfolio/{item_id}", status_code=204)
def delete_portfolio_item(item_id: uuid.UUID, ctx=Depends(student_active), db: Session = Depends(get_db)):
    svc.delete_item(db, ctx[1], item_id)
    return Response(status_code=204)


# ------------------------------------------------------------------ volunteering

@router.get("/volunteering/events")
def volunteering_events(pg: PageParams = Depends(), ctx=Depends(student_active), db: Session = Depends(get_db)):
    """Published, upcoming events with open volunteer slots."""
    from app.models import BusinessProfile

    stmt = vol_svc.open_events_stmt().add_columns(
        BusinessProfile.name_en, BusinessProfile.name_ar,
        svc.signup_status_subquery(ctx[1]).label("my_status"))

    def row(r):
        e, taken, hn_en, hn_ar, my_status = r
        return {**EventPublic.model_validate(e).model_dump(mode="json"), "host_name_en": hn_en, "host_name_ar": hn_ar,
                "volunteer_slots": e.volunteer_slots, "slots_left": e.volunteer_slots - taken,
                "my_signup_status": my_status}

    return paginate(db, stmt, pg.page, pg.page_size, transform=row, scalars=False)


@router.post("/volunteering/events/{event_id}/signup", status_code=201)
def volunteer_signup(event_id: uuid.UUID, data: SignupIn, ctx=Depends(student_active), db: Session = Depends(get_db)):
    s = vol_svc.sign_up(db, ctx[0], ctx[1], event_id, data.role_text)
    return {"id": s.id, "event_id": s.event_id, "status": s.status, "role_text": s.role_text}


@router.get("/volunteering")
def my_volunteering(ctx=Depends(student_active), db: Session = Depends(get_db)):
    """My signups; hours appear (and count) only once the host has verified attendance."""
    return svc.my_signups(db, ctx[1])


# ------------------------------------------------------------------ certificates & badges

def _cert_out(c: Certificate) -> CertificateOut:
    return CertificateOut(id=c.id, total_hours=c.total_hours, issued_at=c.issued_at,
                          verification_code=c.verification_code,
                          verify_url=f"{get_settings().app_base_url}/verify/{c.verification_code}",
                          pdf_url=f"/api/v1/creator/certificates/{c.id}/pdf")


@router.post("/certificates", response_model=CertificateOut, status_code=201)
def issue_certificate(response: Response, ctx=Depends(student_active), db: Session = Depends(get_db)):
    """Certificate of all verified hours so far. If nothing changed since the last one, that one is returned (200)."""
    ratelimit.enforce(f"cert:{ctx[0].id}", 10, 3600)
    cert, created = cert_svc.issue(db, ctx[1])
    if not created:
        response.status_code = 200
    return _cert_out(cert)


@router.get("/certificates", response_model=list[CertificateOut])
def list_certificates(ctx=Depends(student_active), db: Session = Depends(get_db)):
    certs = db.scalars(select(Certificate).where(Certificate.student_id == ctx[1].id)
                       .order_by(Certificate.issued_at.desc())).all()
    return [_cert_out(c) for c in certs]


@router.get("/certificates/{cert_id}/pdf")
def certificate_pdf(cert_id: uuid.UUID, ctx=Depends(student_active), db: Session = Depends(get_db)):
    cert = cert_svc.for_student(db, ctx[1], cert_id)
    path = cert_svc.ensure_pdf(db, cert)
    return FileResponse(path, media_type="application/pdf", filename=f"rawi-certificate-{cert.verification_code}.pdf",
                        headers={"Cache-Control": "private, no-store"})


@router.get("/badges", response_model=list[BadgeOut])
def list_badges(ctx=Depends(student_active), db: Session = Depends(get_db)):
    return db.scalars(select(Badge).where(Badge.student_id == ctx[1].id).order_by(Badge.awarded_at)).all()
