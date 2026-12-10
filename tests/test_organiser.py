import pytest
from sqlalchemy import select

from app.models import AuditLog, Earning, FestivalEdition, GigApplication, Report, User
from tests import factories as f

pytestmark = pytest.mark.anyio


def actions(db, target_id=None):
    stmt = select(AuditLog.action)
    if target_id:
        stmt = stmt.where(AuditLog.target_id == target_id)
    return set(db.scalars(stmt).all())


# ------------------------------------------------------------------ approvals

async def test_minor_without_consent_cannot_be_approved(client, db):
    org = f.organiser(db)
    su, sp = f.student(db, status="pending", age=15, consent="pending")
    r = await client.get("/api/v1/organiser/approvals?type=student", headers=f.headers(org))
    row = next(x for x in r.json() if x["user_id"] == str(su.id))
    assert row["is_minor"] is True and row["consent_status"] == "pending" and row["can_approve"] is False
    assert row["consent"]["guardian_phone"]  # organisers do see guardian details

    r = await client.post(f"/api/v1/organiser/approvals/student/{su.id}", json={"decision": "approve"},
                          headers=f.headers(org))
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONSENT_REQUIRED"
    db.refresh(su)
    assert su.status == "pending"


async def test_minor_with_consent_and_adult_can_be_approved_and_audited(client, db):
    org = f.organiser(db)
    minor, _ = f.student(db, status="pending", age=16, consent="approved")
    adult, _ = f.student(db, status="pending", age=22)
    for u in (minor, adult):
        r = await client.post(f"/api/v1/organiser/approvals/student/{u.id}", json={"decision": "approve"},
                              headers=f.headers(org))
        assert r.status_code == 200 and r.json()["status"] == "active"
        assert "student.approved" in actions(db, u.id)


async def test_reject_needs_note_and_is_audited(client, db):
    org = f.organiser(db)
    bu, _ = f.business(db, status="pending")
    r = await client.post(f"/api/v1/organiser/approvals/business/{bu.id}", json={"decision": "reject"},
                          headers=f.headers(org))
    assert r.json()["error"]["code"] == "NOTE_REQUIRED"
    r = await client.post(f"/api/v1/organiser/approvals/business/{bu.id}",
                          json={"decision": "reject", "note": "Missing licence"}, headers=f.headers(org))
    assert r.json()["status"] == "rejected"
    assert "business.rejected" in actions(db, bu.id)
    db.refresh(bu)
    assert bu.status_note == "Missing licence"


async def test_business_needs_location_before_approval(client, db):
    org = f.organiser(db)
    bu, _ = f.business(db, status="pending", lat=None, lng=None)
    r = await client.post(f"/api/v1/organiser/approvals/business/{bu.id}", json={"decision": "approve"},
                          headers=f.headers(org))
    assert r.status_code == 409 and r.json()["error"]["code"] == "APPROVAL_REQUIREMENTS_MISSING"


async def test_event_approval_publishes_and_audits(client, db):
    org = f.organiser(db)
    _, bp = f.business(db)
    ev = f.event(db, bp, status="pending")
    r = await client.get("/api/v1/organiser/approvals?type=event", headers=f.headers(org))
    assert [e["id"] for e in r.json()] == [str(ev.id)]
    r = await client.post(f"/api/v1/organiser/approvals/event/{ev.id}", json={"decision": "approve"},
                          headers=f.headers(org))
    assert r.json()["status"] == "published"
    assert "event.approved" in actions(db, ev.id)


async def test_event_rejection_returns_to_draft_with_note(client, db):
    org = f.organiser(db)
    _, bp = f.business(db)
    ev = f.event(db, bp, status="pending")
    r = await client.post(f"/api/v1/organiser/approvals/event/{ev.id}",
                          json={"decision": "reject", "note": "Add accessibility info"}, headers=f.headers(org))
    assert r.json()["status"] == "draft" and r.json()["rejection_note"] == "Add accessibility info"
    assert "event.rejected" in actions(db, ev.id)


async def test_revoking_consent_returns_student_to_pending_and_withdraws_applications(client, db):
    org = f.organiser(db)
    su, sp = f.student(db, status="active", age=16, consent="approved")
    _, bp = f.business(db)
    g1, g2 = f.gig(db, bp), f.gig(db, bp)
    db.add_all([GigApplication(gig_id=g1.id, student_id=sp.id, initiated_by="student", status="pending"),
                GigApplication(gig_id=g2.id, student_id=sp.id, initiated_by="business", status="pending")])
    db.commit()
    r = await client.post(f"/api/v1/organiser/students/{sp.id}/revoke-consent",
                          json={"reason": "Father called the committee"}, headers=f.headers(org))
    assert r.status_code == 200 and r.json()["consent_status"] == "revoked"
    db.expire_all()
    assert db.get(User, su.id).status == "pending"
    assert {a.status for a in db.scalars(select(GigApplication)).all()} == {"withdrawn"}
    acts = actions(db)
    assert {"consent.revoked", "user.pending_consent_revoked", "applications.withdrawn_consent_revoked"} <= acts
    # And they can't be approved again until a new consent is approved.
    r = await client.post(f"/api/v1/organiser/approvals/student/{su.id}", json={"decision": "approve"},
                          headers=f.headers(org))
    assert r.json()["error"]["code"] == "CONSENT_REQUIRED"


