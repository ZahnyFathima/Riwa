"""Walk through the whole Rawi loop against the seeded database, through the real API.

    organiser approves a student → business posts a gig → student applies → business accepts →
    story session → deliverable approved → visitor orders through the creator code →
    earnings marked paid → dashboard updates

Run after `make reset` (it uses the seeded accounts and changes their data):
    docker compose run --rm api python -m scripts.demo_flow
Each step prints what happened; the same steps can be clicked through in the /web pages.
"""

import asyncio
import sys
from datetime import UTC, datetime, timedelta

import httpx

from app.main import app

PASSWORD = "demo1234"
ORG, BIZ, STUDENT = "organiser@rawi.test", "farm@rawi.test", "stu14@rawi.test"


def step(n: int, text: str) -> None:
    print(f"\n[{n}] {text}")


def check(r: httpx.Response, *ok: int) -> dict:
    if r.status_code not in (ok or (200, 201)):
        print(f"    FAILED {r.request.method} {r.request.url.path} -> {r.status_code} {r.text}")
        sys.exit(1)
    return r.json() if r.content and r.headers.get("content-type", "").startswith("application/json") else {}


async def main() -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://demo") as api, \
            httpx.AsyncClient(transport=transport, base_url="http://demo") as visitor:

        async def login(email: str) -> tuple[dict, dict]:
            r = await api.post("/api/v1/auth/login", json={"email": email, "password": PASSWORD})
            if r.status_code != 200:
                print(f"Can't log in as {email} ({r.status_code}). Run `make reset` first to load the demo data.")
                sys.exit(1)
            body = r.json()
            return {"Authorization": f"Bearer {body['access_token']}"}, body["user"]

        org, _ = await login(ORG)
        biz, _ = await login(BIZ)
        stu, stu_user = await login(STUDENT)
        if stu_user["status"] != "pending":
            print(f"{STUDENT} is already {stu_user['status']}; run `make reset` to start the demo from scratch.")
            sys.exit(1)

        before = check(await api.get("/api/v1/organiser/dashboard/overview", headers=org))

        step(1, f"Organiser approves the student {STUDENT}")
        check(await api.post(f"/api/v1/organiser/approvals/student/{stu_user['id']}", headers=org,
                             json={"decision": "approve", "note": "Enrolment proof checked."}))
        print("    status -> active (written to the audit log)")

        step(2, "Business posts and opens a gig")
        gig = check(await api.post("/api/v1/business/gigs", headers=biz, json={
            "title_en": "Date harvest reels", "title_ar": "ريلز حصاد التمور",
            "brief_en": "Film our khalas harvest and tell the story of the farm.",
            "brief_ar": "صوّر حصاد الخلاص واحكِ قصة المزرعة.",
            "deliverables": [{"type": "reel", "count": 1, "platform": "instagram"}],
            "skills_needed": ["video"], "fee_aed": "400", "commission_percent": "10"}))
        check(await api.post(f"/api/v1/business/gigs/{gig['id']}/open", headers=biz))
        print(f"    gig '{gig['title_en']}' is open: fee {gig['fee_aed']} AED, commission {gig['commission_percent']}%")

        step(3, "Student finds it on the gig board and applies")
        board = check(await api.get("/api/v1/creator/gigs?skills=video", headers=stu))
        assert any(g["id"] == gig["id"] for g in board["items"])
        application = check(await api.post(f"/api/v1/creator/gigs/{gig['id']}/apply", headers=stu,
                                           json={"message": "I grew up in Liwa and would love to film this."}))

        step(4, "Business accepts: collaboration, creator code and message thread are created together")
        accepted = check(await api.patch(f"/api/v1/business/applications/{application['id']}", headers=biz,
                                         json={"status": "accepted"}))
        collab_id = accepted["collaboration_id"]
        code = next(c for c in check(await api.get("/api/v1/creator/codes", headers=stu))
                    if c["business"]["name_en"] == "Nakheel Al Waha Farm")
        print(f"    creator code {code['code']} · share link {code['share_link']}")

        step(5, "Story session: student schedules it, submits what they learned, business confirms")
        session = check(await api.post(f"/api/v1/creator/collaborations/{collab_id}/story-session", headers=stu, json={
            "scheduled_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
            "location_text": "Farm shop at the Liwa Date Festival", "is_public_location": True,
            "supervisor_name": "Festival volunteer desk"}))
        check(await api.patch(f"/api/v1/creator/story-sessions/{session['id']}", headers=stu, json={
            "notes_en": "Learned how the family pollinates palms by hand and dries the dates.",
            "notes_ar": "تعلمت كيف تلقّح العائلة النخيل يدوياً وتجفف التمور.",
            "heritage_topics": ["dates", "farming", "family_history"]}))
        done = check(await api.patch(f"/api/v1/business/story-sessions/{session['id']}", headers=biz,
                                     json={"action": "confirm"}))
        badges = [b["kind"] for b in check(await api.get("/api/v1/creator/badges", headers=stu))]
        print(f"    session {done['status']} · badges: {', '.join(badges)}")

        step(6, "Student submits the reel; business approves it")
        deliverable = check(await api.post(f"/api/v1/creator/collaborations/{collab_id}/deliverables", headers=stu,
                                           json={"items": [{"platform": "instagram",
                                                            "post_url": "https://instagram.com/p/rawi-demo-harvest",
                                                            "caption": "Harvest day at Nakheel Al Waha 🌴"}]}))[0]
        check(await api.patch(f"/api/v1/business/deliverables/{deliverable['id']}", headers=biz,
                              json={"status": "approved"}))
        print("    collaboration approved → gig fee owed, content post on the storefront, portfolio item added")

        step(7, "A visitor follows the creator's link and orders from the storefront")
        r = await visitor.get(f"/r/{code['code']}")
        check(r, 302)
        business_id = r.headers["location"].rsplit("/", 1)[1]
        store = check(await visitor.get(f"/api/v1/public/businesses/{business_id}"))
        product = store["products"][0]
        order = check(await visitor.post(f"/api/v1/public/businesses/{business_id}/orders", json={
            "customer_name": "Demo Visitor", "customer_phone": "+971501230000", "channel": "whatsapp",
            "items": [{"product_id": product["id"], "qty": 3}]}))  # no code typed: the rawi_ref cookie attributes it
        orders = check(await api.get("/api/v1/business/orders?status=pending", headers=biz))
        order_id = next(o["id"] for o in orders["items"] if o["reference"] == order["reference"])
        check(await api.patch(f"/api/v1/business/orders/{order_id}", headers=biz, json={"status": "confirmed"}))
        code_now = next(c for c in check(await api.get("/api/v1/creator/codes", headers=stu)) if c["id"] == code["id"])
        print(f"    order {order['reference']} · {order['total_aed']} AED · confirmed → code has "
              f"{code_now['confirmed_orders']} orders, {code_now['commission_owed_aed']} AED commission owed")

        step(8, "Organiser records the payouts")
        profile = check(await api.get("/api/v1/creator/profile", headers=stu))
        owed = check(await api.get(f"/api/v1/organiser/earnings?status=owed&student_id={profile['id']}", headers=org))
        ids = [e["id"] for e in owed["items"]]
        check(await api.post("/api/v1/organiser/earnings/mark-paid", headers=org, json={
            "ids": ids, "funding_source": "committee", "note": "Paid at the festival youth desk."}))
        summary = check(await api.get("/api/v1/creator/earnings", headers=stu))["summary"]
        print(f"    {len(ids)} earnings marked paid · student now sees owed {summary['owed_aed']} / paid {summary['paid_aed']} AED")

        step(9, "The organiser dashboard updates")
        after = check(await api.get("/api/v1/organiser/dashboard/overview", headers=org))
        for key in ("active_students", "youth_earnings_owed_aed", "youth_earnings_paid_aed"):
            print(f"    {key}: {before.get(key)} → {after.get(key)}")
        print("\nDone. Log in at http://localhost:8000 to see the same data in the portals.")


if __name__ == "__main__":
    asyncio.run(main())
