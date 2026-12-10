from decimal import Decimal
from typing import Annotated, Any, Generic, TypeVar
from urllib.parse import urlparse

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.models.enums import AREAS
from app.services.common import normalize_phone

T = TypeVar("T")

# UAE bounding box; all Rawi locations are in Al Dhafra / the UAE.
LAT_RANGE = (Decimal("22.0"), Decimal("26.5"))
LNG_RANGE = (Decimal("51.0"), Decimal("56.5"))


class In(BaseModel):
    """Base for request bodies: strip strings, refuse unknown fields."""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


def _phone(v: str | None) -> str | None:
    if v is None or v == "":
        return None
    try:
        return normalize_phone(v)
    except Exception:
        raise ValueError("invalid phone number (use E.164, e.g. +971501234567)") from None


Phone = Annotated[str | None, AfterValidator(_phone)]


def _https_url(v: str | None) -> str | None:
    if v is None or v == "":
        return None
    p = urlparse(v)
    if p.scheme != "https" or not p.netloc or len(v) > 500:
        raise ValueError("must be an https:// URL")
    return v


HttpsUrl = Annotated[str | None, AfterValidator(_https_url)]


def _required_https_url(v: str) -> str:
    out = _https_url(v)
    if out is None:
        raise ValueError("must be an https:// URL")
    return out


RequiredHttpsUrl = Annotated[str, AfterValidator(_required_https_url)]


def _social(domains: tuple[str, ...]):
    def check(v: str | None) -> str | None:
        v = _https_url(v)
        if v is None:
            return None
        host = (urlparse(v).hostname or "").lower()
        if not any(host == d or host.endswith("." + d) for d in domains):
            raise ValueError(f"must be a link on {', '.join(domains)}")
        return v

    return check


InstagramUrl = Annotated[str | None, AfterValidator(_social(("instagram.com",)))]
TiktokUrl = Annotated[str | None, AfterValidator(_social(("tiktok.com",)))]
SnapchatUrl = Annotated[str | None, AfterValidator(_social(("snapchat.com",)))]


def _upload_url(v: str | None) -> str | None:
    """Image fields only accept files uploaded to Rawi (served from /uploads/...)."""
    if v is None or v == "":
        return None
    if not v.startswith("/uploads/") or ".." in v or len(v) > 200:
        raise ValueError("must be an uploaded image URL (/uploads/...)")
    return v


UploadUrl = Annotated[str | None, AfterValidator(_upload_url)]

Lat = Annotated[Decimal, Field(ge=LAT_RANGE[0], le=LAT_RANGE[1], max_digits=9, decimal_places=6)]
Lng = Annotated[Decimal, Field(ge=LNG_RANGE[0], le=LNG_RANGE[1], max_digits=9, decimal_places=6)]
Money = Annotated[Decimal, Field(ge=0, le=Decimal("99999999.99"), max_digits=10, decimal_places=2)]
Percent = Annotated[Decimal, Field(ge=0, le=100, max_digits=5, decimal_places=2)]
ShortText = Annotated[str, Field(min_length=1, max_length=200)]
LongText = Annotated[str, Field(max_length=5000)]


def require_pair(model: Any, base: str) -> None:
    """At least one of `{base}_en` / `{base}_ar` must be non-empty (brief §5)."""
    if not (getattr(model, f"{base}_en", None) or getattr(model, f"{base}_ar", None)):
        raise ValueError(f"{base}_en or {base}_ar is required")


__all__ = ["AREAS"]
