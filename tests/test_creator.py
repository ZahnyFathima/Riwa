"""Phase 3: young creators portal, guardian consent, gig flow end to end, privacy, volunteering,
certificates and badges."""

import io
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from PIL import Image
from sqlalchemy import select

from app.models import (
    Badge, Collaboration, ContentPost, CreatorCode, Earning, Event, GigApplication, MessageThread,
    NotificationOutbox, PortfolioItem,
)
from tests import factories as f

pytestmark = pytest.mark.anyio

C = "/api/v1/creator"
B = "/api/v1/business"
O = "/api/v1/organiser"
P = "/api/v1/public"


def png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (20, 20), (10, 120, 60)).save(buf, format="PNG")
    return buf.getvalue()


def outbox(db, key: str) -> list[NotificationOutbox]:
    db.expire_all()
    return list(db.scalars(select(NotificationOutbox).where(NotificationOutbox.template_key == key)).all())


# ------------------------------------------------------------------ permissions

PENDING_BLOCKED = [
    ("GET", f"{C}/portfolio"), ("POST", f"{C}/portfolio"), ("GET", f"{C}/gigs"), ("GET", f"{C}/applications"),
    ("GET", f"{C}/collaborations"), ("GET", f"{C}/codes"), ("GET", f"{C}/earnings"),
    ("GET", f"{C}/volunteering/events"), ("GET", f"{C}/volunteering"), ("POST", f"{C}/certificates"),
    ("GET", f"{C}/certificates"), ("GET", f"{C}/badges"),
]


async def test_creator_routes_forbidden_for_other_roles(client, db):
    bu, _ = f.business(db)
    org = f.organiser(db)
    for u in (bu, org):
        for method, url in [("GET", f"{C}/profile"), ("GET", f"{C}/guardian"), *PENDING_BLOCKED]:
            r = await client.request(method, url, headers=f.headers(u), json={} if method == "POST" else None)
            assert r.status_code == 403 and r.json()["error"]["code"] == "WRONG_ROLE", (method, url, r.text)


async def test_pending_student_only_has_profile_and_guardian(client, db):
    su, _ = f.student(db, status="pending", age=15)
    for method, url in PENDING_BLOCKED:
        r = await client.request(method, url, headers=f.headers(su), json={} if method == "POST" else None)
        assert r.status_code == 403 and r.json()["error"]["code"] == "ACCOUNT_NOT_ACTIVE", (method, url, r.text)
    assert (await client.get(f"{C}/profile", headers=f.headers(su))).status_code == 200
    assert (await client.get(f"{C}/guardian", headers=f.headers(su))).status_code == 200


async def test_suspended_and_rejected_students(client, db):
    sus, _ = f.student(db, status="suspended")
    assert (await client.get(f"{C}/profile", headers=f.headers(sus))).status_code in (401, 403)
    rej, _ = f.student(db, status="rejected")
    assert (await client.get(f"{C}/profile", headers=f.headers(rej))).status_code == 200
    assert (await client.get(f"{C}/gigs", headers=f.headers(rej))).status_code == 403


# ------------------------------------------------------------------ profile

PROFILE = {"full_name": "Sara Al Mansoori", "education_level": "school", "institution_name": "Liwa School",
           "grade_or_year": "Grade 11", "home_area": "liwa", "bio_en": "I film farms.", "skills": ["video", "editing"],
           "platforms": ["tiktok"], "languages": ["ar", "en"]}


async def test_profile_put_keeps_date_of_birth_and_checks_uploads(client, db):
    su, sp = f.student(db, status="pending", age=16)
    dob = sp.date_of_birth.isoformat()
    r = await client.put(f"{C}/profile", headers=f.headers(su), json=PROFILE)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["full_name"] == "Sara Al Mansoori" and body["date_of_birth"] == dob and body["is_minor"] is True
    assert body["consent_status"] == "none"

    r = await client.put(f"{C}/profile", headers=f.headers(su), json={**PROFILE, "date_of_birth": "2000-01-01"})
    assert r.status_code == 422  # not an editable field

    r = await client.put(f"{C}/profile", headers=f.headers(su), json={**PROFILE, "skills": ["juggling"]})
    assert r.status_code == 422

    # Proof of enrolment must be the student's own private upload.
    other, _ = f.student(db)
    up = await client.post("/api/v1/uploads", headers=f.headers(other), data={"kind": "private_doc"},
                           files={"file": ("proof.png", png_bytes(), "image/png")})
    assert up.status_code == 201, up.text
    r = await client.put(f"{C}/profile", headers=f.headers(su), json={**PROFILE, "proof_of_enrolment_url": up.json()["url"]})
    assert r.status_code == 422 and r.json()["error"]["code"] == "INVALID_UPLOAD_REFERENCE"

    mine = await client.post("/api/v1/uploads", headers=f.headers(su), data={"kind": "private_doc"},
                             files={"file": ("proof.png", png_bytes(), "image/png")})
    r = await client.put(f"{C}/profile", headers=f.headers(su), json={**PROFILE, "proof_of_enrolment_url": mine.json()["url"]})
    assert r.status_code == 200 and r.json()["proof_of_enrolment_url"] == mine.json()["url"]


