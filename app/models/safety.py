import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdTimestampMixin
from app.models.enums import (
    NOTIFY_CHANNELS, OUTBOX_STATUSES, REPORT_STATUSES, REPORT_TARGETS, str_enum,
)


class MessageThread(IdTimestampMixin, Base):
    __tablename__ = "message_threads"
    __table_args__ = (
        CheckConstraint("(application_id IS NULL) <> (collaboration_id IS NULL)", name="exactly_one_parent"),
    )

    application_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("gig_applications.id", ondelete="CASCADE"), unique=True
    )
    collaboration_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("collaborations.id", ondelete="CASCADE"), unique=True
    )
    # The two participants: the business user and the student user.
    business_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    student_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )


class Message(IdTimestampMixin, Base):
    __tablename__ = "messages"

    thread_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("message_threads.id", ondelete="CASCADE"), index=True, nullable=False
    )
    sender_user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    was_redacted: Mapped[bool] = mapped_column(nullable=False, default=False)


class Report(IdTimestampMixin, Base):
    __tablename__ = "reports"

    reporter_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    target_type: Mapped[str] = mapped_column(str_enum(REPORT_TARGETS, "target_type"), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), nullable=False)
    # The user the report is ultimately about (resolved at filing time), used for flagging.
    subject_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    reason: Mapped[str] = mapped_column(String(100), nullable=False)
    details: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(str_enum(REPORT_STATUSES, "status"), nullable=False, default="open")
    resolved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    resolution_note: Mapped[str | None] = mapped_column(Text)


class AuditLog(IdTimestampMixin, Base):
    __tablename__ = "audit_log"
    __table_args__ = (Index("ix_audit_log_target", "target_type", "target_id"),)

    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    action: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(PG_UUID(as_uuid=True))
    data: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True, nullable=False)


class NotificationOutbox(IdTimestampMixin, Base):
    __tablename__ = "notifications_outbox"
    __table_args__ = (
        CheckConstraint("user_id IS NOT NULL OR recipient IS NOT NULL", name="has_recipient"),
        Index("ix_notifications_outbox_status", "status"),
    )

    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # Phone/email for people without an account (guardians).
    recipient: Mapped[str | None] = mapped_column(String(254))
    channel: Mapped[str] = mapped_column(str_enum(NOTIFY_CHANNELS, "channel"), nullable=False)
    template_key: Mapped[str] = mapped_column(String(64), nullable=False)
    payload: Mapped[Any] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(str_enum(OUTBOX_STATUSES, "status"), nullable=False, default="pending")
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
