"""Visitor data. Written by the future Liwa Passport app; seed-only in this build."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdTimestampMixin
from app.models.enums import BOOKING_STATUSES, FOLLOW_SOURCES, STAMP_SOURCES, str_enum


class PassportHolder(IdTimestampMixin, Base):
    __tablename__ = "passport_holders"

    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    home_country: Mapped[str | None] = mapped_column(String(2))


class Stamp(IdTimestampMixin, Base):
    __tablename__ = "stamps"
    __table_args__ = (
        CheckConstraint(
            "(source = 'stall' AND stall_id IS NOT NULL AND event_id IS NULL) OR "
            "(source = 'event' AND event_id IS NOT NULL AND stall_id IS NULL)",
            name="source_target",
        ),
        Index("uq_stamps_holder_stall", "passport_holder_id", "stall_id", unique=True,
              postgresql_where=text("source = 'stall'")),
        Index("uq_stamps_holder_event", "passport_holder_id", "event_id", unique=True,
              postgresql_where=text("source = 'event'")),
    )

    passport_holder_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("passport_holders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    business_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("business_profiles.id", ondelete="CASCADE"), index=True, nullable=False
    )
    source: Mapped[str] = mapped_column(str_enum(STAMP_SOURCES, "source"), nullable=False)
    stall_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("stalls.id", ondelete="CASCADE"), index=True)
    event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("events.id", ondelete="CASCADE"))
    festival_edition_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("festival_editions.id", ondelete="SET NULL"), index=True
    )
    stamped_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Follow(IdTimestampMixin, Base):
    __tablename__ = "follows"
    __table_args__ = (UniqueConstraint("passport_holder_id", "business_id"),)

    passport_holder_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("passport_holders.id", ondelete="CASCADE"), nullable=False
    )
    business_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("business_profiles.id", ondelete="CASCADE"), index=True, nullable=False
    )
    source: Mapped[str] = mapped_column(str_enum(FOLLOW_SOURCES, "source"), nullable=False)


class Booking(IdTimestampMixin, Base):
    __tablename__ = "bookings"
    __table_args__ = (CheckConstraint("party_size > 0", name="party_size_positive"),)

    event_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("events.id", ondelete="CASCADE"), index=True, nullable=False
    )
    passport_holder_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("passport_holders.id", ondelete="CASCADE"), index=True, nullable=False
    )
    party_size: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    tier_id_at_booking: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("stamp_tiers.id", ondelete="SET NULL")
    )
    discount_percent_applied: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=0)
    unit_price_aed: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    total_aed: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    ticket_code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(str_enum(BOOKING_STATUSES, "status"), nullable=False, default="booked")
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
