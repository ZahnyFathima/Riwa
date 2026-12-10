"""Festival editions and stamp levels (organiser setup)."""

import uuid
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.errors import ApiError, not_found
from app.models import Booking, Event, FestivalEdition, Stall, Stamp, StampTier, User
from app.services.audit import audit


def current_edition(db: Session) -> FestivalEdition | None:
    return db.scalars(select(FestivalEdition).where(FestivalEdition.is_current)).first()


def list_editions(db: Session) -> list[FestivalEdition]:
    return list(db.scalars(select(FestivalEdition).order_by(FestivalEdition.starts_on.desc())).all())


def _check_dates(data: dict[str, Any]) -> None:
    if data["ends_on"] < data["starts_on"]:
        raise ApiError(422, "EVENT_DATES_INVALID")


def create_edition(db: Session, actor: User, data: dict[str, Any]) -> FestivalEdition:
    _check_dates(data)
    make_current = data.pop("is_current", False)
    ed = FestivalEdition(**data, is_current=False)
    db.add(ed)
    db.flush()
    if make_current:
        _make_current(db, ed)
    audit(db, actor.id, "festival_edition.created", "festival_edition", ed.id, data)
    db.commit()
    return ed


def update_edition(db: Session, actor: User, edition_id: uuid.UUID, data: dict[str, Any]) -> FestivalEdition:
    ed = db.get(FestivalEdition, edition_id)
    if ed is None:
        raise not_found("festival_edition")
    merged = {"starts_on": ed.starts_on, "ends_on": ed.ends_on, **data}
    _check_dates(merged)
    for k, v in data.items():
        setattr(ed, k, v)
    audit(db, actor.id, "festival_edition.updated", "festival_edition", ed.id, data)
    db.commit()
    return ed


def _make_current(db: Session, ed: FestivalEdition) -> None:
    db.execute(update(FestivalEdition).where(FestivalEdition.id != ed.id, FestivalEdition.is_current)
               .values(is_current=False))
    db.flush()
    ed.is_current = True
    db.flush()


def set_current(db: Session, actor: User, edition_id: uuid.UUID) -> FestivalEdition:
    ed = db.get(FestivalEdition, edition_id, with_for_update=True)
    if ed is None:
        raise not_found("festival_edition")
    _make_current(db, ed)
    audit(db, actor.id, "festival_edition.set_current", "festival_edition", ed.id)
    db.commit()
    return ed


def delete_edition(db: Session, actor: User, edition_id: uuid.UUID) -> None:
    ed = db.get(FestivalEdition, edition_id)
    if ed is None:
        raise not_found("festival_edition")
    in_use = db.scalar(select(Stall.id).where(Stall.festival_edition_id == ed.id).limit(1)) or db.scalar(
        select(Stamp.id).where(Stamp.festival_edition_id == ed.id).limit(1))
    if in_use:
        raise ApiError(409, "IN_USE")
    audit(db, actor.id, "festival_edition.deleted", "festival_edition", ed.id, {"name": ed.name, "year": ed.year})
    db.delete(ed)
    db.commit()


# ------------------------------------------------------------------ stamp tiers

def list_tiers(db: Session) -> list[StampTier]:
    return list(db.scalars(select(StampTier).order_by(StampTier.sort_order, StampTier.min_stamps)).all())


def create_tier(db: Session, actor: User, data: dict[str, Any]) -> StampTier:
    if data.get("sort_order") is None:
        last = db.scalar(select(StampTier.sort_order).order_by(StampTier.sort_order.desc()).limit(1))
        data["sort_order"] = (last + 1) if last is not None else 0
    tier = StampTier(**data)
    db.add(tier)
    db.flush()
    audit(db, actor.id, "stamp_tier.created", "stamp_tier", tier.id, data)
    db.commit()
    return tier


def update_tier(db: Session, actor: User, tier_id: uuid.UUID, data: dict[str, Any]) -> StampTier:
    tier = db.get(StampTier, tier_id)
    if tier is None:
        raise not_found("stamp_tier")
    for k, v in data.items():
        setattr(tier, k, v)
    if not (tier.name_en or tier.name_ar):
        raise ApiError(422, "VALIDATION_ERROR")
    audit(db, actor.id, "stamp_tier.updated", "stamp_tier", tier.id, data)
    db.commit()
    return tier


def delete_tier(db: Session, actor: User, tier_id: uuid.UUID) -> None:
    tier = db.get(StampTier, tier_id)
    if tier is None:
        raise not_found("stamp_tier")
    in_use = db.scalar(select(Event.id).where(Event.min_tier_id == tier.id).limit(1)) or db.scalar(
        select(Booking.id).where(Booking.tier_id_at_booking == tier.id).limit(1))
    if in_use:
        raise ApiError(409, "IN_USE")
    audit(db, actor.id, "stamp_tier.deleted", "stamp_tier", tier.id, {"name_en": tier.name_en})
    db.delete(tier)
    db.commit()


def reorder_tiers(db: Session, actor: User, ids: list[uuid.UUID]) -> list[StampTier]:
    tiers = {t.id: t for t in list_tiers(db)}
    if set(ids) != set(tiers.keys()) or len(ids) != len(tiers):
        raise ApiError(422, "VALIDATION_ERROR")
    for i, tid in enumerate(ids):
        tiers[tid].sort_order = i
    audit(db, actor.id, "stamp_tier.reordered", "stamp_tier", None, {"ids": ids})
    db.commit()
    return list_tiers(db)
