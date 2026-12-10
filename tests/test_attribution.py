from decimal import Decimal
from urllib.parse import unquote

import pytest
from sqlalchemy import select

from app.models import CodeVisit, CreatorCode, Earning, Order
from tests import factories as f

pytestmark = pytest.mark.anyio


@pytest.fixture
def shop(db):
    bu, b = f.business(db)
    _, other = f.business(db, name_en="Other Shop")
    _, sp = f.student(db, full_name="Sara Test")
    dates = f.product(db, b, price="40.00", name_en="Dates")
    honey = f.product(db, b, price="25.50", name_en="Honey")
    code = CreatorCode(code="SARA-SHOP12", student_id=sp.id, business_id=b.id, commission_percent=Decimal("10"))
    other_code = CreatorCode(code="SARA-OTHER34", student_id=sp.id, business_id=other.id,
                             commission_percent=Decimal("10"))
    db.add_all([code, other_code])
    db.commit()
    return {"bu": bu, "b": b, "other": other, "sp": sp, "dates": dates, "honey": honey, "code": code,
            "other_code": other_code}


def order_body(shop, **extra):
    return {"customer_name": "Ahmed", "customer_phone": "050 123 4567",
            "items": [{"product_id": str(shop["dates"].id), "qty": 2}, {"product_id": str(shop["honey"].id), "qty": 1}],
            **extra}


async def test_referral_link_logs_visit_sets_cookie_and_redirects(client, db, shop):
    r = await client.get("/r/sara-shop12", headers={"User-Agent": "test-agent"}, follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == f"/b/{shop['b'].id}"
    cookie = r.headers["set-cookie"]
    assert "rawi_ref=SARA-SHOP12" in cookie and "Max-Age=2592000" in cookie and "HttpOnly" in cookie
    visit = db.scalars(select(CodeVisit)).one()
    assert visit.ip_hash and visit.ua_hash and visit.ua_hash != "test-agent"  # hashes only
    r = await client.get("/r/NOPE-NOPE", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/"


async def test_order_totals_come_from_db_and_whatsapp_link(client, db, shop):
    r = await client.post(f"/api/v1/public/businesses/{shop['b'].id}/orders",
                          json=order_body(shop, creator_code="sara-shop12"))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["total_aed"] == "105.50"  # 2 x 40 + 25.50
    assert body["reference"].startswith("RW-")
    text = unquote(body["whatsapp_url"].split("?text=")[1])
    assert body["whatsapp_url"].startswith("https://wa.me/971501112233?text=")
    assert body["reference"] in text and "105.50" in text and "SARA-SHOP12" in text
    order = db.scalars(select(Order)).one()
    assert order.status == "pending" and order.creator_code_id == shop["code"].id
    assert order.customer_phone == "+971501234567"


async def test_code_from_another_business_is_ignored(client, db, shop):
    r = await client.post(f"/api/v1/public/businesses/{shop['b'].id}/orders",
                          json=order_body(shop, creator_code="SARA-OTHER34"))
    assert r.status_code == 201
    assert db.scalars(select(Order)).one().creator_code_id is None


async def test_cookie_fallback(client, db, shop):
    client.cookies.set("rawi_ref", "SARA-SHOP12")
    r = await client.post(f"/api/v1/public/businesses/{shop['b'].id}/orders", json=order_body(shop))
    assert r.status_code == 201
    assert db.scalars(select(Order)).one().creator_code_id == shop["code"].id


async def test_body_code_wins_over_cookie_and_foreign_cookie_ignored(client, db, shop):
    client.cookies.set("rawi_ref", "SARA-OTHER34")
    await client.post(f"/api/v1/public/businesses/{shop['b'].id}/orders", json=order_body(shop))
    assert db.scalars(select(Order)).one().creator_code_id is None


async def test_confirm_creates_commission_and_cancel_voids_it(client, db, shop):
    r = await client.post(f"/api/v1/public/businesses/{shop['b'].id}/orders",
                          json=order_body(shop, creator_code="SARA-SHOP12"))
    order = db.scalars(select(Order).where(Order.reference == r.json()["reference"])).one()
    h = f.headers(shop["bu"])
    r = await client.patch(f"/api/v1/business/orders/{order.id}", headers=h, json={"status": "confirmed"})
    assert r.status_code == 200 and r.json()["confirmed_at"]
    e = db.scalars(select(Earning)).one()
    assert e.type == "commission" and e.status == "owed" and e.amount_aed == Decimal("10.55")  # 10% of 105.50
    assert e.student_id == shop["sp"].id and e.order_id == order.id

    r = await client.patch(f"/api/v1/business/orders/{order.id}", headers=h, json={"status": "cancelled"})
    assert r.json()["status"] == "cancelled"
    db.expire_all()
    assert db.get(Earning, e.id).status == "void"
    # Can't go back.
    r = await client.patch(f"/api/v1/business/orders/{order.id}", headers=h, json={"status": "confirmed"})
    assert r.json()["error"]["code"] == "INVALID_TRANSITION"


async def test_no_commission_without_code_and_fulfil_flow(client, db, shop):
    r = await client.post(f"/api/v1/public/businesses/{shop['b'].id}/orders", json=order_body(shop))
    oid = db.scalars(select(Order)).one().id
    h = f.headers(shop["bu"])
    await client.patch(f"/api/v1/business/orders/{oid}", headers=h, json={"status": "confirmed"})
    r = await client.patch(f"/api/v1/business/orders/{oid}", headers=h, json={"status": "fulfilled"})
    assert r.json()["status"] == "fulfilled"
    assert db.scalars(select(Earning)).all() == []
    assert r.status_code == 200


async def test_other_business_cannot_touch_order(client, db, shop):
    await client.post(f"/api/v1/public/businesses/{shop['b'].id}/orders", json=order_body(shop))
    oid = db.scalars(select(Order)).one().id
    stranger, _ = f.business(db)
    r = await client.patch(f"/api/v1/business/orders/{oid}", headers=f.headers(stranger), json={"status": "confirmed"})
    assert r.status_code == 404


async def test_unavailable_or_foreign_product_rejected(client, db, shop):
    foreign = f.product(db, shop["other"], name_en="Not yours")
    r = await client.post(f"/api/v1/public/businesses/{shop['b'].id}/orders",
                          json={**order_body(shop), "items": [{"product_id": str(foreign.id), "qty": 1}]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "PRODUCT_UNAVAILABLE"
    shop["dates"].is_available = False
    db.commit()
    r = await client.post(f"/api/v1/public/businesses/{shop['b'].id}/orders", json=order_body(shop))
    assert r.json()["error"]["code"] == "PRODUCT_UNAVAILABLE"


async def test_pending_business_not_public(client, db):
    _, pending = f.business(db, status="pending")
    assert (await client.get(f"/api/v1/public/businesses/{pending.id}")).status_code == 404
    r = await client.get("/api/v1/public/businesses")
    assert all(b["id"] != str(pending.id) for b in r.json()["items"])


async def test_public_order_rate_limited(client, db, shop, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    codes = [(await client.post(f"/api/v1/public/businesses/{shop['b'].id}/orders", json=order_body(shop))).status_code
             for _ in range(11)]
    assert codes[:10] == [201] * 10 and codes[10] == 429
