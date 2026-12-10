import uuid
from datetime import date, datetime
from typing import Literal

import email_validator
from pydantic import EmailStr, Field, field_validator, model_validator

from app.models.enums import BUSINESS_CATEGORIES, EDUCATION_LEVELS
from app.schemas.common import In, Out, Phone, require_pair

# The demo accounts use @rawi.test (brief §12); allow the reserved "test" TLD.
if "test" in email_validator.SPECIAL_USE_DOMAIN_NAMES:
    email_validator.SPECIAL_USE_DOMAIN_NAMES.remove("test")

BusinessCategory = Literal[BUSINESS_CATEGORIES]  # type: ignore[valid-type]
EducationLevel = Literal[EDUCATION_LEVELS]  # type: ignore[valid-type]


class BusinessSignup(In):
    name_en: str | None = Field(default=None, max_length=200)
    name_ar: str | None = Field(default=None, max_length=200)
    category: BusinessCategory

    @model_validator(mode="after")
    def _pair(self):
        require_pair(self, "name")
        return self


class StudentSignup(In):
    full_name: str = Field(min_length=2, max_length=200)
    date_of_birth: date
    education_level: EducationLevel


class RegisterIn(In):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    phone: Phone = None
    preferred_lang: Literal["en", "ar"] = "en"
    role: Literal["business", "student"]
    business: BusinessSignup | None = None
    student: StudentSignup | None = None

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()

    @model_validator(mode="after")
    def _profile_for_role(self):
        if self.role == "business" and self.business is None:
            raise ValueError("business details are required to register a business")
        if self.role == "student" and self.student is None:
            raise ValueError("student details are required to register a student")
        if self.role == "business" and self.student is not None or self.role == "student" and self.business is not None:
            raise ValueError("send only the profile that matches the role")
        return self


class LoginIn(In):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()


class RefreshIn(In):
    refresh_token: str | None = Field(default=None, max_length=200)


class UserMe(Out):
    id: uuid.UUID
    email: str
    phone: str | None
    role: str
    status: str
    status_note: str | None
    preferred_lang: str
    last_login_at: datetime | None
    created_at: datetime


class TokenOut(Out):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    refresh_token: str
    user: UserMe


class MePatch(In):
    phone: Phone = None
    preferred_lang: Literal["en", "ar"] | None = None
    current_password: str | None = Field(default=None, max_length=128)
    new_password: str | None = Field(default=None, min_length=8, max_length=128)

    @model_validator(mode="after")
    def _pw(self):
        if self.new_password and not self.current_password:
            raise ValueError("current_password is required to set a new password")
        return self


class NotificationOut(Out):
    id: uuid.UUID
    template_key: str
    payload: dict
    created_at: datetime
    read_at: datetime | None
