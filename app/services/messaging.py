"""In-platform message threads between a business user and a student user."""

import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.errors import ApiError, not_found
from app.models import (
    BusinessProfile, Collaboration, Gig, Message, MessageThread, StudentProfile, User,
)
from app.services.audit import audit
from app.services.common import is_minor
from app.services.notifications import notify_user
from app.services.safeguarding import redact

MAX_MESSAGE_LENGTH = 2000


def create_collaboration_thread(db: Session, collab: Collaboration) -> MessageThread:
    business = db.get(BusinessProfile, collab.business_id)
    student = db.get(StudentProfile, collab.student_id)
    assert business is not None and student is not None
    thread = MessageThread(
        collaboration_id=collab.id, business_user_id=business.user_id, student_user_id=student.user_id
    )
    db.add(thread)
    return thread


def thread_for_participant(db: Session, user: User, thread_id: uuid.UUID) -> MessageThread:
    thread = db.get(MessageThread, thread_id)
    # Same 404 for "doesn't exist" and "not yours".
    if thread is None or user.id not in (thread.business_user_id, thread.student_user_id):
        raise not_found("thread")
    return thread


def list_threads(db: Session, user: User) -> list[dict]:
    threads = db.scalars(
        select(MessageThread)
        .where(or_(MessageThread.business_user_id == user.id, MessageThread.student_user_id == user.id))
        .order_by(MessageThread.updated_at.desc())
    ).all()
    out = []
    for t in threads:
        title_en = title_ar = None
        if t.collaboration_id:
            row = db.execute(
                select(Gig.title_en, Gig.title_ar)
                .join(Collaboration, Collaboration.gig_id == Gig.id)
                .where(Collaboration.id == t.collaboration_id)
            ).first()
            if row:
                title_en, title_ar = row
        business = db.scalars(select(BusinessProfile).where(BusinessProfile.user_id == t.business_user_id)).first()
        student = db.scalars(select(StudentProfile).where(StudentProfile.user_id == t.student_user_id)).first()
        last = db.scalars(
            select(Message).where(Message.thread_id == t.id).order_by(Message.created_at.desc()).limit(1)
        ).first()
        out.append({
            "id": t.id,
            "collaboration_id": t.collaboration_id,
            "application_id": t.application_id,
            "gig_title_en": title_en,
            "gig_title_ar": title_ar,
            "business_name_en": business.name_en if business else None,
            "business_name_ar": business.name_ar if business else None,
            "student_name": student.full_name if student else None,
            "last_message_at": last.created_at if last else None,
            "updated_at": t.updated_at,
        })
    return out


def post_message(db: Session, user: User, thread: MessageThread, body: str) -> Message:
    if user.status != "active":
        raise ApiError(403, "ACCOUNT_NOT_ACTIVE")
    body = (body or "").strip()
    if not body or len(body) > MAX_MESSAGE_LENGTH:
        raise ApiError(422, "INVALID_MESSAGE", max=MAX_MESSAGE_LENGTH)
    student = db.scalars(select(StudentProfile).where(StudentProfile.user_id == thread.student_user_id)).first()
    minor = bool(student and is_minor(student.date_of_birth))
    result = redact(body, minor=minor)
    msg = Message(thread_id=thread.id, sender_user_id=user.id, body=result.text, was_redacted=result.was_redacted)
    db.add(msg)
    db.flush()
    if result.was_redacted:
        # Only the kinds are logged, never the hidden contact details.
        audit(db, None, "message.redacted", "message", msg.id,
              {"thread_id": thread.id, "sender_user_id": user.id, "kinds": result.kinds, "minor": minor})
    thread.updated_at = msg.created_at
    other = thread.student_user_id if user.id == thread.business_user_id else thread.business_user_id
    notify_user(db, other, "message.new", thread_id=str(thread.id))
    db.commit()
    return msg
