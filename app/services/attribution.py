"""Creator codes, /r/{code} visits, public orders and commission (brief §8)."""

import re
import secrets
import unicodedata
import uuid
from decimal import Decimal
from typing import Any
from urllib.parse import quote

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.errors import ApiError, check_transition, not_found
from app.models import (
    BusinessProfile, CodeVisit, Collaboration, CreatorCode, Earning, Order, Product, StudentProfile, User,
)
from app.services.audit import audit
from app.services.common import is_minor, keyed_hash, money, now_utc
from app.services.notifications import notify_user

REF_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O/1/I/L
REF_COOKIE = "rawi_ref"
REF_COOKIE_DAYS = 30

ORDER_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"confirmed", "cancelled"},
    "confirmed": {"fulfilled", "cancelled"},
}


# ------------------------------------------------------------------ codes

def _ascii_slug(text: str | None, max_len: int) -> str:
    if not text:
        return ""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    words = re.findall(r"[A-Za-z0-9]+", ascii_text)
    return "".join(words).upper()[:max_len]


def make_code_string(student: StudentProfile, business: BusinessProfile) -> str:
    """e.g. SARA-NAKHEEL7. For minors the student's name is left out (RAWI-NAKHEEL42)."""
    first = _ascii_slug((student.full_name or "").split(" ")[0], 10)
    if is_minor(student.date_of_birth) or not first:
        first = "RAWI"
    biz = _ascii_slug(business.name_en, 10) or "SHOP"
    return f"{first}-{biz}{secrets.randbelow(90) + 10}"


def get_or_create_code(db: Session, student: StudentProfile, business: BusinessProfile,
                       collaboration: Collaboration | None, commission_percent: Decimal) -> CreatorCode:
    """One code per (student, business). Reused across gigs; takes the latest gig's commission."""
    existing = db.scalars(
        select(CreatorCode).where(CreatorCode.student_id == student.id, CreatorCode.business_id == business.id)
        .with_for_update()
    ).first()
    if existing:
        existing.collaboration_id = collaboration.id if collaboration else existing.collaboration_id
        existing.commission_percent = commission_percent
        existing.is_active = True
        return existing
    for _ in range(20):
        code = make_code_string(student, business)
        if db.scalar(select(CreatorCode.id).where(CreatorCode.code == code)) is None:
            break
    else:  # pragma: no cover - astronomically unlikely
        code = f"RAWI-{secrets.token_hex(4).upper()}"
    cc = CreatorCode(code=code, student_id=student.id, business_id=business.id,
                     collaboration_id=collaboration.id if collaboration else None,
                     commission_percent=commission_percent)
    db.add(cc)
    db.flush()
    return cc


def normalize_code(code: str | None) -> str | None:
    if not code:
        return None
    code = code.strip().upper()
    return code if re.fullmatch(r"[A-Z0-9-]{4,40}", code) else None


def record_visit(db: Session, code: str, user_agent: str | None, ip: str | None) -> CreatorCode | None:
    """GET /r/{code}: log a visit (hashes only). Returns the active code or None."""
    normalized = normalize_code(code)
    if normalized is None:
        return None
    cc = db.scalars(select(CreatorCode).where(CreatorCode.code == normalized, CreatorCode.is_active)).first()
    if cc is None:
        return None
    business_active = db.scalar(
        select(User.status).join(BusinessProfile, BusinessProfile.user_id == User.id)
        .where(BusinessProfile.id == cc.business_id)
    )
    if business_active != "active":
        return None
    db.add(CodeVisit(creator_code_id=cc.id, visited_at=now_utc(),
                     ua_hash=keyed_hash(user_agent, "ua"), ip_hash=keyed_hash(ip, "ip")))
    db.commit()
    return cc


# ------------------------------------------------------------------ orders

def _new_reference(db: Session) -> str:
    for length in (4, 4, 4, 4, 4, 6, 6, 8):
        ref = "RW-" + "".join(secrets.choice(REF_ALPHABET) for _ in range(length))
        if db.scalar(select(Order.id).where(Order.reference == ref)) is None:
            return ref
    raise ApiError(503, "INTERNAL_ERROR")  # pragma: no cover


def active_business_or_404(db: Session, business_id: uuid.UUID) -> BusinessProfile:
    row = db.execute(
        select(BusinessProfile, User.status)
        .join(User, User.id == BusinessProfile.user_id)
        .where(BusinessProfile.id == business_id)
    ).first()
    if row is None or row[1] != "active":
        raise not_found("business")
    return row[0]