# ------------------------------------------------------------------ guardian consent

def _token(item: NotificationOutbox) -> str:
    return item.payload["link"].rsplit("/consent/", 1)[1]


async def test_guardian_consent_flow(client, db):
    su, sp = f.student(db, status="pending", age=15)
    org = f.organiser(db)
    r = await client.post(f"{C}/guardian", headers=f.headers(su), json={
        "guardian_name": "Fatima", "relationship": "mother", "guardian_phone": "050 123 4567",
        "guardian_email": "Fatima@Example.test"})
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "pending" and r.json()["guardian_phone"] == "+971501234567"

    items = outbox(db, "guardian.consent_request")
    assert {i.channel for i in items} == {"sms", "email"}
    assert {i.recipient for i in items} == {"+971501234567", "fatima@example.test"}
    first_token = _token(items[0])

    # A second request replaces the first; the old link stops working.
    r = await client.post(f"{C}/guardian", headers=f.headers(su), json={
        "guardian_name": "Fatima", "relationship": "mother", "guardian_phone": "+971501234567"})
    assert r.status_code == 201
    assert (await client.get(f"{P}/consent/{first_token}")).status_code == 404
    token = _token([i for i in outbox(db, "guardian.consent_request") if _token(i) != first_token][0])

    # The organiser can't approve yet.
    r = await client.post(f"{O}/approvals/student/{su.id}", headers=f.headers(org), json={"decision": "approve"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONSENT_REQUIRED"

    view = await client.get(f"{P}/consent/{token}")
    assert view.status_code == 200
    assert view.json()["student_first_name"] == "Test" and "guardian_phone" not in view.json()
    assert (await client.post(f"{P}/consent/{token}", json={"decision": "maybe"})).status_code == 422
    r = await client.post(f"{P}/consent/{token}", json={"decision": "approve"})
    assert r.status_code == 200 and r.json() == {"status": "approved"}
    # One-time link.
    assert (await client.post(f"{P}/consent/{token}", json={"decision": "decline"})).status_code == 404

    assert (await client.get(f"{C}/guardian", headers=f.headers(su))).json()["status"] == "approved"
    r = await client.post(f"{O}/approvals/student/{su.id}", headers=f.headers(org), json={"decision": "approve"})
    assert r.status_code == 200, r.text


async def test_guardian_rules(client, db):
    adult, _ = f.student(db, status="pending", age=19)
    r = await client.post(f"{C}/guardian", headers=f.headers(adult),
                          json={"guardian_name": "Ali", "relationship": "father", "guardian_phone": "+971501112233"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONSENT_NOT_REQUIRED"
    assert (await client.get(f"{C}/guardian", headers=f.headers(adult))).json()["consent_required"] is False

    minor, _ = f.student(db, status="pending", age=14)
    r = await client.post(f"{C}/guardian", headers=f.headers(minor), json={"guardian_name": "Ali", "relationship": "father"})
    assert r.status_code == 422  # phone or email required
    assert (await client.get(f"{P}/consent/not-a-real-token")).status_code == 404


async def test_expired_consent_link(client, db):
    su, sp = f.student(db, status="pending", age=15)
    await client.post(f"{C}/guardian", headers=f.headers(su),
                      json={"guardian_name": "Fatima", "relationship": "mother", "guardian_email": "f@example.test"})
    token = _token(outbox(db, "guardian.consent_request")[0])
    from app.models import GuardianConsent
    c = db.scalars(select(GuardianConsent).where(GuardianConsent.student_id == sp.id)).one()
    c.token_expires_at = datetime.now(UTC) - timedelta(minutes=1)
    db.commit()
    assert (await client.get(f"{P}/consent/{token}")).status_code == 404


# ------------------------------------------------------------------ gig board & applications

async def test_gig_board_filters_and_apply_rules(client, db):
    su, sp = f.student(db)
    _, b1 = f.business(db, area="liwa")
    _, b2 = f.business(db, area="mirfa")
    g1 = f.gig(db, b1, title_en="Reels", skills_needed=["video"])
    g2 = f.gig(db, b2, title_en="Photos", skills_needed=["photography"],
               deliverables=[{"type": "photo_set", "count": 1, "platform": "snapchat"}])
    f.gig(db, b1, status="draft", title_en="Draft")
    late = f.gig(db, b1, title_en="Late", deadline=datetime.now(UTC) - timedelta(hours=1))
    sus_u, sus_b = f.business(db, status="suspended")
    f.gig(db, sus_b, title_en="Suspended shop")

    async def titles(q=""):
        r = await client.get(f"{C}/gigs{q}", headers=f.headers(su))
        assert r.status_code == 200, r.text
        return {g["title_en"] for g in r.json()["items"]}

    assert await titles() == {"Reels", "Photos"}
    assert await titles("?skills=photography") == {"Photos"}
    assert await titles("?skills=video,photography") == {"Reels", "Photos"}
    assert await titles("?platforms=snapchat") == {"Photos"}
    assert await titles("?area=liwa") == {"Reels"}
    assert await titles("?skills=juggling") == set()
    assert (await client.get(f"{C}/gigs?area=moon", headers=f.headers(su))).status_code == 422

    r = await client.post(f"{C}/gigs/{late.id}/apply", headers=f.headers(su), json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "GIG_NOT_OPEN"
    r = await client.post(f"{C}/gigs/{g1.id}/apply", headers=f.headers(su), json={"message": "Me please"})
    assert r.status_code == 201, r.text
    r = await client.post(f"{C}/gigs/{g1.id}/apply", headers=f.headers(su), json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "ALREADY_APPLIED"

    board = (await client.get(f"{C}/gigs", headers=f.headers(su))).json()["items"]
    assert {g["title_en"]: g["my_application_status"] for g in board} == {"Reels": "pending", "Photos": None}

    apps = (await client.get(f"{C}/applications", headers=f.headers(su))).json()
    assert len(apps) == 1 and apps[0]["gig_title_en"] == "Reels" and apps[0]["business"]["id"] == str(b1.id)
    # An application can be withdrawn but not "declined" (that's for invitations).
    r = await client.patch(f"{C}/applications/{apps[0]['id']}", headers=f.headers(su), json={"action": "decline"})
    assert r.status_code == 409
    r = await client.patch(f"{C}/applications/{apps[0]['id']}", headers=f.headers(su), json={"action": "withdraw"})
    assert r.status_code == 200 and r.json()["status"] == "withdrawn"
    # Another student can't touch it.
    other, _ = f.student(db)
    r = await client.patch(f"{C}/applications/{apps[0]['id']}", headers=f.headers(other), json={"action": "withdraw"})
    assert r.status_code == 404


async def test_invitation_accept_and_decline(client, db):
    bu, biz = f.business(db)
    su, sp = f.student(db)
    g1, g2 = f.gig(db, biz, title_en="One"), f.gig(db, biz, title_en="Two")
    for g in (g1, g2):
        r = await client.post(f"{B}/gigs/{g.id}/invite", headers=f.headers(bu), json={"student_id": str(sp.id)})
        assert r.status_code == 201, r.text
    apps = {a["gig_title_en"]: a for a in (await client.get(f"{C}/applications", headers=f.headers(su))).json()}
    assert apps["One"]["initiated_by"] == "business"
    r = await client.patch(f"{C}/applications/{apps['One']['id']}", headers=f.headers(su), json={"action": "withdraw"})
    assert r.status_code == 409  # invitations are declined, not withdrawn
    r = await client.patch(f"{C}/applications/{apps['Two']['id']}", headers=f.headers(su), json={"action": "decline"})
    assert r.status_code == 200 and r.json()["status"] == "declined"
    r = await client.patch(f"{C}/applications/{apps['One']['id']}", headers=f.headers(su), json={"action": "accept"})
    assert r.status_code == 200 and r.json()["status"] == "accepted" and r.json()["collaboration_id"]
    collabs = (await client.get(f"{C}/collaborations", headers=f.headers(su))).json()
    assert len(collabs) == 1 and collabs[0]["status"] == "story_session" and collabs[0]["creator_code"]
    assert collabs[0]["business"]["id"] == str(biz.id) and "student" not in collabs[0]


# ------------------------------------------------------------------ gig flow end to end (minor)

async def test_gig_flow_end_to_end_for_a_minor(client, db):
    bu, biz = f.business(db, name_en="Nakheel Farm")
    su, sp = f.student(db, age=15, consent="approved", full_name="Sara Test")
    other, op = f.student(db, full_name="Other Applicant")
    g = f.gig(db, biz, fee_aed=Decimal("300.00"), commission_percent=Decimal("10"))

    # Apply (and a competing applicant).
    r = await client.post(f"{C}/gigs/{g.id}/apply", headers=f.headers(su), json={"message": "I love dates"})
    assert r.status_code == 201
    app_id = r.json()["id"]
    await client.post(f"{C}/gigs/{g.id}/apply", headers=f.headers(other), json={})

    # Business accepts: collaboration, code and thread in one go; the other applicant is rejected.
    r = await client.patch(f"{B}/applications/{app_id}", headers=f.headers(bu), json={"status": "accepted"})
    assert r.status_code == 200, r.text
    collab_id = r.json()["collaboration_id"]
    db.expire_all()
    collab = db.get(Collaboration, collab_id)
    assert collab.status == "story_session"
    code = db.scalars(select(CreatorCode).where(CreatorCode.student_id == sp.id)).one()
    assert code.code.startswith("RAWI-")  # minors' codes don't carry their name
    assert db.scalar(select(MessageThread.id).where(MessageThread.collaboration_id == collab.id))
    assert db.scalars(select(GigApplication.status).where(GigApplication.student_id == op.id)).one() == "rejected"
    assert outbox(db, "guardian.collaboration_accepted"), "guardian told about the collaboration"

    # Story session: minors need a public place and a supervisor.
    when = (datetime.now(UTC) + timedelta(days=2)).isoformat()
    unsafe = {"scheduled_at": when, "location_text": "Farm office", "is_public_location": False, "supervisor_name": "Mum"}
    r = await client.post(f"{C}/collaborations/{collab_id}/story-session", headers=f.headers(su), json=unsafe)
    assert r.status_code == 422 and r.json()["error"]["code"] == "SAFE_MEETING_REQUIRED"
    r = await client.post(f"{C}/collaborations/{collab_id}/story-session", headers=f.headers(su),
                          json={**unsafe, "is_public_location": True, "supervisor_name": ""})
    assert r.status_code == 422 and r.json()["error"]["code"] == "SAFE_MEETING_REQUIRED"
    past = {**unsafe, "is_public_location": True, "scheduled_at": (datetime.now(UTC) - timedelta(hours=1)).isoformat()}
    r = await client.post(f"{C}/collaborations/{collab_id}/story-session", headers=f.headers(su), json=past)
    assert r.status_code == 422 and r.json()["error"]["code"] == "SCHEDULE_IN_PAST"
    r = await client.post(f"{C}/collaborations/{collab_id}/story-session", headers=f.headers(su),
                          json={**unsafe, "is_public_location": True, "location_text": "Liwa Date Festival tent"})
    assert r.status_code == 201, r.text
    session_id = r.json()["id"]
    assert outbox(db, "guardian.story_session_scheduled")

    # Deliverables can't be submitted before the story session is done.
    item = {"platform": "instagram", "post_url": "https://instagram.com/p/abc", "caption": "قصة النخيل"}
    r = await client.post(f"{C}/collaborations/{collab_id}/deliverables", headers=f.headers(su), json={"items": [item]})
    assert r.status_code == 409

    # Both sides confirm the session: student notes + business confirmation.
    r = await client.patch(f"{C}/story-sessions/{session_id}", headers=f.headers(su),
                           json={"notes_en": "Learned how khalas dates are pollinated.", "heritage_topics": ["dates", "farming"]})
    assert r.status_code == 200 and r.json()["status"] == "scheduled"
    r = await client.patch(f"{B}/story-sessions/{session_id}", headers=f.headers(bu), json={"action": "confirm"})
    assert r.status_code == 200 and r.json()["status"] == "completed"
    db.expire_all()
    assert db.get(Collaboration, collab_id).status == "creating"
    kinds = {b["kind"] for b in (await client.get(f"{C}/badges", headers=f.headers(su))).json()}
    assert kinds == {"storyteller_1", "heritage_dates", "heritage_farming"}

    # Deliverable → changes requested → resubmit → approved.
    r = await client.post(f"{C}/collaborations/{collab_id}/deliverables", headers=f.headers(su), json={"items": [item]})
    assert r.status_code == 201
    d1 = r.json()[0]["id"]
    r = await client.patch(f"{B}/deliverables/{d1}", headers=f.headers(bu),
                           json={"status": "changes_requested", "feedback": "Add the farm name"})
    assert r.status_code == 200
    view = (await client.get(f"{C}/collaborations/{collab_id}", headers=f.headers(su))).json()
    assert view["status"] == "changes_requested" and view["deliverables"][0]["feedback"] == "Add the farm name"
    r = await client.post(f"{C}/collaborations/{collab_id}/deliverables", headers=f.headers(su),
                          json={"items": [{**item, "post_url": "https://instagram.com/p/def"}]})
    d2 = r.json()[0]["id"]
    # Rating isn't open until the collaboration is approved.
    r = await client.post(f"{C}/collaborations/{collab_id}/ratings", headers=f.headers(su), json={"stars": 5})
    assert r.status_code == 409 and r.json()["error"]["code"] == "RATING_NOT_OPEN"
    r = await client.patch(f"{B}/deliverables/{d2}", headers=f.headers(bu), json={"status": "approved"})
    assert r.status_code == 200, r.text

    # Approval: fee earning, content post, portfolio item, gig completed.
    db.expire_all()
    assert db.get(Collaboration, collab_id).status == "approved"
    fee = db.scalars(select(Earning).where(Earning.collaboration_id == collab.id, Earning.type == "gig_fee")).one()
    assert fee.amount_aed == Decimal("300.00") and fee.status == "owed" and fee.student_id == sp.id
    post = db.scalars(select(ContentPost).where(ContentPost.student_id == sp.id)).one()
    assert post.url == "https://instagram.com/p/def" and post.caption_ar == "قصة النخيل"
    assert db.scalars(select(PortfolioItem).where(PortfolioItem.collaboration_id == collab.id)).one()
    assert (await client.get(f"{B}/gigs/{g.id}", headers=f.headers(bu))).json()["status"] == "completed"
    storefront = (await client.get(f"{P}/businesses/{biz.id}")).json()
    assert [p["url"] for p in storefront["content_posts"]] == ["https://instagram.com/p/def"]
    assert storefront["content_posts"][0]["creator_first_name"] == "Sara"

    # Ratings both ways, once each.
    r = await client.post(f"{C}/collaborations/{collab_id}/ratings", headers=f.headers(su), json={"stars": 4})
    assert r.status_code == 201
    r = await client.post(f"{C}/collaborations/{collab_id}/ratings", headers=f.headers(su), json={"stars": 5})
    assert r.status_code == 409 and r.json()["error"]["code"] == "ALREADY_RATED"
    assert (await client.post(f"{B}/collaborations/{collab_id}/ratings", headers=f.headers(bu),
                              json={"stars": 5})).status_code == 201
    db.expire_all()
    assert db.get(type(biz), biz.id).rating_avg == Decimal("4.00")

    # Codes, earnings, portfolio from the creator's side.
    codes = (await client.get(f"{C}/codes", headers=f.headers(su))).json()
    assert codes[0]["code"] == code.code and codes[0]["share_link"].endswith(f"/r/{code.code}")
    assert codes[0]["commission_percent"] == "10.00"
    earnings = (await client.get(f"{C}/earnings", headers=f.headers(su))).json()
    assert earnings["summary"]["owed_aed"] == "300.00" and earnings["summary"]["paid_aed"] == "0.00"
    assert earnings["items"][0]["gig_title_en"] == "Make reels" and earnings["items"][0]["business_name_en"] == "Nakheel Farm"
    portfolio = (await client.get(f"{C}/portfolio", headers=f.headers(su))).json()
    assert portfolio[0]["collaboration_id"] == collab_id

    # An order through the code → commission shows up per code.
    prod = f.product(db, biz, price="50.00")
    r = await client.post(f"{P}/businesses/{biz.id}/orders", json={
        "customer_name": "Visitor", "customer_phone": "+971501234000", "channel": "pickup",
        "items": [{"product_id": str(prod.id), "qty": 2}], "creator_code": code.code})
    assert r.status_code == 201
    order = (await client.get(f"{B}/orders", headers=f.headers(bu))).json()["items"][0]
    assert (await client.patch(f"{B}/orders/{order['id']}", headers=f.headers(bu),
                               json={"status": "confirmed"})).status_code == 200
    codes = (await client.get(f"{C}/codes", headers=f.headers(su))).json()
    assert codes[0]["confirmed_orders"] == 1 and codes[0]["commission_owed_aed"] == "10.00"
    summary = (await client.get(f"{C}/earnings", headers=f.headers(su))).json()["summary"]
    assert summary["owed_aed"] == "310.00"
    assert {(row["type"], row["owed_aed"]) for row in summary["by_collaboration"]} == {("gig_fee", "300.00"),
                                                                                      ("commission", "10.00")}


async def test_student_cannot_touch_someone_elses_collaboration(client, db):
    bu, biz = f.business(db)
    su, sp = f.student(db)
    intruder, _ = f.student(db)
    g = f.gig(db, biz)
    app_id = (await client.post(f"{C}/gigs/{g.id}/apply", headers=f.headers(su), json={})).json()["id"]
    collab_id = (await client.patch(f"{B}/applications/{app_id}", headers=f.headers(bu),
                                    json={"status": "accepted"})).json()["collaboration_id"]
    when = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    for method, url, body in [
        ("GET", f"{C}/collaborations/{collab_id}", None),
        ("POST", f"{C}/collaborations/{collab_id}/story-session",
         {"scheduled_at": when, "location_text": "x x", "is_public_location": True, "supervisor_name": "y"}),
        ("POST", f"{C}/collaborations/{collab_id}/deliverables",
         {"items": [{"platform": "x", "post_url": "https://x.com/1"}]}),
        ("POST", f"{C}/collaborations/{collab_id}/ratings", {"stars": 1}),
    ]:
        r = await client.request(method, url, headers=f.headers(intruder), json=body)
        assert r.status_code == 404, (url, r.text)
    assert (await client.get(f"{C}/collaborations", headers=f.headers(intruder))).json() == []


# ------------------------------------------------------------------ privacy

FORBIDDEN_KEYS = {"phone", "email", "date_of_birth", "proof_of_enrolment_url", "guardian_name", "guardian_phone",
                  "guardian_email", "consent", "password_hash", "qr_secret"}


def _keys(obj) -> set[str]:
    if isinstance(obj, dict):
        return set(obj) | set().union(*(_keys(v) for v in obj.values())) if obj else set()
    if isinstance(obj, list):
        return set().union(*(_keys(v) for v in obj)) if obj else set()
    return set()


async def test_business_facing_student_responses_hide_private_details(client, db):
    bu, biz = f.business(db)
    su, sp = f.student(db, age=16, consent="approved", proof_of_enrolment_url="/api/v1/files/00000000-0000-0000-0000-000000000000")
    dob = sp.date_of_birth.isoformat()
    g = f.gig(db, biz)
    app_id = (await client.post(f"{C}/gigs/{g.id}/apply", headers=f.headers(su), json={})).json()["id"]
    ev = f.event(db, biz)
    await client.post(f"{C}/volunteering/events/{ev.id}/signup", headers=f.headers(su), json={})

    responses = [
        await client.get(f"{B}/students", headers=f.headers(bu)),
        await client.get(f"{B}/students/{sp.id}", headers=f.headers(bu)),
        await client.get(f"{B}/gigs/{g.id}/applications", headers=f.headers(bu)),
        await client.get(f"{B}/events/{ev.id}/volunteers", headers=f.headers(bu)),
    ]
    r = await client.patch(f"{B}/applications/{app_id}", headers=f.headers(bu), json={"status": "accepted"})
    responses += [r, await client.get(f"{B}/collaborations", headers=f.headers(bu)),
                  await client.get(f"{B}/codes", headers=f.headers(bu)),
                  await client.get(f"{B}/earnings", headers=f.headers(bu)),
                  await client.get("/api/v1/threads", headers=f.headers(bu))]
    for resp in responses:
        assert resp.status_code == 200, (resp.url, resp.text)
        leaked = _keys(resp.json()) & FORBIDDEN_KEYS
        assert not leaked, (resp.url, leaked)
        for secret in (su.email, su.phone, dob, "+971509998877", "guardian@example.test"):
            assert secret not in resp.text, (resp.url, secret)
    # The student does see their own details.
    me = (await client.get(f"{C}/profile", headers=f.headers(su))).json()
    assert me["date_of_birth"] == dob


# ------------------------------------------------------------------ portfolio

async def test_portfolio_crud_and_ownership(client, db):
    su, _ = f.student(db)
    other, _ = f.student(db)
    r = await client.post(f"{C}/portfolio", headers=f.headers(su),
                          json={"title": "Falcon reel", "url": "https://tiktok.com/@x/1", "platform": "tiktok"})
    assert r.status_code == 201, r.text
    item = r.json()
    assert (await client.post(f"{C}/portfolio", headers=f.headers(su),
                              json={"title": "Bad", "url": "javascript:alert(1)"})).status_code == 422
    assert (await client.post(f"{C}/portfolio", headers=f.headers(su),
                              json={"title": "Bad", "url": "https://x.com", "thumbnail_url": "/uploads/nope.png"}
                              )).json()["error"]["code"] == "INVALID_UPLOAD_REFERENCE"
    r = await client.patch(f"{C}/portfolio/{item['id']}", headers=f.headers(su), json={"title": "Falcon reel 2", "platform": None})
    assert r.status_code == 200 and r.json()["title"] == "Falcon reel 2" and r.json()["platform"] is None
    for method in ("GET", "PATCH", "DELETE"):
        r = await client.request(method, f"{C}/portfolio/{item['id']}", headers=f.headers(other),
                                 json={"title": "hijack"} if method == "PATCH" else None)
        assert r.status_code == 404
    assert (await client.delete(f"{C}/portfolio/{item['id']}", headers=f.headers(su))).status_code == 204
    assert (await client.get(f"{C}/portfolio", headers=f.headers(su))).json() == []


# ------------------------------------------------------------------ volunteering, certificates, badges

async def _attend(client, db, bu, su, ev: Event, hours: str) -> None:
    r = await client.post(f"{C}/volunteering/events/{ev.id}/signup", headers=f.headers(su), json={"role_text": "Guide"})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert (await client.patch(f"{B}/volunteer-signups/{sid}", headers=f.headers(bu),
                               json={"status": "approved"})).status_code == 200
    # Marking attendance before the event starts isn't allowed.
    r = await client.patch(f"{B}/volunteer-signups/{sid}", headers=f.headers(bu), json={"status": "attended", "hours": hours})
    assert r.status_code == 409 and r.json()["error"]["code"] == "EVENT_NOT_STARTED"
    mine = (await client.get(f"{C}/volunteering", headers=f.headers(su))).json()
    assert [i["hours"] for i in mine["items"] if i["id"] == sid] == [None]
    # The event happens...
    e = db.get(Event, ev.id)
    e.starts_at = datetime.now(UTC) - timedelta(hours=5)
    e.ends_at = datetime.now(UTC) - timedelta(hours=1)
    db.commit()
    r = await client.patch(f"{B}/volunteer-signups/{sid}", headers=f.headers(bu), json={"status": "attended", "hours": hours})
    assert r.status_code == 200, r.text


async def test_volunteering_hours_certificate_verify_and_badges(client, db):
    bu, biz = f.business(db, name_en="Liwa Heritage Farm")
    su, sp = f.student(db, age=16, consent="approved", full_name="Sara Test")
    e1 = f.event(db, biz, title_en="Harvest day", volunteer_slots=2)
    e2 = f.event(db, biz, title_en="Pottery workshop", volunteer_slots=1, starts_in_days=8)
    f.event(db, biz, status="pending", title_en="Unpublished")

    events = (await client.get(f"{C}/volunteering/events", headers=f.headers(su))).json()
    assert {e["title_en"] for e in events["items"]} == {"Harvest day", "Pottery workshop"}
    assert {e["slots_left"] for e in events["items"]} == {2, 1}

    r = await client.post(f"{C}/certificates", headers=f.headers(su))
    assert r.status_code == 409 and r.json()["error"]["code"] == "NO_VERIFIED_HOURS"

    await _attend(client, db, bu, su, e1, "6")
    mine = (await client.get(f"{C}/volunteering", headers=f.headers(su))).json()
    assert mine["verified_hours"] == "6.0"
    kinds = {b["kind"] for b in (await client.get(f"{C}/badges", headers=f.headers(su))).json()}
    assert "volunteer_10h" not in kinds
    assert outbox(db, "guardian.volunteer_approved"), "guardian told about volunteering"

    await _attend(client, db, bu, su, e2, "4.5")
    mine = (await client.get(f"{C}/volunteering", headers=f.headers(su))).json()
    assert mine["verified_hours"] == "10.5"
    kinds = {b["kind"] for b in (await client.get(f"{C}/badges", headers=f.headers(su))).json()}
    assert "volunteer_10h" in kinds and "volunteer_25h" not in kinds

    # Certificate: totals match the verified hours; asking again without new hours returns the same one.
    r = await client.post(f"{C}/certificates", headers=f.headers(su))
    assert r.status_code == 201, r.text
    cert = r.json()
    assert cert["total_hours"] == "10.5" and cert["verification_code"].startswith("RAWI-")
    again = await client.post(f"{C}/certificates", headers=f.headers(su))
    assert again.status_code == 200 and again.json()["id"] == cert["id"]

    pdf = await client.get(cert["pdf_url"], headers=f.headers(su))
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")
    other, _ = f.student(db)
    assert (await client.get(cert["pdf_url"], headers=f.headers(other))).status_code == 404

    v = await client.get(f"{P}/verify/{cert['verification_code']}")
    assert v.status_code == 200
    body = v.json()
    assert body["valid"] is True and body["full_name"] == "Sara Test" and body["total_hours"] == "10.5"
    assert sorted(e["hours"] for e in body["events"]) == ["4.5", "6.0"]
    assert sum(Decimal(e["hours"]) for e in body["events"]) == Decimal(body["total_hours"])
    assert not _keys(body) & FORBIDDEN_KEYS
    assert (await client.get(f"{P}/verify/{cert['verification_code'].lower()}")).status_code == 200
    assert (await client.get(f"{P}/verify/RAWI-NOTAREALCODE")).status_code == 404
    assert (await client.get(f"/verify/{cert['verification_code']}")).status_code == 200  # the HTML page

    # The PDF is regenerated if it goes missing (e.g. a seeded certificate).
    from app.models import Certificate
    c = db.get(Certificate, cert["id"])
    c.pdf_path = None
    db.commit()
    assert (await client.get(cert["pdf_url"], headers=f.headers(su))).content.startswith(b"%PDF")


async def test_volunteer_badge_thresholds(db):
    from app.models import VolunteerSignup
    from app.services import badges

    bu, biz = f.business(db)
    _, sp = f.student(db)
    now = datetime.now(UTC)
    for hours in ("9.5", "15.5"):
        ev = f.event(db, biz, starts_in_days=-2)
        db.add(VolunteerSignup(event_id=ev.id, student_id=sp.id, status="attended", hours=Decimal(hours),
                               verified_at=now, verified_by=bu.id))
        db.commit()
        badges.after_volunteer_hours(db, sp.id)
        db.commit()
    # Unverified hours don't count.
    ev = f.event(db, biz, starts_in_days=-1)
    db.add(VolunteerSignup(event_id=ev.id, student_id=sp.id, status="approved", hours=Decimal("10")))
    db.commit()
    assert badges.verified_hours(db, sp.id) == Decimal("25.0")
    kinds = set(db.scalars(select(Badge.kind).where(Badge.student_id == sp.id)))
    assert kinds == {"volunteer_10h", "volunteer_25h"}
    assert badges.after_volunteer_hours(db, sp.id) == []  # idempotent


async def test_storyteller_5_badge(db):
    from app.models import StorySession
    from app.services import badges

    _, biz = f.business(db)
    _, sp = f.student(db)
    for i in range(5):
        g = f.gig(db, biz, status="filled", title_en=f"G{i}")
        c = Collaboration(gig_id=g.id, business_id=biz.id, student_id=sp.id, status="creating")
        db.add(c)
        db.flush()
        db.add(StorySession(collaboration_id=c.id, scheduled_at=datetime.now(UTC), location_text="x",
                            is_public_location=True, status="completed", heritage_topics=[]))
        db.commit()
        awarded = badges.after_story_session(db, sp.id, [])
        db.commit()
        if i == 0:
            assert awarded == ["storyteller_1"]
        elif i == 4:
            assert awarded == ["storyteller_5"]
        else:
            assert awarded == []


async def test_volunteering_rules(client, db):
    bu, biz = f.business(db)
    su, _ = f.student(db, age=15, consent="approved")
    full = f.event(db, biz, volunteer_slots=1)
    draft = f.event(db, biz, status="draft")
    s1, _ = f.student(db)
    r = await client.post(f"{C}/volunteering/events/{full.id}/signup", headers=f.headers(s1), json={})
    await client.patch(f"{B}/volunteer-signups/{r.json()['id']}", headers=f.headers(bu), json={"status": "approved"})

    r = await client.post(f"{C}/volunteering/events/{draft.id}/signup", headers=f.headers(su), json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "EVENT_NOT_OPEN_FOR_VOLUNTEERS"
    r = await client.post(f"{C}/volunteering/events/{full.id}/signup", headers=f.headers(su), json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "VOLUNTEER_SLOTS_FULL"
    assert (await client.get(f"{C}/volunteering/events", headers=f.headers(su))).json()["items"] == []