# ------------------------------------------------------------------ setup

async def test_festival_editions_crud_and_single_current(client, db):
    org = f.organiser(db)
    h = f.headers(org)
    a = (await client.post("/api/v1/organiser/festival-editions", headers=h, json={
        "name": "Liwa Festival", "year": 2026, "starts_on": "2026-12-01", "ends_on": "2026-12-20",
        "is_current": True})).json()
    b = (await client.post("/api/v1/organiser/festival-editions", headers=h, json={
        "name": "Liwa Festival", "year": 2027, "starts_on": "2027-12-01", "ends_on": "2027-12-20"})).json()
    assert a["is_current"] and not b["is_current"]
    r = await client.post(f"/api/v1/organiser/festival-editions/{b['id']}/set-current", headers=h)
    assert r.json()["is_current"]
    db.expire_all()
    assert [e.year for e in db.scalars(select(FestivalEdition).where(FestivalEdition.is_current))] == [2027]
    bad = await client.patch(f"/api/v1/organiser/festival-editions/{a['id']}", headers=h,
                             json={"ends_on": "2026-11-01"})
    assert bad.status_code == 422
    assert (await client.delete(f"/api/v1/organiser/festival-editions/{a['id']}", headers=h)).status_code == 204


async def test_edition_in_use_cannot_be_deleted(client, db):
    org = f.organiser(db)
    _, bp = f.business(db)
    ed = f.edition(db)
    f.stall(db, bp, ed)
    r = await client.delete(f"/api/v1/organiser/festival-editions/{ed.id}", headers=f.headers(org))
    assert r.status_code == 409 and r.json()["error"]["code"] == "IN_USE"


async def test_tiers_crud_and_reorder(client, db):
    org = f.organiser(db)
    h = f.headers(org)
    ids = []
    for name, n, d in [("Visitor", 1, 0), ("Explorer", 5, 10), ("Friend", 10, 25)]:
        r = await client.post("/api/v1/organiser/tiers", headers=h,
                              json={"name_en": name, "min_stamps": n, "discount_percent": d})
        assert r.status_code == 201
        ids.append(r.json()["id"])
    r = await client.post("/api/v1/organiser/tiers/reorder", headers=h, json={"ids": list(reversed(ids))})
    assert [t["id"] for t in r.json()] == list(reversed(ids))
    r = await client.patch(f"/api/v1/organiser/tiers/{ids[0]}", headers=h, json={"discount_percent": 5})
    assert r.json()["discount_percent"] == "5.00"
    r = await client.post("/api/v1/organiser/tiers", headers=h, json={"min_stamps": 3})
    assert r.status_code == 422  # name_en or name_ar required
    r = await client.post("/api/v1/organiser/tiers", headers=h, json={"name_en": "X", "min_stamps": 1,
                                                                      "discount_percent": 150})
    assert r.status_code == 422


# ------------------------------------------------------------------ users

async def test_suspend_and_reactivate_with_reason(client, db):
    org = f.organiser(db)
    bu, _ = f.business(db)
    h = f.headers(org)
    r = await client.patch(f"/api/v1/organiser/users/{bu.id}", headers=h, json={"status": "suspended", "reason": "Spam"})
    assert r.json()["status"] == "suspended"
    assert (await client.get("/api/v1/me", headers=f.headers(bu))).status_code == 403
    r = await client.patch(f"/api/v1/organiser/users/{bu.id}", headers=h, json={"status": "active", "reason": "Resolved"})
    assert r.json()["status"] == "active"
    assert {"user.suspended", "user.reactivated"} <= actions(db, bu.id)
    r = await client.patch(f"/api/v1/organiser/users/{org.id}", headers=h, json={"status": "suspended", "reason": "x x"})
    assert r.json()["error"]["code"] == "CANNOT_MODIFY_SELF"


async def test_users_list_filters_and_search(client, db):
    org = f.organiser(db)
    f.business(db, name_en="Sila Honey House")
    f.student(db, full_name="Mariam Test")
    r = await client.get("/api/v1/organiser/users?role=business&q=honey", headers=f.headers(org))
    assert r.json()["total"] == 1 and r.json()["items"][0]["display_name"] == "Sila Honey House"
    r = await client.get("/api/v1/organiser/users?q=%25", headers=f.headers(org))  # LIKE wildcard is escaped
    assert r.json()["total"] == 0


async def test_create_organiser(client, db):
    org = f.organiser(db)
    r = await client.post("/api/v1/organiser/organisers", headers=f.headers(org),
                          json={"email": "new.org@rawi.test", "password": "a-strong-password"})
    assert r.status_code == 201 and r.json()["role"] == "organiser" and r.json()["status"] == "active"
    assert "organiser.created" in actions(db)


