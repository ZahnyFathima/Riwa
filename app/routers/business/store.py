"""Business profile, products, orders, stalls/QR, codes, results, earnings."""

import uuid
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import ratelimit
from app.auth.deps import business_active, business_any
from app.db import get_db
from app.models import Order, Stall
from app.models.enums import EARNING_STATUSES, ORDER_STATUSES
from app.routers.common import PageParams
from app.schemas.business import (
    MarkPaidIn, OrderOut, OrderStatusIn, ProductIn, ProductOut, ProductPatch, ProfileIn, QrOut, ReorderIn, StallIn,
    StallOut,
)
from app.schemas.common import Page
from app.schemas.organiser import EarningsPage
from app.schemas.views import BusinessSelf, business_self
from app.services import attribution
from app.services import business as svc
from app.services import earnings as earnings_svc
from app.services.common import paginate

router = APIRouter()


# ------------------------------------------------------------------ profile (pending accounts allowed)

@router.get("/profile", response_model=BusinessSelf)
def get_profile(ctx=Depends(business_any)):
    user, profile = ctx
    return business_self(profile, user)


@router.put("/profile", response_model=BusinessSelf)
def put_profile(data: ProfileIn, ctx=Depends(business_any), db: Session = Depends(get_db)):
    user, profile = ctx
    svc.update_profile(db, user, profile, data.model_dump())
    return business_self(profile, user)


# ------------------------------------------------------------------ products

@router.get("/products", response_model=list[ProductOut])
def list_products(ctx=Depends(business_active), db: Session = Depends(get_db)):
    return svc.list_products(db, ctx[1])


@router.post("/products", response_model=ProductOut, status_code=201)
def create_product(data: ProductIn, ctx=Depends(business_active), db: Session = Depends(get_db)):
    return svc.create_product(db, ctx[0], ctx[1], data.model_dump())


@router.post("/products/reorder", response_model=list[ProductOut])
def reorder_products(data: ReorderIn, ctx=Depends(business_active), db: Session = Depends(get_db)):
    return svc.reorder_products(db, ctx[1], data.ids)


@router.get("/products/{product_id}", response_model=ProductOut)
def get_product(product_id: uuid.UUID, ctx=Depends(business_active), db: Session = Depends(get_db)):
    return svc.own_product(db, ctx[1], product_id)


@router.patch("/products/{product_id}", response_model=ProductOut)
def update_product(product_id: uuid.UUID, data: ProductPatch, ctx=Depends(business_active),
                   db: Session = Depends(get_db)):
    nullable = {"name_en", "name_ar", "description_en", "description_ar", "unit", "image_url"}
    changes = {k: v for k, v in data.model_dump(exclude_unset=True).items() if v is not None or k in nullable}
    return svc.update_product(db, ctx[0], ctx[1], product_id, changes)


@router.delete("/products/{product_id}", status_code=204)
def delete_product(product_id: uuid.UUID, ctx=Depends(business_active), db: Session = Depends(get_db)):
    svc.delete_product(db, ctx[1], product_id)
    return Response(status_code=204)


# ------------------------------------------------------------------ orders

@router.get("/orders", response_model=Page[OrderOut])
def list_orders(status: Literal[ORDER_STATUSES] | None = None, pg: PageParams = Depends(),  # type: ignore[valid-type]
                ctx=Depends(business_active), db: Session = Depends(get_db)):
    stmt = select(Order).where(Order.business_id == ctx[1].id).order_by(Order.created_at.desc())
    if status:
        stmt = stmt.where(Order.status == status)
    return paginate(db, stmt, pg.page, pg.page_size)


@router.patch("/orders/{order_id}", response_model=OrderOut)
def update_order(order_id: uuid.UUID, data: OrderStatusIn, ctx=Depends(business_active),
                 db: Session = Depends(get_db)):
    """Confirm (creates the creator's commission), fulfil, or cancel (voids an owed commission)."""
    return attribution.change_order_status(db, ctx[0], ctx[1], order_id, data.status)


# ------------------------------------------------------------------ stalls

@router.post("/stalls", response_model=StallOut, status_code=201)
def register_stall(data: StallIn, ctx=Depends(business_active), db: Session = Depends(get_db)):
    """Register a stall at the current festival edition."""
    return svc.register_stall(db, ctx[0], ctx[1], data.stall_label)


@router.get("/stalls", response_model=list[StallOut])
def list_stalls(ctx=Depends(business_active), db: Session = Depends(get_db)):
    return list(db.scalars(select(Stall).where(Stall.business_id == ctx[1].id).order_by(Stall.created_at.desc())))


@router.get("/stalls/{stall_id}/qr/current", response_model=QrOut)
def current_qr(stall_id: uuid.UUID, ctx=Depends(business_active), db: Session = Depends(get_db)):
    """The rotating token for the stall's QR display screen (poll every few seconds)."""
    ratelimit.enforce(f"qr:{ctx[0].id}", 120, 60)
    return svc.current_qr(db, ctx[1], stall_id)


# ------------------------------------------------------------------ codes, stats, earnings

@router.get("/codes")
def list_codes(ctx=Depends(business_active), db: Session = Depends(get_db)):
    return svc.codes_for_business(db, ctx[1])


@router.get("/stats")
def stats(from_: date | None = Query(default=None, alias="from"), to: date | None = None,
          ctx=Depends(business_active), db: Session = Depends(get_db)):
    return svc.stats(db, ctx[1], from_, to)


@router.get("/earnings", response_model=EarningsPage)
def list_earnings(status: Literal[EARNING_STATUSES] | None = None, pg: PageParams = Depends(),  # type: ignore[valid-type]
                  ctx=Depends(business_active), db: Session = Depends(get_db)):
    """Earnings owed to students from this business's collaborations and orders."""
    stmt = earnings_svc.filtered(status=status, business_id=ctx[1].id)
    page = paginate(db, stmt, pg.page, pg.page_size)
    page["items"] = earnings_svc.earning_rows(db, page["items"])
    page["totals_aed"] = earnings_svc.totals(db, stmt)
    return page


@router.post("/earnings/mark-paid")
def mark_paid(data: MarkPaidIn, ctx=Depends(business_active), db: Session = Depends(get_db)):
    """Record that the business paid these earnings itself. Only its own earnings; nothing is paid out."""
    paid = earnings_svc.mark_paid(db, ctx[0], data.ids, data.funding_source, data.note, business_id=ctx[1].id)
    return {"marked_paid": [e.id for e in paid]}


__all__ = ["uuid"]
