import base64
import io
import time

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.models import Booking, Stall, Stamp
from app.services import qr
from tests import factories as f

pytestmark = pytest.mark.anyio

B = "/api/v1/business"


def png_bytes(color=(200, 150, 50)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), color).save(buf, format="PNG")
    return buf.getvalue()


# ------------------------------------------------------------------ pending accounts

PENDING_BLOCKED = [("GET", f"{B}/products"), ("POST", f"{B}/stalls"), ("GET", f"{B}/gigs"), ("POST", f"{B}/gigs"),
                   ("GET", f"{B}/students"), ("GET", f"{B}/orders"), ("POST", f"{B}/events"), ("GET", f"{B}/codes"),
                   ("GET", f"{B}/stats"), ("GET", f"{B}/collaborations"), ("GET", f"{B}/earnings")]


async def test_pending_business_can_only_see_and_edit_profile(client, db):
    bu, _ = f.business(db, status="pending")
    h = f.headers(bu)
    assert (await client.get(f"{B}/profile", headers=h)).status_code == 200
    r = await client.put(f"{B}/profile", headers=h, json={"name_en": "New Name", "category": "farm"})
    assert r.status_code == 200 and r.json()["name_en"] == "New Name"
    for method, url in PENDING_BLOCKED:
        r = await client.request(method, url, headers=h, json={} if method == "POST" else None)
        assert r.status_code == 403, (method, url, r.text)
        assert r.json()["error"]["code"] == "ACCOUNT_NOT_ACTIVE"


async def test_business_routes_forbidden_for_other_roles(client, db):
    su, _ = f.student(db)
    org = f.organiser(db)
    for u in (su, org):
        for url in (f"{B}/profile", f"{B}/products", f"{B}/gigs", f"{B}/students", f"{B}/events"):
            r = await client.get(url, headers=f.headers(u))
            assert r.status_code == 403 and r.json()["error"]["code"] == "WRONG_ROLE"


# ------------------------------------------------------------------ profile

