from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, Date, Index, Integer, Numeric, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdTimestampMixin


class FestivalEdition(IdTimestampMixin, Base):
    __tablename__ = "festival_editions"
    __table_args__ = (
        CheckConstraint("ends_on >= starts_on", name="dates_ordered"),
        # Only one edition can be current.
        Index("uq_festival_editions_single_current", "is_current", unique=True,
              postgresql_where=text("is_current")),
    )

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    is_current: Mapped[bool] = mapped_column(nullable=False, default=False)


class StampTier(IdTimestampMixin, Base):
    __tablename__ = "stamp_tiers"
    __table_args__ = (
        CheckConstraint("name_en IS NOT NULL OR name_ar IS NOT NULL", name="name_pair"),
        CheckConstraint("min_stamps >= 0", name="min_stamps_nonneg"),
        CheckConstraint("discount_percent >= 0 AND discount_percent <= 100", name="discount_range"),
    )

    name_en: Mapped[str | None] = mapped_column(String(100))
    name_ar: Mapped[str | None] = mapped_column(String(100))
    min_stamps: Mapped[int] = mapped_column(Integer, nullable=False)
    discount_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False, default=0)
    perks_en: Mapped[str | None] = mapped_column(Text)
    perks_ar: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
