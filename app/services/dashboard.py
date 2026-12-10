"""Impact dashboard (brief §7). Every number is a SQL aggregation.

Conventions
- The edition window is [starts_on 00:00, ends_on + 1 day 00:00) in Asia/Dubai.
  "After ends_on" means at or after the end of that window.
- ?from=&to= are Dubai dates (inclusive) and filter each metric's own timestamp.
- Days and months are bucketed in Asia/Dubai.
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.errors import ApiError, not_found
from app.models import FestivalEdition
from app.services.common import dubai_day_after, dubai_day_start
from app.services.festivals import current_edition

TZ = "Asia/Dubai"


@dataclass
class Scope:
    edition: FestivalEdition
    ed_start: datetime
    ed_end: datetime  # exclusive: first instant after ends_on
    f: datetime | None
    t: datetime | None

    @property
    def params(self) -> dict[str, Any]:
        return {"ed": self.edition.id, "ed_start": self.ed_start, "ed_end": self.ed_end, "f": self.f, "t": self.t}


def resolve_scope(db: Session, edition_id: uuid.UUID | None, from_: date | None, to: date | None) -> Scope:
    if edition_id:
        ed = db.get(FestivalEdition, edition_id)
        if ed is None:
            raise not_found("festival_edition")
    else:
        ed = current_edition(db)
        if ed is None:
            raise ApiError(404, "NO_CURRENT_EDITION")
    if from_ and to and to < from_:
        raise ApiError(422, "VALIDATION_ERROR")
    return Scope(ed, dubai_day_start(ed.starts_on), dubai_day_after(ed.ends_on),
                 dubai_day_start(from_) if from_ else None, dubai_day_after(to) if to else None)


def _rng(col: str) -> str:
    """Range filter on a fixed (code-defined) column; values are always bound parameters."""
    return (f"(CAST(:f AS timestamptz) IS NULL OR {col} >= CAST(:f AS timestamptz)) AND "
            f"(CAST(:t AS timestamptz) IS NULL OR {col} < CAST(:t AS timestamptz))")


def _one(db: Session, sql: str, p: dict) -> Any:
    return db.execute(text(sql), p).scalar()


def _rows(db: Session, sql: str, p: dict) -> list[dict[str, Any]]:
    return [_clean(dict(r._mapping)) for r in db.execute(text(sql), p).all()]


def _clean(d: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k, v in d.items():
        if isinstance(v, Decimal):
            v = str(v.quantize(Decimal("0.01")))
        elif isinstance(v, uuid.UUID):
            v = str(v)
        elif isinstance(v, date | datetime):
            v = v.isoformat()
        out[k] = v
    return out


def _money(v: Any) -> str:
    return str(Decimal(v or 0).quantize(Decimal("0.01")))


def _ratio(num: int, den: int) -> str:
    return str((Decimal(num) / Decimal(den)).quantize(Decimal("0.0001"))) if den else "0.0000"


def _meta(s: Scope) -> dict[str, Any]:
    return {"edition_id": str(s.edition.id), "edition_name": f"{s.edition.name} {s.edition.year}",
            "starts_on": s.edition.starts_on.isoformat(), "ends_on": s.edition.ends_on.isoformat()}


CONFIRMED = "status IN ('confirmed','fulfilled') AND confirmed_at IS NOT NULL"


# ------------------------------------------------------------------ overview

def overview(db: Session, s: Scope) -> dict[str, Any]:
    p = s.params
    earnings = dict(db.execute(text(
        f"SELECT status, COALESCE(SUM(amount_aed),0) FROM earnings WHERE {_rng('created_at')} GROUP BY status"), p).all())
    return {
        **_meta(s),
        "passport_holders": _one(db, f"SELECT COUNT(*) FROM passport_holders WHERE {_rng('created_at')}", p),
        "stamps": _one(db, f"SELECT COUNT(*) FROM stamps WHERE festival_edition_id = :ed AND {_rng('stamped_at')}", p),
        "active_businesses": _one(db, "SELECT COUNT(*) FROM users WHERE role='business' AND status='active'", p),
        "active_students": _one(db, "SELECT COUNT(*) FROM users WHERE role='student' AND status='active'", p),
        "return_visits": _one(db, "SELECT COUNT(*) FROM bookings WHERE status='checked_in' AND checked_in_at >= :ed_end "
                                  f"AND {_rng('checked_in_at')}", p),
        "post_festival_orders": _one(db, f"SELECT COUNT(*) FROM orders WHERE {CONFIRMED} AND confirmed_at >= :ed_end "
                                         f"AND {_rng('confirmed_at')}", p),
        "youth_earnings_owed_aed": _money(earnings.get("owed")),
        "youth_earnings_paid_aed": _money(earnings.get("paid")),
        "volunteering_hours": str(Decimal(_one(db, "SELECT COALESCE(SUM(hours),0) FROM volunteer_signups "
                                                    "WHERE status='attended' AND verified_at IS NOT NULL "
                                                    f"AND {_rng('verified_at')}", p))),
    }


# ------------------------------------------------------------------ festival

def festival(db: Session, s: Scope) -> dict[str, Any]:
    p = s.params
    return {
        **_meta(s),
        "stamps_per_day": _rows(db, f"""
            SELECT (stamped_at AT TIME ZONE '{TZ}')::date AS day, COUNT(*) AS stamps
            FROM stamps WHERE festival_edition_id = :ed AND {_rng('stamped_at')}
            GROUP BY 1 ORDER BY 1""", p),
        "top_stalls": _rows(db, f"""
            SELECT st.id AS stall_id, st.stall_label, b.id AS business_id, b.name_en, b.name_ar, COUNT(*) AS stamps
            FROM stamps sp JOIN stalls st ON st.id = sp.stall_id JOIN business_profiles b ON b.id = st.business_id
            WHERE sp.source = 'stall' AND sp.festival_edition_id = :ed AND {_rng('sp.stamped_at')}
            GROUP BY st.id, st.stall_label, b.id, b.name_en, b.name_ar
            ORDER BY stamps DESC, st.stall_label LIMIT 10""", p),
        "followers_gained": _rows(db, f"""
            SELECT b.id AS business_id, b.name_en, b.name_ar, COUNT(f.id) AS followers_gained
            FROM business_profiles b
            JOIN follows f ON f.business_id = b.id AND f.created_at >= :ed_start AND f.created_at < :ed_end
                 AND {_rng('f.created_at')}
            GROUP BY b.id, b.name_en, b.name_ar ORDER BY followers_gained DESC, b.name_en""", p),
    }


# ------------------------------------------------------------------ returns

def returns(db: Session, s: Scope) -> dict[str, Any]:
    p = s.params
    stamped = _one(db, "SELECT COUNT(DISTINCT passport_holder_id) FROM stamps WHERE festival_edition_id = :ed", p)
    returned = _one(db, f"""
        SELECT COUNT(DISTINCT sp.passport_holder_id) FROM stamps sp
        WHERE sp.festival_edition_id = :ed AND EXISTS (
            SELECT 1 FROM bookings bk WHERE bk.passport_holder_id = sp.passport_holder_id
            AND bk.status = 'checked_in' AND bk.checked_in_at >= :ed_end AND {_rng('bk.checked_in_at')})""", p)
    return {
        **_meta(s),
        "checkins_by_month": _rows(db, f"""
            SELECT to_char(date_trunc('month', checked_in_at AT TIME ZONE '{TZ}'), 'YYYY-MM') AS month,
                   COUNT(*) AS checkins
            FROM bookings WHERE status = 'checked_in' AND checked_in_at >= :ed_end AND {_rng('checked_in_at')}
            GROUP BY 1 ORDER BY 1""", p),
        "unique_returning_holders": _one(db, f"""
            SELECT COUNT(DISTINCT passport_holder_id) FROM bookings
            WHERE status = 'checked_in' AND checked_in_at >= :ed_end AND {_rng('checked_in_at')}""", p),
        "holders_stamped_in_edition": stamped,
        "stamped_holders_who_returned": returned,
        # holders with >=1 stamp in the edition who later checked in to any event / holders with >=1 stamp
        "return_rate": _ratio(returned, stamped),
    }


# ------------------------------------------------------------------ orders

def orders(db: Session, s: Scope) -> dict[str, Any]:
    p = s.params
    post = f"{CONFIRMED} AND confirmed_at >= :ed_end AND {_rng('confirmed_at')}"
    total = _one(db, f"SELECT COUNT(*) FROM orders WHERE {post}", p)
    with_code = _one(db, f"SELECT COUNT(*) FROM orders WHERE {post} AND creator_code_id IS NOT NULL", p)
    # A repeat customer has 2+ confirmed orders at the same business, matched by the same
    # customer_phone or the same passport_holder_id. A holder group whose orders all share one
    # phone that is already a repeat group is not counted twice.
    repeat = _one(db, f"""
        WITH conf AS (SELECT * FROM orders WHERE {post}),
        rp AS (SELECT business_id, customer_phone FROM conf GROUP BY 1, 2 HAVING COUNT(*) >= 2),
        rh AS (SELECT business_id, passport_holder_id, MIN(customer_phone) AS phone,
                      COUNT(DISTINCT customer_phone) AS phones
               FROM conf WHERE passport_holder_id IS NOT NULL GROUP BY 1, 2 HAVING COUNT(*) >= 2)
        SELECT (SELECT COUNT(*) FROM rp) + (SELECT COUNT(*) FROM rh WHERE NOT (rh.phones = 1 AND EXISTS (
            SELECT 1 FROM rp WHERE rp.business_id = rh.business_id AND rp.customer_phone = rh.phone)))""", p)
    return {
        **_meta(s),
        "confirmed_by_month": _rows(db, f"""
            SELECT to_char(date_trunc('month', confirmed_at AT TIME ZONE '{TZ}'), 'YYYY-MM') AS month,
                   COUNT(*) AS orders, COALESCE(SUM(total_aed), 0) AS revenue_aed
            FROM orders WHERE {post} GROUP BY 1 ORDER BY 1""", p),
        "post_festival_confirmed_orders": total,
        "repeat_customers": repeat,
        "orders_with_creator_code": with_code,
        "creator_code_share": _ratio(with_code, total),
    }


# ------------------------------------------------------------------ youth

def youth(db: Session, s: Scope) -> dict[str, Any]:
    p = s.params
    return {
        **_meta(s),
        "active_students_by_area_and_level": _rows(db, """
            SELECT COALESCE(sp.home_area, 'unknown') AS area, sp.education_level, COUNT(*) AS students
            FROM student_profiles sp JOIN users u ON u.id = sp.user_id
            WHERE u.status = 'active' GROUP BY 1, 2 ORDER BY 1, 2""", p),
        "gigs_completed": _one(db, "SELECT COUNT(*) FROM collaborations c JOIN gigs g ON g.id = c.gig_id "
                                   f"WHERE g.status = 'completed' AND c.status = 'approved' AND {_rng('c.approved_at')}", p),
        "earnings_by_type_and_status": _rows(db, f"""
            SELECT type, status, COUNT(*) AS count, COALESCE(SUM(amount_aed), 0) AS amount_aed
            FROM earnings WHERE {_rng('created_at')} GROUP BY 1, 2 ORDER BY 1, 2""", p),
        "top_creators_by_attributed_sales": _rows(db, f"""
            SELECT sp.id AS student_id, sp.full_name, COUNT(o.id) AS orders,
                   COALESCE(SUM(o.total_aed), 0) AS attributed_sales_aed
            FROM orders o JOIN creator_codes cc ON cc.id = o.creator_code_id
            JOIN student_profiles sp ON sp.id = cc.student_id
            WHERE o.status IN ('confirmed','fulfilled') AND o.confirmed_at IS NOT NULL AND {_rng('o.confirmed_at')}
            GROUP BY sp.id, sp.full_name ORDER BY attributed_sales_aed DESC, orders DESC LIMIT 10""", p),
    }


# ------------------------------------------------------------------ heritage

def heritage(db: Session, s: Scope) -> dict[str, Any]:
    p = s.params
    return {
        **_meta(s),
        "story_sessions_completed": _one(db, "SELECT COUNT(*) FROM story_sessions WHERE status = 'completed' "
                                             f"AND {_rng('scheduled_at')}", p),
        "topics_covered": _rows(db, f"""
            SELECT topic, COUNT(*) AS sessions
            FROM story_sessions, unnest(heritage_topics) AS topic
            WHERE status = 'completed' AND {_rng('scheduled_at')} GROUP BY topic ORDER BY sessions DESC, topic""", p),
        "volunteering_hours": str(Decimal(_one(db, "SELECT COALESCE(SUM(hours), 0) FROM volunteer_signups "
                                                   "WHERE status = 'attended' AND verified_at IS NOT NULL "
                                                   f"AND {_rng('verified_at')}", p))),
        "certificates_issued": _one(db, f"SELECT COUNT(*) FROM certificates WHERE {_rng('issued_at')}", p),
    }


# ------------------------------------------------------------------ loop

def loop(db: Session, s: Scope) -> dict[str, Any]:
    """Nested funnel: holders stamped in the edition -> of those, following any business ->
    of those, with a confirmed order (linked passport) or an event check-in since the edition began."""
    p = s.params
    row = db.execute(text(f"""
        WITH stamped AS (
            SELECT DISTINCT passport_holder_id AS h FROM stamps
            WHERE festival_edition_id = :ed AND {_rng('stamped_at')}),
        following AS (
            SELECT h FROM stamped WHERE EXISTS (SELECT 1 FROM follows f WHERE f.passport_holder_id = stamped.h)),
        converted AS (
            SELECT h FROM following WHERE
              EXISTS (SELECT 1 FROM orders o WHERE o.passport_holder_id = following.h
                      AND o.status IN ('confirmed','fulfilled') AND o.confirmed_at >= :ed_start)
              OR EXISTS (SELECT 1 FROM bookings b WHERE b.passport_holder_id = following.h
                      AND b.status = 'checked_in' AND b.checked_in_at >= :ed_start))
        SELECT (SELECT COUNT(*) FROM stamped), (SELECT COUNT(*) FROM following), (SELECT COUNT(*) FROM converted)
    """), p).one()
    stamped, following, converted = row
    return {
        **_meta(s),
        "funnel": [
            {"step": "stamped", "holders": stamped},
            {"step": "following_a_business", "holders": following},
            {"step": "ordered_or_checked_in", "holders": converted},
        ],
        "stamped_to_following_rate": _ratio(following, stamped),
        "following_to_converted_rate": _ratio(converted, following),
    }


SECTIONS = {
    "overview": overview, "festival": festival, "returns": returns, "orders": orders,
    "youth": youth, "heritage": heritage, "loop": loop,
}
