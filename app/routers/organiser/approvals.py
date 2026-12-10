import uuid
from typing import Literal

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth.deps import organiser_user
from app.db import get_db
from app.errors import ApiError
from app.models import User
from app.schemas.organiser import DecisionIn, RevokeConsentIn
from app.schemas.views import business_for_organiser, event_out, student_for_organiser
from app.services import approvals, consent

router = APIRouter()


@router.get("/approvals")
def list_approvals(type: Literal["business", "student", "event"], db: Session = Depends(get_db)):
    """Pending items. Minors show their consent status; `can_approve` is false until consent is approved."""
    if type == "business":
        return [business_for_organiser(p, u) for p, u in approvals.pending_businesses(db)]
    if type == "student":
        return [student_for_organiser(p, u, consent.latest(db, p.id)) for p, u in approvals.pending_students(db)]
    return [event_out(e) for e in approvals.pending_events(db)]


@router.post("/approvals/{type}/{item_id}")
def decide(type: Literal["business", "student", "event"], item_id: uuid.UUID, data: DecisionIn,
           user: User = Depends(organiser_user), db: Session = Depends(get_db)):
    """`item_id` is the user id for business/student approvals and the event id for events."""
    if type == "business":
        u = approvals.decide_business(db, user, item_id, data.decision, data.note)
        return {"id": u.id, "status": u.status}
    if type == "student":
        u = approvals.decide_student(db, user, item_id, data.decision, data.note)
        return {"id": u.id, "status": u.status}
    e = approvals.decide_event(db, user, item_id, data.decision, data.note)
    return event_out(e)


@router.post("/students/{student_id}/revoke-consent")
def revoke_consent(student_id: uuid.UUID, data: RevokeConsentIn, user: User = Depends(organiser_user),
                   db: Session = Depends(get_db)):
    """Guardian withdrew consent (e.g. by contacting the committee). The student returns to
    `pending` and their open applications are withdrawn."""
    student = consent.get_student_or_404(db, student_id)
    c = consent.revoke(db, user, student, data.reason)
    if c is None:  # pragma: no cover
        raise ApiError(500, "INTERNAL_ERROR")
    return {"student_id": student.id, "consent_status": c.status}
