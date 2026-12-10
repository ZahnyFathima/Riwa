"""Dashboard numbers vs. values worked out by hand on a small fixture."""

from datetime import timedelta
from decimal import Decimal

import pytest

from app.models import CreatorCode, Follow, Order, Stamp
from app.services.common import dubai_day_after, dubai_day_start, dubai_today
from tests import factories as f

pytestmark = pytest.mark.anyio


@pytest.fixture
def world(db):
    t = dubai_today()
    ed = f.edition(db, current=True, starts=t - timedelta(days=60), ends=t - timedelta(days=50))
    during = dubai_day_start(ed.starts_on) + timedelta(hours=12)
    after = dubai_day_after(ed.ends_on)
    _, b = f.business(db)
    _, b2 = f.business(db, name_en="Other")
    _, sp = f.student(db)
    stall = f.stall(db, b, ed)
    h1, h2, h3, h4 = (f.holder(db, n) for n in ("h1", "h2", "h3", "h4"))

    # Stamps in the edition: h1, h2, h3 (h1 twice at different stalls would be unique-limited; one each).
    for h in (h1, h2, h3):
        db.add(Stamp(passport_holder_id=h.id, business_id=b.id, source="stall", stall_id=stall.id,
                     festival_edition_id=ed.id, stamped_at=during))
    # Follows: h1, h2.
    for h in (h1, h2):
        fl = Follow(passport_holder_id=h.id, business_id=b.id, source="stamp")
        fl.created_at = during
        db.add(fl)
    db.commit()

    # Check-ins after ends_on: h1, h3 (stamped) and h4 (never stamped).
    ev = f.event(db, b, status="completed", starts_in_days=-20)
    f.booking(db, ev, h1, "T1", status="checked_in", checked_in_at=after + timedelta(days=10))
    f.booking(db, ev, h3, "T3", status="checked_in", checked_in_at=after + timedelta(days=5))
    f.booking(db, ev, h4, "T4", status="checked_in", checked_in_at=after + timedelta(days=5))
    f.booking(db, ev, h2, "T2", status="no_show")

    code = CreatorCode(code="SARA-TEST11", student_id=sp.id, business_id=b.id, commission_percent=Decimal(10))
    db.add(code)
    db.flush()

    def order(biz, phone, status="confirmed", holder=None, code_id=None, when=after + timedelta(days=3)):
        db.add(Order(business_id=biz.id, customer_name="C", customer_phone=phone, items=[], total_aed=Decimal("100"),
                     channel="whatsapp", status=status, reference=f"RW-{phone[-4:]}{status[:2]}{len(phone)}"
                     + str(id(when))[-3:], passport_holder_id=holder.id if holder else None,
                     creator_code_id=code_id, confirmed_at=when if status in ("confirmed", "fulfilled") else None))

    order(b, "+971500000001")                                            # o1  A
    order(b, "+971500000001", status="fulfilled", when=after + timedelta(days=4))  # o2  A -> repeat by phone
    order(b, "+971500000002", holder=h2, when=after + timedelta(days=5))  # o3  h2
    order(b, "+971500000003", holder=h2, when=after + timedelta(days=6))  # o4  h2 -> repeat by holder
    order(b, "+971500000004", code_id=code.id, when=after + timedelta(days=7))  # o5 with code
    order(b, "+971500000001", status="pending")                          # o6  not confirmed
    order(b2, "+971500000005", when=after + timedelta(days=8))           # o7  E at b2
    order(b, "+971500000005", when=after + timedelta(days=9))            # o8  E at b (once each: not repeat)
    order(b, "+971500000001", when=during)                               # o9  during festival: not post-festival
    db.commit()
    return ed


async def test_returns(client, db, world):
    org = f.organiser(db)
    r = (await client.get("/api/v1/organiser/dashboard/returns", headers=f.headers(org))).json()
    assert r["holders_stamped_in_edition"] == 3
    assert r["stamped_holders_who_returned"] == 2          # h1, h3
    assert r["return_rate"] == "0.6667"                    # 2 / 3
    assert r["unique_returning_holders"] == 3              # h1, h3, h4
    assert sum(m["checkins"] for m in r["checkins_by_month"]) == 3


async def test_orders_repeat_customers_and_code_share(client, db, world):
    org = f.organiser(db)
    r = (await client.get("/api/v1/organiser/dashboard/orders", headers=f.headers(org))).json()
    assert r["post_festival_confirmed_orders"] == 7        # o1 o2 o3 o4 o5 o7 o8
    assert r["repeat_customers"] == 2                      # (b, phone A) and (b, holder h2)
    assert r["orders_with_creator_code"] == 1
    assert r["creator_code_share"] == "0.1429"             # 1 / 7


async def test_loop_funnel(client, db, world):
    org = f.organiser(db)
    r = (await client.get("/api/v1/organiser/dashboard/loop", headers=f.headers(org))).json()
    # stamped {h1,h2,h3} -> following {h1,h2} -> converted: h1 (check-in), h2 (confirmed order)
    assert [s["holders"] for s in r["funnel"]] == [3, 2, 2]


async def test_overview_festival_and_csv(client, db, world):
    org = f.organiser(db)
    h = f.headers(org)
    o = (await client.get("/api/v1/organiser/dashboard/overview", headers=h)).json()
    assert o["stamps"] == 3 and o["return_visits"] == 3 and o["post_festival_orders"] == 7
    fest = (await client.get("/api/v1/organiser/dashboard/festival", headers=h)).json()
    assert fest["top_stalls"][0]["stamps"] == 3
    assert fest["followers_gained"][0]["followers_gained"] == 2
    r = await client.get("/api/v1/organiser/dashboard/orders?format=csv", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "repeat_customers,2" in r.text
    for section in ("youth", "heritage"):
        assert (await client.get(f"/api/v1/organiser/dashboard/{section}", headers=h)).status_code == 200


async def test_date_range_filter(client, db, world):
    org = f.organiser(db)
    t = dubai_today()
    # A window that excludes every post-festival order.
    frm, to = (t - timedelta(days=200)).isoformat(), (t - timedelta(days=100)).isoformat()
    r = (await client.get(f"/api/v1/organiser/dashboard/orders?from={frm}&to={to}", headers=f.headers(org))).json()
    assert r["post_festival_confirmed_orders"] == 0


async def test_no_current_edition(client, db):
    org = f.organiser(db)
    r = await client.get("/api/v1/organiser/dashboard/overview", headers=f.headers(org))
    assert r.status_code == 404 and r.json()["error"]["code"] == "NO_CURRENT_EDITION"
