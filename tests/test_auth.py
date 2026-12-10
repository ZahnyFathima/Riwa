import pytest
from sqlalchemy import select

from app.models import AuditLog, BusinessProfile, RefreshToken, StudentProfile, User
from tests import factories as f

pytestmark = pytest.mark.anyio

BIZ = {"email": "Farm@Example.test", "password": "longpassword1", "role": "business",
       "business": {"name_en": "Nakheel Farm", "category": "farm"}}


async def test_register_business_starts_pending_and_logs_in(client, db):
    r = await client.post("/api/v1/auth/register", json=BIZ)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["user"]["status"] == "pending"
    assert body["user"]["email"] == "farm@example.test"
    assert "rawi_refresh" in r.headers.get("set-cookie", "")
    assert "httponly" in r.headers["set-cookie"].lower()
    assert "password" not in r.text
    user = db.scalars(select(User).where(User.email == "farm@example.test")).one()
    assert db.scalars(select(BusinessProfile).where(BusinessProfile.user_id == user.id)).one()


async def test_register_rejects_duplicate_email(client):
    assert (await client.post("/api/v1/auth/register", json=BIZ)).status_code == 201
    r = await client.post("/api/v1/auth/register", json=BIZ)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "EMAIL_TAKEN"


async def test_organisers_cannot_self_register(client):
    r = await client.post("/api/v1/auth/register", json={**BIZ, "role": "organiser"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_student_register_min_age_and_arabic_digits_phone(client, db):
    dob = f.birthday_for_age(15).isoformat()
    r = await client.post("/api/v1/auth/register", json={
        "email": "s@example.test", "password": "longpassword1", "role": "student",
        "phone": "٠٥٠ ١٢٣ ٤٥٦٧",
        "student": {"full_name": "Sara Test", "date_of_birth": dob, "education_level": "school"},
    })
    assert r.status_code == 201, r.text
    assert r.json()["user"]["phone"] == "+971501234567"
    too_young = f.birthday_for_age(12).isoformat()
    r = await client.post("/api/v1/auth/register", json={
        "email": "kid@example.test", "password": "longpassword1", "role": "student",
        "student": {"full_name": "Kid", "date_of_birth": too_young, "education_level": "school"},
    })
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "TOO_YOUNG"
    assert db.scalars(select(StudentProfile)).all().__len__() == 1


async def test_login_refresh_rotation_and_reuse_detection(client, db):
    await client.post("/api/v1/auth/register", json=BIZ)
    r = await client.post("/api/v1/auth/login", json={"email": "farm@example.test", "password": "longpassword1"})
    assert r.status_code == 200
    first = r.json()["refresh_token"]

    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": first})
    assert r.status_code == 200
    second = r.json()["refresh_token"]
    assert second != first

    # Re-using the rotated token is treated as theft: everything is revoked.
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": first})
    assert r.status_code == 401
    r = await client.post("/api/v1/auth/refresh", json={"refresh_token": second})
    assert r.status_code == 401
    assert all(t.revoked_at for t in db.scalars(select(RefreshToken)).all())


async def test_refresh_via_cookie_and_logout(client):
    await client.post("/api/v1/auth/register", json=BIZ)
    r = await client.post("/api/v1/auth/login", json={"email": "farm@example.test", "password": "longpassword1"})
    token = r.json()["refresh_token"]
    client.cookies.set("rawi_refresh", token, path="/api/v1/auth")
    r = await client.post("/api/v1/auth/refresh")
    assert r.status_code == 200
    new = r.json()["refresh_token"]
    r = await client.post("/api/v1/auth/logout", json={"refresh_token": new})
    assert r.status_code == 204
    assert (await client.post("/api/v1/auth/refresh", json={"refresh_token": new})).status_code == 401


async def test_wrong_password_and_unknown_email_look_the_same(client):
    await client.post("/api/v1/auth/register", json=BIZ)
    a = await client.post("/api/v1/auth/login", json={"email": "farm@example.test", "password": "nope-nope"})
    b = await client.post("/api/v1/auth/login", json={"email": "nobody@example.test", "password": "nope-nope"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


async def test_me_and_suspended_user_blocked(client, db):
    u, _ = f.business(db)
    r = await client.get("/api/v1/me", headers=f.headers(u))
    assert r.status_code == 200 and r.json()["id"] == str(u.id)
    u.status = "suspended"
    db.commit()
    r = await client.get("/api/v1/me", headers=f.headers(u))
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "ACCOUNT_SUSPENDED"


async def test_bad_tokens_rejected(client):
    assert (await client.get("/api/v1/me")).status_code == 401
    r = await client.get("/api/v1/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "INVALID_TOKEN"


async def test_rejected_user_can_resubmit(client, db):
    u, _ = f.business(db, status="rejected")
    r = await client.post("/api/v1/me/resubmit", headers=f.headers(u))
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert db.scalars(select(AuditLog).where(AuditLog.action == "user.resubmitted")).one()
    # Pending users can't resubmit again (only rejected -> pending is allowed).
    r = await client.post("/api/v1/me/resubmit", headers=f.headers(u))
    assert r.json()["error"]["code"] == "INVALID_TRANSITION"


async def test_errors_are_localised(client):
    r = await client.get("/api/v1/me", headers={"Accept-Language": "ar"})
    assert r.json()["error"]["code"] == "NOT_AUTHENTICATED"
    assert r.json()["error"]["message"] == "يرجى تسجيل الدخول."
    r = await client.get("/api/v1/me", headers={"Accept-Language": "en-GB,en;q=0.9"})
    assert r.json()["error"]["message"] == "Please log in."


async def test_security_headers_present(client):
    r = await client.get("/api/v1/me")
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["referrer-policy"] == "no-referrer"
    # Pages are strict (no inline or third-party scripts); only the API docs pages are looser.
    page = await client.get("/index.html")
    assert "script-src 'self';" in page.headers["content-security-policy"]
    docs = await client.get("/docs")
    assert "https://cdn.jsdelivr.net" in docs.headers["content-security-policy"]


async def test_login_rate_limit_lockout(client, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    await client.post("/api/v1/auth/register", json=BIZ)
    for _ in range(5):
        await client.post("/api/v1/auth/login", json={"email": "farm@example.test", "password": "wrong-pass"})
    r = await client.post("/api/v1/auth/login", json={"email": "farm@example.test", "password": "longpassword1"})
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "LOGIN_LOCKED"