# ------------------------------------------------------------------ reports

async def test_three_open_reports_flag_user_and_never_suspend(client, db):
    org = f.organiser(db)
    target, _ = f.business(db)
    for _ in range(3):
        reporter, _ = f.student(db)
        r = await client.post("/api/v1/reports", headers=f.headers(reporter),
                              json={"target_type": "user", "target_id": str(target.id), "reason": "rude"})
        assert r.status_code == 201
    other, _ = f.business(db)
    reporter, _ = f.student(db)
    await client.post("/api/v1/reports", headers=f.headers(reporter),
                      json={"target_type": "user", "target_id": str(other.id), "reason": "spam"})
    r = await client.get("/api/v1/organiser/reports", headers=f.headers(org))
    items = r.json()["items"]
    assert items[0]["flagged"] is True and items[0]["subject_user_id"] == str(target.id)
    assert items[-1]["flagged"] is False
    db.refresh(target)
    assert target.status == "active"  # never auto-suspended

    rid = items[0]["id"]
    r = await client.patch(f"/api/v1/organiser/reports/{rid}", headers=f.headers(org), json={"status": "resolved"})
    assert r.json()["error"]["code"] == "NOTE_REQUIRED"
    r = await client.patch(f"/api/v1/organiser/reports/{rid}", headers=f.headers(org),
                           json={"status": "resolved", "note": "Warned the business"})
    assert r.json()["status"] == "resolved"
    assert "report.resolved" in actions(db)
    r = await client.patch(f"/api/v1/organiser/reports/{rid}", headers=f.headers(org),
                           json={"status": "open", "note": "x"})
    assert r.json()["error"]["code"] == "INVALID_TRANSITION"
    assert db.scalars(select(Report).where(Report.id == rid)).one().resolved_by == org.id


# ------------------------------------------------------------------ earnings

async def test_mark_paid_records_funding_source_and_is_atomic(client, db):
    org = f.organiser(db)
    _, sp = f.student(db)
    e1 = Earning(student_id=sp.id, type="gig_fee", amount_aed=300, status="owed")
    e2 = Earning(student_id=sp.id, type="commission", amount_aed=12.5, status="owed")
    e3 = Earning(student_id=sp.id, type="commission", amount_aed=5, status="void")
    db.add_all([e1, e2, e3])
    db.commit()
    h = f.headers(org)
    # A batch containing a void earning fails as a whole.
    r = await client.post("/api/v1/organiser/earnings/mark-paid", headers=h,
                          json={"ids": [str(e1.id), str(e3.id)], "funding_source": "committee"})
    assert r.json()["error"]["code"] == "INVALID_TRANSITION"
    db.expire_all()
    assert db.get(Earning, e1.id).status == "owed"

    r = await client.post("/api/v1/organiser/earnings/mark-paid", headers=h,
                          json={"ids": [str(e1.id), str(e2.id)], "funding_source": "committee", "note": "Batch 1"})
    assert r.status_code == 200
    db.expire_all()
    assert db.get(Earning, e1.id).status == "paid" and db.get(Earning, e1.id).funding_source == "committee"
    assert db.get(Earning, e1.id).paid_marked_by == org.id
    r = await client.get("/api/v1/organiser/earnings?status=paid", headers=h)
    assert r.json()["total"] == 2 and r.json()["totals_aed"]["paid"] == "312.50"
    r = await client.get(f"/api/v1/organiser/earnings?student_id={sp.id}&funding_source=committee", headers=h)
    assert r.json()["total"] == 2
    assert len([a for a in db.scalars(select(AuditLog).where(AuditLog.action == "earning.marked_paid"))]) == 2


async def test_audit_log_viewer(client, db):
    org = f.organiser(db)
    bu, _ = f.business(db, status="pending")
    await client.post(f"/api/v1/organiser/approvals/business/{bu.id}", json={"decision": "approve"},
                      headers=f.headers(org))
    r = await client.get("/api/v1/organiser/audit-log?action=business.approved", headers=f.headers(org))
    assert r.json()["total"] == 1 and r.json()["items"][0]["target_id"] == str(bu.id)


# ------------------------------------------------------------------ permissions

ORGANISER_GETS = ["/api/v1/organiser/approvals?type=business", "/api/v1/organiser/festival-editions",
                  "/api/v1/organiser/tiers", "/api/v1/organiser/users", "/api/v1/organiser/reports",
                  "/api/v1/organiser/earnings", "/api/v1/organiser/audit-log",
                  "/api/v1/organiser/dashboard/overview"]


async def test_organiser_routes_forbidden_for_other_roles(client, db):
    bu, _ = f.business(db)
    su, _ = f.student(db)
    for u in (bu, su):
        for url in ORGANISER_GETS:
            r = await client.get(url, headers=f.headers(u))
            assert r.status_code == 403, (url, u.role)
            assert r.json()["error"]["code"] == "WRONG_ROLE"
    for url in ORGANISER_GETS:
        assert (await client.get(url)).status_code == 401
