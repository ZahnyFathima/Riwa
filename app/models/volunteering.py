import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdTimestampMixin
from app.models.enums import BADGE_KINDS, SIGNUP_STATUSES, str_enum


class VolunteerSignup(IdTimestampMixin, Base):
    __tablename__ = "volunteer_signups"
    __table_args__ = (
        UniqueConstraint("event_id", "student_id"),
        CheckConstraint("hours IS NULL OR (hours >= 0 AND hours <= 24)", name="hours_range"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"), nullable=False)
    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), index=True, nullable=False
    )
    role_text: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(str_enum(SIGNUP_STATUSES, "status"), nullable=False, default="applied")
    hours: Mapped[Decimal | None] = mapped_column(Numeric(4, 1))
    verified_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Certificate(IdTimestampMixin, Base):
    __tablename__ = "certificates"

    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), index=True, nullable=False
    )
    total_hours: Mapped[Decimal] = mapped_column(Numeric(6, 1), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    verification_code: Mapped[str] = mapped_column(String(16), unique=True, nullable=False)
    pdf_path: Mapped[str | None] = mapped_column(String(500))


class Badge(IdTimestampMixin, Base):
    __tablename__ = "badges"
    __table_args__ = (UniqueConstraint("student_id", "kind"),)

    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(str_enum(BADGE_KINDS, "kind"), nullable=False)
    awarded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
