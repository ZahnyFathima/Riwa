"""Year-round events, attendees, ticket check-in, volunteers."""

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.deps import business_active
from app.db import get_db
from app.models import Event, StudentProfile, VolunteerSignup
from app.schemas.business import CheckinIn, EventIn, EventPatch, VolunteerForBusiness, VolunteerReviewIn
from app.schemas.views import EventOut, student_for_business
from app.services import events as svc
from app.services import volunteering

router = APIRouter()


@router.get("/events", response_model=list[EventOut])
def list_events(ctx=Depends(business_active), db: Session = Depends(get_db)):
    return list(db.scalars(select(Event).where(Event.host_business_id == ctx[1].id).order_by(Event.starts_at)))


@router.post("/events", response_model=EventOut, status_code=201)
def create_event(data: EventIn, ctx=Depends(business_active), db: Session = Depends(get_db)):
    """Creates a draft. Submit it for approval; only organisers publish."""
    return svc.create_event(db, ctx[0], ctx[1], data.model_dump())


@router.get("/events/{event_id}", response_model=EventOut)
def get_event(event_id: uuid.UUID, ctx=Depends(business_active), db: Session = Depends(get_db)):
    return svc.own_event(db, ctx[1], event_id)


@router.patch("/events/{event_id}", response_model=EventOut)
def update_event(event_id: uuid.UUID, data: EventPatch, ctx=Depends(business_active), db: Session = Depends(get_db)):
    """Edit fields (editing a published event sends it back for approval), or set status
    to cancelled / completed."""
    raw = data.model_dump(exclude_unset=True)
    status = raw.pop("status", None)
    if status:
        if raw:
            from app.errors import ApiError
            raise ApiError(422, "VALIDATION_ERROR")
        return svc.change_status(db, ctx[0], ctx[1], event_id, status)
    nullable = {"title_en", "title_ar", "description_en", "description_ar", "accessibility_notes_en",
                "accessibility_notes_ar", "min_age", "min_tier_id"}
    changes = {k: v for k, v in raw.items() if v is not None or k in nullable}
    return svc.update_event(db, ctx[0], ctx[1], event_id, changes)


@router.delete("/events/{event_id}", status_code=204)
def delete_event(event_id: uuid.UUID, ctx=Depends(business_active), db: Session = Depends(get_db)):
    """Drafts only; otherwise PATCH status=cancelled."""
    svc.delete_event(db, ctx[1], event_id)
    return Response(status_code=204)


@router.post("/events/{event_id}/submit", response_model=EventOut)
def submit_event(event_id: uuid.UUID, ctx=Depends(business_active), db: Session = Depends(get_db)):
    return svc.submit_event(db, ctx[0], ctx[1], event_id)


@router.get("/events/{event_id}/attendees")
def attendees(event_id: uuid.UUID, ctx=Depends(business_active), db: Session = Depends(get_db)):
    return svc.attendees(db, ctx[1], event_id)


@router.post("/events/{event_id}/checkin")
def checkin(event_id: uuid.UUID, data: CheckinIn, ctx=Depends(business_active), db: Session = Depends(get_db)):
    """Idempotent ticket check-in (seeded bookings now; app bookings later)."""
    return svc.check_in(db, ctx[0], ctx[1], event_id, data.ticket_code)


@router.get("/events/{event_id}/volunteers", response_model=list[VolunteerForBusiness])
def volunteers(event_id: uuid.UUID, ctx=Depends(business_active), db: Session = Depends(get_db)):
    e = svc.own_event(db, ctx[1], event_id)
    rows = db.execute(select(VolunteerSignup, StudentProfile)
                      .join(StudentProfile, StudentProfile.id == VolunteerSignup.student_id)
                      .where(VolunteerSignup.event_id == e.id).order_by(VolunteerSignup.created_at)).all()
    return [VolunteerForBusiness(id=v.id, event_id=v.event_id, role_text=v.role_text, status=v.status, hours=v.hours,
                                 verified_at=v.verified_at, student=student_for_business(s)) for v, s in rows]


@router.patch("/volunteer-signups/{signup_id}")
def review_volunteer(signup_id: uuid.UUID, data: VolunteerReviewIn, ctx=Depends(business_active),
                     db: Session = Depends(get_db)):
    """approve / reject; after the event starts: attended (with hours, which verifies them) or no_show."""
    s = volunteering.review(db, ctx[0], ctx[1], signup_id, data.status, data.hours)
    return {"id": s.id, "status": s.status, "hours": s.hours, "verified_at": s.verified_at}
