import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdTimestampMixin
from app.models.enums import (
    AREAS, CONSENT_STATUSES, EDUCATION_LEVELS, PLATFORMS, SKILLS, array_subset_check, str_enum,
)


class StudentProfile(IdTimestampMixin, Base):
    """`is_minor` is computed from date_of_birth (Asia/Dubai) and never stored."""

    __tablename__ = "student_profiles"
    __table_args__ = (
        CheckConstraint(array_subset_check("skills", SKILLS), name="skills_valid"),
        CheckConstraint(array_subset_check("platforms", PLATFORMS), name="platforms_valid"),
        CheckConstraint("rating_count >= 0", name="rating_count_nonneg"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    date_of_birth: Mapped[date] = mapped_column(Date, nullable=False)
    education_level: Mapped[str] = mapped_column(str_enum(EDUCATION_LEVELS, "education_level"), nullable=False)
    institution_name: Mapped[str | None] = mapped_column(String(200))
    grade_or_year: Mapped[str | None] = mapped_column(String(50))
    home_area: Mapped[str | None] = mapped_column(str_enum(AREAS, "home_area"))
    bio_en: Mapped[str | None] = mapped_column(Text)
    bio_ar: Mapped[str | None] = mapped_column(Text)
    skills: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    platforms: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    languages: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    proof_of_enrolment_url: Mapped[str | None] = mapped_column(String(500))
    rating_avg: Mapped[Decimal] = mapped_column(Numeric(3, 2), nullable=False, default=0)
    rating_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GuardianConsent(IdTimestampMixin, Base):
    __tablename__ = "guardian_consents"

    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), index=True, nullable=False
    )
    guardian_name: Mapped[str] = mapped_column(String(200), nullable=False)
    guardian_phone: Mapped[str | None] = mapped_column(String(20))
    guardian_email: Mapped[str | None] = mapped_column(String(254))
    relationship: Mapped[str] = mapped_column(String(50), nullable=False)
    token_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    token_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(str_enum(CONSENT_STATUSES, "status"), nullable=False, default="pending")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PortfolioItem(IdTimestampMixin, Base):
    __tablename__ = "portfolio_items"

    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("student_profiles.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    url: Mapped[str] = mapped_column(String(500), nullable=False)
    platform: Mapped[str | None] = mapped_column(String(32))
    thumbnail_url: Mapped[str | None] = mapped_column(String(500))
    collaboration_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("collaborations.id", ondelete="SET NULL")
    )