def create_order(db: Session, business_id: uuid.UUID, customer_name: str, customer_phone: str,
                 items: list[dict[str, Any]], channel: str, body_code: str | None,
                 cookie_code: str | None) -> tuple[Order, str | None]:
    business = active_business_or_404(db, business_id)

    # Merge duplicate lines; prices always come from the database, never the client.
    qty_by_product: dict[uuid.UUID, int] = {}
    for line in items:
        qty_by_product[line["product_id"]] = qty_by_product.get(line["product_id"], 0) + int(line["qty"])
    products = {
        p.id: p for p in db.scalars(
            select(Product).where(Product.id.in_(qty_by_product.keys()), Product.business_id == business.id)
        ).all()
    }
    order_items = []
    total = Decimal("0")
    for pid, qty in qty_by_product.items():
        p = products.get(pid)
        if p is None or not p.is_available:
            raise ApiError(422, "PRODUCT_UNAVAILABLE")
        if qty > 100:
            raise ApiError(422, "VALIDATION_ERROR")
        line_total = money(p.price_aed * qty)
        total += line_total
        order_items.append({"product_id": str(p.id), "name": p.name_en or p.name_ar, "name_ar": p.name_ar,
                            "qty": qty, "unit_price": str(money(p.price_aed))})

    # Body code first, then the rawi_ref cookie. A code from another business is ignored.
    code_obj = None
    for candidate in (normalize_code(body_code), normalize_code(cookie_code)):
        if candidate is None:
            continue
        cc = db.scalars(select(CreatorCode).where(CreatorCode.code == candidate, CreatorCode.is_active)).first()
        if cc is not None and cc.business_id == business.id:
            code_obj = cc
            break

    order = Order(business_id=business.id, customer_name=customer_name, customer_phone=customer_phone,
                  items=order_items, total_aed=money(total), creator_code_id=code_obj.id if code_obj else None,
                  channel=channel, status="pending", reference=_new_reference(db))
    db.add(order)
    db.flush()
    notify_user(db, business.user_id, "order.new", order_id=str(order.id), reference=order.reference)
    db.commit()
    return order, whatsapp_url(business, order, code_obj)


def whatsapp_url(business: BusinessProfile, order: Order, code: CreatorCode | None) -> str | None:
    if not business.whatsapp_number:
        return None
    lines = [f"New Rawi order {order.reference}"]
    for it in order.items:
        lines.append(f"- {it['qty']} x {it['name']} @ {it['unit_price']} AED")
    lines.append(f"Total: {money(order.total_aed)} AED")
    lines.append(f"Name: {order.customer_name}")
    if code:
        lines.append(f"Creator code: {code.code}")
    number = business.whatsapp_number.lstrip("+")
    return f"https://wa.me/{number}?text={quote(chr(10).join(lines), safe='')}"


def change_order_status(db: Session, actor: User, business: BusinessProfile, order_id: uuid.UUID,
                        target: str) -> Order:
    """Confirm / fulfil / cancel in one transaction, with commission creation or voiding."""
    order = db.scalars(select(Order).where(Order.id == order_id).with_for_update()).first()
    if order is None or order.business_id != business.id:
        raise not_found("order")
    previous = order.status
    check_transition(ORDER_TRANSITIONS, previous, target)
    order.status = target

    if target == "confirmed":
        order.confirmed_at = now_utc()
        if order.creator_code_id:
            cc = db.get(CreatorCode, order.creator_code_id)
            if cc is not None:
                amount = money(order.total_aed * cc.commission_percent / Decimal(100))
                if amount > 0:
                    db.add(Earning(student_id=cc.student_id, collaboration_id=cc.collaboration_id,
                                   order_id=order.id, type="commission", amount_aed=amount, status="owed"))
                    student_user = db.scalar(select(StudentProfile.user_id).where(StudentProfile.id == cc.student_id))
                    if student_user:
                        notify_user(db, student_user, "earning.commission", amount_aed=str(amount),
                                    reference=order.reference)
    elif target == "cancelled" and previous == "confirmed":
        db.execute(
            update(Earning)
            .where(Earning.order_id == order.id, Earning.type == "commission", Earning.status == "owed")
            .values(status="void", note="order cancelled")
        )
    audit(db, actor.id, f"order.{target}", "order", order.id, {"from": previous, "reference": order.reference})
    db.commit()
    return order
