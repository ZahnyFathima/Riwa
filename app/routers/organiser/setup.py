"""Festival editions and stamp levels."""

import uuid

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.auth.deps import organiser_user
from app.db import get_db
from app.errors import not_found
from app.models import FestivalEdition, StampTier, User
from app.schemas.organiser import EditionIn, EditionOut, EditionPatch, ReorderIn, TierIn, TierOut, TierPatch
from app.services import festivals

router = APIRouter()


@router.get("/festival-editions", response_model=list[EditionOut])
def list_editions(db: Session = Depends(get_db)):
    return festivals.list_editions(db)


@router.post("/festival-editions", response_model=EditionOut, status_code=201)
def create_edition(data: EditionIn, user: User = Depends(organiser_user), db: Session = Depends(get_db)):
    return festivals.create_edition(db, user, data.model_dump())


@router.get("/festival-editions/{edition_id}", response_model=EditionOut)
def get_edition(edition_id: uuid.UUID, db: Session = Depends(get_db)):
    ed = db.get(FestivalEdition, edition_id)
    if ed is None:
        raise not_found("festival_edition")
    return ed


@router.patch("/festival-editions/{edition_id}", response_model=EditionOut)
def update_edition(edition_id: uuid.UUID, data: EditionPatch, user: User = Depends(organiser_user),
                   db: Session = Depends(get_db)):
    return festivals.update_edition(db, user, edition_id, data.model_dump(exclude_unset=True, exclude_none=True))


@router.delete("/festival-editions/{edition_id}", status_code=204)
def delete_edition(edition_id: uuid.UUID, user: User = Depends(organiser_user), db: Session = Depends(get_db)):
    festivals.delete_edition(db, user, edition_id)
    return Response(status_code=204)


@router.post("/festival-editions/{edition_id}/set-current", response_model=EditionOut)
def set_current(edition_id: uuid.UUID, user: User = Depends(organiser_user), db: Session = Depends(get_db)):
    return festivals.set_current(db, user, edition_id)


@router.get("/tiers", response_model=list[TierOut])
def list_tiers(db: Session = Depends(get_db)):
    return festivals.list_tiers(db)


@router.post("/tiers", response_model=TierOut, status_code=201)
def create_tier(data: TierIn, user: User = Depends(organiser_user), db: Session = Depends(get_db)):
    return festivals.create_tier(db, user, data.model_dump())


@router.post("/tiers/reorder", response_model=list[TierOut])
def reorder_tiers(data: ReorderIn, user: User = Depends(organiser_user), db: Session = Depends(get_db)):
    return festivals.reorder_tiers(db, user, data.ids)


@router.get("/tiers/{tier_id}", response_model=TierOut)
def get_tier(tier_id: uuid.UUID, db: Session = Depends(get_db)):
    t = db.get(StampTier, tier_id)
    if t is None:
        raise not_found("stamp_tier")
    return t


@router.patch("/tiers/{tier_id}", response_model=TierOut)
def update_tier(tier_id: uuid.UUID, data: TierPatch, user: User = Depends(organiser_user),
                db: Session = Depends(get_db)):
    nullable = {"name_en", "name_ar", "perks_en", "perks_ar"}
    changes = {k: v for k, v in data.model_dump(exclude_unset=True).items() if v is not None or k in nullable}
    return festivals.update_tier(db, user, tier_id, changes)


@router.delete("/tiers/{tier_id}", status_code=204)
def delete_tier(tier_id: uuid.UUID, user: User = Depends(organiser_user), db: Session = Depends(get_db)):
    festivals.delete_tier(db, user, tier_id)
    return Response(status_code=204)
