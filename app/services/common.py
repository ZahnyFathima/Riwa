"""Small shared helpers: time, phones, pagination, lookups. No FastAPI imports."""

import hashlib
import hmac
import re
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.sql import Select

from app.config import get_settings
from app.errors import ApiError, not_found

DUBAI = ZoneInfo("Asia/Dubai")
T = TypeVar("T")

# ---------------------------------------------------------------- time

def now_utc() -> datetime:
    return datetime.now(UTC)


def dubai_today() -> date:
    return datetime.now(DUBAI).date()


def dubai_day_start(d: date) -> datetime:
    """The UTC instant at which Dubai date `d` begins."""
    return datetime.combine(d, time.min, tzinfo=DUBAI).astimezone(UTC)


def dubai_day_after(d: date) -> datetime:
    return dubai_day_start(d + timedelta(days=1))


def age_on(dob: date, today: date) -> int:
    return today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))


def is_minor(dob: date, today: date | None = None) -> bool:
    return age_on(dob, today or dubai_today()) < 18


# ---------------------------------------------------------------- digits & phones

# Arabic-Indic (٠-٩) and Extended Arabic-Indic / Persian (۰-۹) digits -> ASCII.
_DIGITS = {ord(c): str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")}
_DIGITS.update({ord(c): str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")})
_E164 = re.compile(r"^\+[1-9]\d{7,14}$")


def normalize_digits(s: str) -> str:
    return s.translate(_DIGITS)


def normalize_phone(raw: str) -> str:
    """Accepts Western or Arabic-Indic digits, spaces, dashes, dots, parens; returns E.164.

    Numbers without a country code are treated as UAE (+971)."""
    s = normalize_digits(raw.strip())
    s = re.sub(r"[\s\-\.\(\)‏‎]", "", s)
    if s.startswith("00"):
        s = "+" + s[2:]
    elif s.startswith("0"):
        s = "+971" + s[1:]
    elif not s.startswith("+") and s.startswith("971"):
        s = "+" + s
    elif not s.startswith("+"):
        s = "+971" + s
    if not _E164.match(s):
        raise ApiError(422, "INVALID_PHONE")
    return s


# ---------------------------------------------------------------- money

def money(value: Decimal | int | float | str) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------- hashing

def keyed_hash(value: str | None, purpose: str) -> str | None:
    """HMAC so stored IP / UA hashes can't be reversed by brute force without the secret."""
    if not value:
        return None
    key = hashlib.sha256(f"{purpose}:{get_settings().jwt_secret}".encode()).digest()
    return hmac.new(key, value.encode(), hashlib.sha256).hexdigest()


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


# ---------------------------------------------------------------- db helpers

def get_or_404(db: Session, model: type[T], id_: uuid.UUID, what: str | None = None, *, lock: bool = False) -> T:
    stmt = select(model).where(model.id == id_)  # type: ignore[attr-defined]
    if lock:
        stmt = stmt.with_for_update()
    obj = db.scalars(stmt).first()
    if obj is None:
        raise not_found(what or model.__name__)
    return obj


def paginate(
    db: Session,
    stmt: Select,
    page: int,
    page_size: int,
    transform: Callable[[Any], Any] | None = None,
    scalars: bool = True,
) -> dict[str, Any]:
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    paged = stmt.limit(page_size).offset((page - 1) * page_size)
    rows = list(db.scalars(paged).all()) if scalars else list(db.execute(paged).all())
    items = [transform(r) for r in rows] if transform else rows
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def escape_like(q: str) -> str:
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
