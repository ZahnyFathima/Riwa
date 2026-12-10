"""Test data builders. They write straight to the DB and return ORM objects + auth headers."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy.orm import Session

from app.auth.hashing import hash_password
from app.auth.tokens import create_access_token
from app.models import (
    Booking, BusinessProfile, Event, FestivalEdition, Gig, GuardianConsent, PassportHolder, Product,
    Stall, StudentProfile, User,
)
from app.services import qr
from app.services.common import dubai_today

PASSWORD = "demo1234"
_HASH = hash_password(PASSWORD)


def headers(user: User) -> dict[str, str]:
    token, _ = create_access_token(user.id, user.role)
    return {"Authorization": f"Bearer {token}"}


def _email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}@rawi.test"


def organiser(db: Session) -> User:
    u = User(email=_email("org"), password_hash=_HASH, role="organiser", status="active",
             phone="+971500000001")
    db.add(u)
    db.commit()
    return u


def business(db: Session, status: str = "active", **profile) -> tuple[User, BusinessProfile]:
    u = User(email=_email("biz"), password_hash=_HASH, role="business", status=status, phone="+971500000002")
    db.add(u)
    db.flush()
    defaults = dict(
        name_en="Test Farm", name_ar="مزرعة", category="farm", area="liwa",
        lat=Decimal("23.120000"), lng=Decimal("53.770000"),
        opening_hours={"sat": [{"open": "09:00", "close": "17:00"}]},
        whatsapp_number="+971501112233",
    )
    defaults.update(profile)
    p = BusinessProfile(user_id=u.id, **defaults)
    db.add(p)
    db.commit()
    return u, p


def birthday_for_age(age: int) -> date:
    t = dubai_today()
    try:
        return t.replace(year=t.year - age) - timedelta(days=30)
    except ValueError:
        return date(t.year - age, 2, 28) - timedelta(days=30)


def student(db: Session, status: str = "active", age: int = 20, consent: str | None = None,
            **profile) -> tuple[User, StudentProfile]:
    u = User(email=_email("stu"), password_hash=_HASH, role="student", status=status, phone="+971500000003")
    db.add(u)
    db.flush()
    defaults = dict(full_name="Test Student", date_of_birth=birthday_for_age(age),
                    education_level="university" if age >= 18 else "school", home_area="liwa",
                    skills=["video"], platforms=["instagram"], languages=["ar", "en"])
    defaults.update(profile)
    p = StudentProfile(user_id=u.id, **defaults)
    db.add(p)
    db.flush()
    if consent:
        db.add(GuardianConsent(student_id=p.id, guardian_name="Guardian", guardian_phone="+971509998877",
                               guardian_email="guardian@example.test", relationship="mother", status=consent,
                               decided_at=datetime.now(UTC) if consent != "pending" else None))
    db.commit()
    return u, p


def edition(db: Session, current: bool = True, starts: date | None = None, ends: date | None = None) -> FestivalEdition:
    t = dubai_today()
    e = FestivalEdition(name="Liwa Festival", year=(starts or t).year, starts_on=starts or t - timedelta(days=3),
                        ends_on=ends or t + timedelta(days=7), is_current=current)
    db.add(e)
    db.commit()
    return e


def stall(db: Session, biz: BusinessProfile, ed: FestivalEdition) -> Stall:
    s = Stall(business_id=biz.id, festival_edition_id=ed.id, stall_label="A1", qr_secret=qr.new_secret())
    db.add(s)
    db.commit()
    return s


def product(db: Session, biz: BusinessProfile, price: str = "25.00", **kw) -> Product:
    p = Product(business_id=biz.id, name_en=kw.pop("name_en", "Dates box"), price_aed=Decimal(price), **kw)
    db.add(p)
    db.commit()
    return p


def gig(db: Session, biz: BusinessProfile, status: str = "open", **kw) -> Gig:
    defaults = dict(title_en="Make reels", brief_en="Show our farm",
                    deliverables=[{"type": "reel", "count": 1, "platform": "instagram"}],
                    fee_aed=Decimal("300.00"), commission_percent=Decimal("10"), status=status,
                    requires_story_session=True, skills_needed=["video"])
    defaults.update(kw)
    g = Gig(business_id=biz.id, **defaults)
    db.add(g)
    db.commit()
    return g


def event(db: Session, biz: BusinessProfile, status: str = "published", starts_in_days: float = 5, **kw) -> Event:
    start = datetime.now(UTC) + timedelta(days=starts_in_days)
    defaults = dict(title_en="Date harvest day", description_en="Pick dates", type="harvest",
                    interests=["farms_food"], area="liwa", location_text="Liwa farm",
                    lat=Decimal("23.1"), lng=Decimal("53.7"), starts_at=start, ends_at=start + timedelta(hours=3),
                    duration_minutes=180, capacity=30, base_price_aed=Decimal("50"), family_friendly=True,
                    status=status, volunteer_slots=3)
    defaults.update(kw)
    e = Event(host_business_id=biz.id, **defaults)
    db.add(e)
    db.commit()
    return e


def holder(db: Session, name: str = "Visitor") -> PassportHolder:
    h = PassportHolder(display_name=name, home_country="AE")
    db.add(h)
    db.commit()
    return h


def booking(db: Session, ev: Event, h: PassportHolder, code: str = "TK-0001", status: str = "booked",
            checked_in_at: datetime | None = None) -> Booking:
    b = Booking(event_id=ev.id, passport_holder_id=h.id, party_size=2, unit_price_aed=Decimal("50"),
                total_aed=Decimal("100"), ticket_code=code, status=status, checked_in_at=checked_in_at)
    db.add(b)
    db.commit()
    return b
