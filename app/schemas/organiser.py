import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import EmailStr, Field, field_validator, model_validator

from app.models.enums import FUNDING_SOURCES, REPORT_STATUSES
from app.schemas.common import In, Out, Percent, Phone, require_pair


class DecisionIn(In):
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=2000)


class EditionIn(In):
    name: str = Field(min_length=2, max_length=200)
    year: int = Field(ge=2000, le=2100)
    starts_on: date
    ends_on: date
    is_current: bool = False


class EditionPatch(In):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    year: int | None = Field(default=None, ge=2000, le=2100)
    starts_on: date | None = None
    ends_on: date | None = None


class EditionOut(Out):
    id: uuid.UUID
    name: str
    year: int
    starts_on: date
    ends_on: date
    is_current: bool


class TierIn(In):
    name_en: str | None = Field(default=None, max_length=100)
    name_ar: str | None = Field(default=None, max_length=100)
    min_stamps: int = Field(ge=0, le=10_000)
    discount_percent: Percent = Decimal(0)
    perks_en: str | None = Field(default=None, max_length=2000)
    perks_ar: str | None = Field(default=None, max_length=2000)
    sort_order: int | None = Field(default=None, ge=0, le=1000)

    @model_validator(mode="after")
    def _pair(self):
        require_pair(self, "name")
        return self


class TierPatch(In):
    name_en: str | None = Field(default=None, max_length=100)
    name_ar: str | None = Field(default=None, max_length=100)
    min_stamps: int | None = Field(default=None, ge=0, le=10_000)
    discount_percent: Percent | None = None
    perks_en: str | None = Field(default=None, max_length=2000)
    perks_ar: str | None = Field(default=None, max_length=2000)
    sort_order: int | None = Field(default=None, ge=0, le=1000)


class TierOut(Out):
    id: uuid.UUID
    name_en: str | None
    name_ar: str | None
    min_stamps: int
    discount_percent: Decimal
    perks_en: str | None
    perks_ar: str | None
    sort_order: int


class ReorderIn(In):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=100)


class UserRow(Out):
    id: uuid.UUID
    email: str
    phone: str | None
    role: str
    status: str
    status_note: str | None
    display_name: str
    open_reports: int
    flagged: bool
    created_at: datetime
    last_login_at: datetime | None


class UserStatusIn(In):
    status: Literal["suspended", "active"]
    reason: str = Field(min_length=3, max_length=2000)


class RevokeConsentIn(In):
    reason: str = Field(min_length=3, max_length=2000)


class OrganiserCreateIn(In):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    phone: Phone = None

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()


class ReportRow(Out):
    id: uuid.UUID
    reporter_user_id: uuid.UUID
    target_type: str
    target_id: uuid.UUID
    subject_user_id: uuid.UUID | None
    subject_display: str | None
    subject_open_reports: int
    flagged: bool
    reason: str
    details: str | None
    status: str
    resolved_by: uuid.UUID | None
    resolution_note: str | None
    target_snapshot: dict[str, Any] | None
    created_at: datetime


class ReportPatch(In):
    status: Literal[REPORT_STATUSES]  # type: ignore[valid-type]
    note: str | None = Field(default=None, max_length=2000)


class EarningRow(Out):
    id: uuid.UUID
    student_id: uuid.UUID
    student_name: str | None
    collaboration_id: uuid.UUID | None
    order_id: uuid.UUID | None
    type: str
    amount_aed: Decimal
    status: str
    funding_source: str | None
    paid_marked_by: uuid.UUID | None
    paid_at: datetime | None
    note: str | None
    created_at: datetime


class EarningsPage(Out):
    items: list[EarningRow]
    total: int
    page: int
    page_size: int
    totals_aed: dict[str, str]


class MarkPaidIn(In):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=500)
    funding_source: Literal[FUNDING_SOURCES]  # type: ignore[valid-type]
    note: str | None = Field(default=None, max_length=1000)


class AuditRow(Out):
    id: uuid.UUID
    actor_user_id: uuid.UUID | None
    action: str
    target_type: str
    target_id: uuid.UUID | None
    data: dict[str, Any]
    at: datetime