async def test_profile_validation(client, db):
    bu, _ = f.business(db)
    h = f.headers(bu)
    base = {"name_en": "Farm", "category": "farm", "lat": 23.1, "lng": 53.7}
    bad_hours = await client.put(f"{B}/profile", headers=h, json={**base, "opening_hours": {"mon": [{"open": "18:00", "close": "09:00"}]}})
    assert bad_hours.status_code == 422
    bad_day = await client.put(f"{B}/profile", headers=h, json={**base, "opening_hours": {"funday": []}})
    assert bad_day.status_code == 422
    outside_uae = await client.put(f"{B}/profile", headers=h, json={**base, "lat": 51.5, "lng": -0.1})
    assert outside_uae.status_code == 422
    bad_social = await client.put(f"{B}/profile", headers=h, json={**base, "instagram_url": "https://evil.example/x"})
    assert bad_social.status_code == 422
    ok = await client.put(f"{B}/profile", headers=h, json={
        **base, "opening_hours": {"sat": [{"open": "08:00", "close": "12:00"}, {"open": "16:00", "close": "21:00"}]},
        "whatsapp_number": "٠٥٠١٢٣٤٥٦٧", "instagram_url": "https://www.instagram.com/rawi_farm"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["whatsapp_number"] == "+971501234567"
    appt = await client.put(f"{B}/profile", headers=h, json={**base, "opening_hours": "by_appointment"})
    assert appt.json()["opening_hours"] == "by_appointment"


async def test_images_must_be_own_uploads(client, db):
    bu, _ = f.business(db)
    other, _ = f.business(db)
    h = f.headers(bu)
    up = await client.post("/api/v1/uploads", headers=f.headers(other), data={"kind": "image"},
                           files={"file": ("logo.png", png_bytes(), "image/png")})
    assert up.status_code == 201, up.text
    url = up.json()["url"]
    r = await client.put(f"{B}/profile", headers=h, json={"name_en": "X", "category": "farm", "lat": 23.1, "lng": 53.7, "logo_url": url})
    assert r.json()["error"]["code"] == "INVALID_UPLOAD_REFERENCE"
    mine = (await client.post("/api/v1/uploads", headers=h, data={"kind": "image"},
                              files={"file": ("logo.png", png_bytes(), "image/png")})).json()["url"]
    r = await client.put(f"{B}/profile", headers=h, json={"name_en": "X", "category": "farm", "lat": 23.1, "lng": 53.7, "logo_url": mine})
    assert r.status_code == 200
    img = await client.get(mine)
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"


async def test_upload_rejects_fake_images_and_html(client, db):
    bu, _ = f.business(db)
    h = f.headers(bu)
    for name, content in [("x.png", b"<script>alert(1)</script>"), ("x.png", b"\x89PNG\r\n\x1a\nnot really")]:
        r = await client.post("/api/v1/uploads", headers=h, data={"kind": "image"}, files={"file": (name, content, "image/png")})
        assert r.status_code == 422, r.text
    pdf = b"%PDF-1.4\n%fake but signed\n"
    r = await client.post("/api/v1/uploads", headers=h, data={"kind": "image"}, files={"file": ("a.pdf", pdf, "application/pdf")})
    assert r.status_code == 422  # PDFs only as private documents


async def test_private_docs_only_for_owner_and_organisers(client, db):
    su, _ = f.student(db, status="pending")
    bu, _ = f.business(db)
    org = f.organiser(db)
    up = await client.post("/api/v1/uploads", headers=f.headers(su), data={"kind": "private_doc"},
                           files={"file": ("proof.pdf", b"%PDF-1.4\n1 0 obj\n", "application/pdf")})
    assert up.status_code == 201
    url = up.json()["url"]
    assert url.startswith("/api/v1/files/")
    assert (await client.get(url, headers=f.headers(su))).status_code == 200
    assert (await client.get(url, headers=f.headers(org))).status_code == 200
    assert (await client.get(url, headers=f.headers(bu))).status_code == 404
    assert (await client.get(url)).status_code == 401


# ------------------------------------------------------------------ products

async def test_products_crud_and_reorder(client, db):
    bu, _ = f.business(db)
    h = f.headers(bu)
    ids = []
    for n in ("A", "B", "C"):
        r = await client.post(f"{B}/products", headers=h, json={"name_en": n, "price_aed": 10})
        assert r.status_code == 201
        ids.append(r.json()["id"])
    r = await client.post(f"{B}/products/reorder", headers=h, json={"ids": ids[::-1]})
    assert [p["name_en"] for p in r.json()] == ["C", "B", "A"]
    r = await client.patch(f"{B}/products/{ids[0]}", headers=h, json={"is_available": False, "price_aed": 12.5})
    assert r.json()["is_available"] is False and r.json()["price_aed"] == "12.50"
    assert (await client.post(f"{B}/products", headers=h, json={"price_aed": 5})).status_code == 422
    assert (await client.post(f"{B}/products", headers=h, json={"name_en": "x", "price_aed": -1})).status_code == 422
    assert (await client.delete(f"{B}/products/{ids[1]}", headers=h)).status_code == 204
    other, _ = f.business(db)
    assert (await client.get(f"{B}/products/{ids[0]}", headers=f.headers(other))).status_code == 404


# ------------------------------------------------------------------ stalls & QR

def _walk(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk(v)
    else:
        yield obj


async def test_stall_registration_and_rotating_qr_without_leaking_secret(client, db):
    bu, b = f.business(db)
    f.edition(db)
    h = f.headers(bu)
    r = await client.post(f"{B}/stalls", headers=h, json={"stall_label": "A-07"})
    assert r.status_code == 201
    stall_id = r.json()["id"]
    assert (await client.post(f"{B}/stalls", headers=h, json={"stall_label": "A-08"})).json()["error"]["code"] == "STALL_EXISTS"
    listing = await client.get(f"{B}/stalls", headers=h)
    q = await client.get(f"{B}/stalls/{stall_id}/qr/current", headers=h)
    body = q.json()
    assert body["png_data_url"].startswith("data:image/png;base64,") and 0 < body["expires_in"] <= 20
    stall = db.get(Stall, stall_id)
    assert qr.verify_token(db, body["token"]).id == stall.id

    secret_forms = {stall.qr_secret.hex(), base64.b64encode(stall.qr_secret).decode(),
                    base64.urlsafe_b64encode(stall.qr_secret).decode().rstrip("=")}
    for resp in (r, listing, q):
        values = list(_walk(resp.json()))
        assert "qr_secret" not in values
        assert not any(isinstance(v, str) and any(s in v for s in secret_forms) for v in values)
    other, _ = f.business(db)
    assert (await client.get(f"{B}/stalls/{stall_id}/qr/current", headers=f.headers(other))).status_code == 404


async def test_stall_needs_current_edition(client, db):
    bu, _ = f.business(db)
    r = await client.post(f"{B}/stalls", headers=f.headers(bu), json={"stall_label": "A"})
    assert r.json()["error"]["code"] == "NO_CURRENT_EDITION"


# ------------------------------------------------------------------ events

EVENT = {"title_en": "Harvest day", "description_en": "Pick dates with us", "type": "harvest",
         "interests": ["farms_food", "family"], "area": "liwa", "location_text": "Liwa farm", "lat": 23.12, "lng": 53.77,
         "starts_at": "2030-07-01T05:00:00Z", "ends_at": "2030-07-01T09:00:00Z", "duration_minutes": 240,
         "capacity": 30, "base_price_aed": 50, "family_friendly": True, "volunteer_slots": 2}


async def test_only_active_businesses_create_events_and_only_organisers_publish(client, db):
    pending, _ = f.business(db, status="pending")
    r = await client.post(f"{B}/events", headers=f.headers(pending), json=EVENT)
    assert r.status_code == 403
    bu, _ = f.business(db)
    h = f.headers(bu)
    r = await client.post(f"{B}/events", headers=h, json=EVENT)
    assert r.status_code == 201 and r.json()["status"] == "draft"
    eid = r.json()["id"]
    # The business can't publish: there's no way to set status=published.
    r = await client.patch(f"{B}/events/{eid}", headers=h, json={"status": "published"})
    assert r.status_code == 422
    r = await client.post(f"{B}/events/{eid}/submit", headers=h)
    assert r.json()["status"] == "pending"
    org = f.organiser(db)
    r = await client.post(f"/api/v1/organiser/approvals/event/{eid}", json={"decision": "approve"}, headers=f.headers(org))
    assert r.json()["status"] == "published"
    pub = await client.get("/api/v1/public/events")
    assert [e["id"] for e in pub.json()["items"]] == [eid]
    # Editing a published event sends it back for re-approval (and off the public list).
    r = await client.patch(f"{B}/events/{eid}", headers=h, json={"capacity": 40})
    assert r.json()["status"] == "pending" and r.json()["capacity"] == 40
    assert (await client.get("/api/v1/public/events")).json()["total"] == 0


async def test_event_validation(client, db):
    bu, _ = f.business(db)
    h = f.headers(bu)
    bad = {**EVENT, "ends_at": "2030-07-01T04:00:00Z"}
    assert (await client.post(f"{B}/events", headers=h, json=bad)).status_code == 422
    bad = {**EVENT, "interests": ["shopping"]}
    assert (await client.post(f"{B}/events", headers=h, json=bad)).status_code == 422
    bad = {**EVENT, "starts_at": "2030-07-01T05:00:00"}  # naive datetime
    assert (await client.post(f"{B}/events", headers=h, json=bad)).status_code == 422
    bad = {**EVENT, "duration_minutes": 600}  # longer than the event window
    assert (await client.post(f"{B}/events", headers=h, json=bad)).status_code == 422


async def test_checkin_is_idempotent_and_stamps_once(client, db):
    bu, b = f.business(db)
    ev = f.event(db, b, status="published", starts_in_days=-0.1)
    h1, h2 = f.holder(db), f.holder(db)
    f.booking(db, ev, h1, "TK-AAA1")
    f.booking(db, ev, h2, "TK-BBB2", status="cancelled")
    h = f.headers(bu)
    r1 = await client.post(f"{B}/events/{ev.id}/checkin", headers=h, json={"ticket_code": "tk-aaa1"})
    assert r1.status_code == 200 and r1.json()["already_checked_in"] is False
    r2 = await client.post(f"{B}/events/{ev.id}/checkin", headers=h, json={"ticket_code": "TK-AAA1"})
    assert r2.status_code == 200 and r2.json()["already_checked_in"] is True
    assert r2.json()["checked_in_at"] == r1.json()["checked_in_at"]
    assert db.scalar(select(func.count()).select_from(Stamp).where(Stamp.event_id == ev.id)) == 1
    r = await client.post(f"{B}/events/{ev.id}/checkin", headers=h, json={"ticket_code": "TK-BBB2"})
    assert r.json()["error"]["code"] == "TICKET_NOT_CHECKABLE"
    r = await client.post(f"{B}/events/{ev.id}/checkin", headers=h, json={"ticket_code": "TK-NOPE"})
    assert r.status_code == 404
    att = (await client.get(f"{B}/events/{ev.id}/attendees", headers=h)).json()
    assert {a["status"] for a in att} == {"checked_in", "cancelled"}
    other, _ = f.business(db)
    r = await client.post(f"{B}/events/{ev.id}/checkin", headers=f.headers(other), json={"ticket_code": "TK-AAA1"})
    assert r.status_code == 404
    assert db.scalars(select(Booking).where(Booking.ticket_code == "TK-AAA1")).one().status == "checked_in"


# ------------------------------------------------------------------ students browse

async def test_browse_students_filters_and_hides_pending(client, db):
    bu, _ = f.business(db)
    f.student(db, full_name="Video Person", skills=["video"], platforms=["tiktok"], home_area="liwa")
    f.student(db, full_name="Photo Person", skills=["photography"], platforms=["instagram"], home_area="mirfa")
    f.student(db, full_name="Pending Person", status="pending", skills=["video"])
    h = f.headers(bu)
    r = await client.get(f"{B}/students?skills=video", headers=h)
    assert [s["full_name"] for s in r.json()["items"]] == ["Video Person"]
    r = await client.get(f"{B}/students?platforms=instagram&area=mirfa", headers=h)
    assert [s["full_name"] for s in r.json()["items"]] == ["Photo Person"]
    r = await client.get(f"{B}/students?skills=not_a_skill", headers=h)
    assert r.json()["total"] == 0


async def test_qr_tokens_change_over_time(db):
    _, b = f.business(db)
    s = f.stall(db, b, f.edition(db))
    t = time.time()
    assert qr.generate_token(s, t)[0] != qr.generate_token(s, t + 60)[0]
