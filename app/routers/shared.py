"""Shared endpoints for any logged-in user: threads, messages, reports."""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import ratelimit
from app.auth.deps import active_user, get_current_user
from app.db import get_db
from app.models import Message, User
from app.models.enums import REPORT_TARGETS
from app.routers.common import PageParams
from app.schemas.common import In, Out, Page
from app.services import messaging, reports
from app.services.common import paginate

router = APIRouter(prefix="/api/v1", tags=["shared"])


class ThreadOut(Out):
    id: uuid.UUID
    collaboration_id: uuid.UUID | None
    application_id: uuid.UUID | None
    gig_title_en: str | None
    gig_title_ar: str | None
    business_name_en: str | None
    business_name_ar: str | None
    student_name: str | None
    last_message_at: datetime | None
    updated_at: datetime


class MessageIn(In):
    body: str = Field(min_length=1, max_length=messaging.MAX_MESSAGE_LENGTH)


class MessageOut(Out):
    id: uuid.UUID
    thread_id: uuid.UUID
    sender_user_id: uuid.UUID
    body: str
    was_redacted: bool
    created_at: datetime


class ReportIn(In):
    target_type: Literal[REPORT_TARGETS]  # type: ignore[valid-type]
    target_id: uuid.UUID
    reason: str = Field(min_length=2, max_length=100)
    details: str | None = Field(default=None, max_length=2000)


class ReportFiledOut(Out):
    id: uuid.UUID
    status: str
    created_at: datetime


@router.get("/threads", response_model=list[ThreadOut])
def list_threads(user: User = Depends(active_user), db: Session = Depends(get_db)):
    return messaging.list_threads(db, user)


@router.get("/threads/{thread_id}/messages", response_model=Page[MessageOut])
def list_messages(thread_id: uuid.UUID, pg: PageParams = Depends(), user: User = Depends(active_user),
                  db: Session = Depends(get_db)):
    thread = messaging.thread_for_participant(db, user, thread_id)
    stmt = select(Message).where(Message.thread_id == thread.id).order_by(Message.created_at.desc())
    return paginate(db, stmt, pg.page, pg.page_size)


@router.post("/threads/{thread_id}/messages", response_model=MessageOut, status_code=201)
def post_message(thread_id: uuid.UUID, data: MessageIn, user: User = Depends(active_user),
                 db: Session = Depends(get_db)):
    ratelimit.enforce(f"msg:{user.id}", 30, 60)
    thread = messaging.thread_for_participant(db, user, thread_id)
    return messaging.post_message(db, user, thread, data.body)


@router.post("/reports", response_model=ReportFiledOut, status_code=201)
def file_report(data: ReportIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ratelimit.enforce(f"report:{user.id}", 10, 3600)
    return reports.file_report(db, user, data.target_type, data.target_id, data.reason, data.details)
