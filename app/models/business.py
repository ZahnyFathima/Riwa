import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, Integer, LargeBinary, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdTimestampMixin
from app.models.enums import AREAS, BUSINESS_CATEGORIES, str_enum


class BusinessProfile(IdTimestampMixin, Base):
    __tablename__ = "business_profiles"
    __table_args__ = (
        CheckConstraint("name_en IS NOT NULL OR name_ar IS NOT NULL", name="name_pair"),
        CheckConstraint("rating_count >= 0", name="rating_count_nonneg"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    name_en: Mapped[str | None] = mapped_column(String(200))
    name_ar: Mapped[str | None] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(str_enum(BUSINESS_CATEGORIES, "category"), nullable=False)
    story_en: Mapped[str | None] = mapped_column(Text)
    story_ar: Mapped[str | None] = mapped_column(Text)
    area: Mapped[str | None] = mapped_column(str_enum(AREAS, "area"))
    address_text: Mapped[str | None] = mapped_column(String(500))
    lat: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    lng: Mapped[Decimal | None] = mapped_column(Numeric(9, 6))
    # weekday -> [{open, close}] or the string "by_appointment"
    opening_hours: Mapped[Any | None] = mapped_column(JSONB)
    welcomes_visitors: Mapped[bool] = mapped_column(nullable=False, default=False)
    whatsapp_number: Mapped[str | None] = mapped_column(String(20))
    instagram_url: Mapped[str | None] = mapped_column(String(500))
    tiktok_url: Mapped[str | None] = mapped_column(String(500))
    snapchat_url: Mapped[str | None] = mapped_column(String(500))
    logo_url: Mapped[str | None] = mapped_column(String(500))
    cover_url: Mapped[str | None] = mapped_column(String(500))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rating_avg: Mapped[Decimal] = mapped_column(Numeric(3, 2), nullable=False, default=0)
    rating_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Product(IdTimestampMixin, Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint("name_en IS NOT NULL OR name_ar IS NOT NULL", name="name_pair"),
        CheckConstraint("price_aed >= 0", name="price_nonneg"),
    )

    business_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("business_profiles.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name_en: Mapped[str | None] = mapped_column(String(200))
    name_ar: Mapped[str | None] = mapped_column(String(200))
    description_en: Mapped[str | None] = mapped_column(Text)
    description_ar: Mapped[str | None] = mapped_column(Text)
    price_aed: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    unit: Mapped[str | None] = mapped_column(String(50))
    image_url: Mapped[str | None] = mapped_column(String(500))
    is_available: Mapped[bool] = mapped_column(nullable=False, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Stall(IdTimestampMixin, Base):
    __tablename__ = "stalls"
    __table_args__ = (UniqueConstraint("business_id", "festival_edition_id"),)

    business_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("business_profiles.id", ondelete="CASCADE"), nullable=False
    )
    festival_edition_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("festival_editions.id", ondelete="RESTRICT"), index=True, nullable=False
    )
    stall_label: Mapped[str] = mapped_column(String(50), nullable=False)
    # 32 random bytes. Never returned by any API.
    qr_secret: Mapped[bytes] = mapped_column(LargeBinary(32), nullable=False)
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)
