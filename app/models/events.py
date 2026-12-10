import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdTimestampMixin
from app.models.enums import AREAS, EVENT_STATUSES, EVENT_TYPES, INTERESTS, array_subset_check, str_enum


class Event(IdTimestampMixin, Base):
    __tablename__ = "events"
    __table_args__ = (
        CheckConstraint("title_en IS NOT NULL OR title_ar IS NOT NULL", name="title_pair"),
        CheckConstraint("ends_at > starts_at", name="times_ordered"),
        CheckConstraint("duration_minutes > 0", name="duration_positive"),
        CheckConstraint("capacity > 0", name="capacity_positive"),
        CheckConstraint("base_price_aed >= 0", name="price_nonneg"),
        CheckConstraint("volunteer_slots >= 0", name="volunteer_slots_nonneg"),
        CheckConstraint("min_age IS NULL OR (min_age >= 0 AND min_age <= 99)", name="min_age_range"),
        CheckConstraint(array_subset_check("interests", INTERESTS), name="interests_valid"),
    )

    host_business_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("business_profiles.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title_en: Mapped[str | None] = mapped_column(String(200))
    title_ar: Mapped[str | None] = mapped_column(String(200))
    description_en: Mapped[str | None] = mapped_column(Text)
    description_ar: Mapped[str | None] = mapped_column(Text)
    type: Mapped[str] = mapped_column(str_enum(EVENT_TYPES, "type"), nullable=False)
    interests: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    area: Mapped[str] = mapped_column(str_enum(AREAS, "area"), nullable=False)
    location_text: Mapped[str] = mapped_column(String(500), nullable=False)
    lat: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    lng: Mapped[Decimal] = mapped_column(Numeric(9, 6), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)
    base_price_aed: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=0)
    family_friendly: Mapped[bool] = mapped_column(nullable=False, default=False)
    min_age: Mapped[int | None] = mapped_column(Integer)
    accessibility_notes_en: Mapped[str | None] = mapped_column(Text)
    accessibility_notes_ar: Mapped[str | None] = mapped_column(Text)
    min_tier_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stamp_tiers.id", ondelete="SET NULL"))
    gives_stamp: Mapped[bool] = mapped_column(nullable=False, default=True)
    volunteer_slots: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(str_enum(EVENT_STATUSES, "status"), nullable=False, default="draft")
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    rejection_note: Mapped[str | None] = mapped_column(Text)
