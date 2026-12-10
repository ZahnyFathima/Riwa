import pytest
from sqlalchemy import select, text

from app.models import NotificationOutbox
from app.services.common import normalize_phone
from app.services.notifications import enqueue, process_outbox

pytestmark = pytest.mark.anyio


async def test_health(client):
    r = await client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


async def test_unknown_api_route_uses_error_envelope(client):
    r = await client.get("/api/v1/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"


def test_outbox_worker_marks_sent_and_scrubs_links(db):
    enqueue(db, "guardian.consent_request", {"link": "http://x/consent/SECRET", "name": "Sara"},
            recipient="+971500000000", channel="sms")
    db.commit()
    assert process_outbox(db) == 1
    item = db.scalars(select(NotificationOutbox)).one()
    assert item.status == "sent" and item.sent_at is not None
    assert item.payload["link"] == "[sent]"
    assert item.payload["name"] == "Sara"
    assert process_outbox(db) == 0


def test_every_table_has_rls_enabled(db):
    """Supabase: tables in `public` must have RLS on so the auto-generated Data API can't read them."""
    rows = db.execute(text(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind = 'r' AND NOT c.relrowsecurity"
    )).all()
    assert rows == []


@pytest.mark.parametrize("raw,expected", [
    ("0501234567", "+971501234567"),
    ("+971 50 123 4567", "+971501234567"),
    ("00971501234567", "+971501234567"),
    ("٠٥٠١٢٣٤٥٦٧", "+971501234567"),
    ("۰۵۰-۱۲۳-۴۵۶۷", "+971501234567"),
    ("+44 20 7946 0958", "+442079460958"),
])
def test_phone_normalisation(raw, expected):
    assert normalize_phone(raw) == expected


def test_phone_rejects_garbage():
    from app.errors import ApiError

    for bad in ["abc", "+1", "12"]:
        with pytest.raises(ApiError):
            normalize_phone(bad)


def test_every_error_code_is_translated():
    """Every ApiError code raised anywhere in app/ has an English and an Arabic message."""
    import json
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent / "app"
    raised = set()
    for path in root.rglob("*.py"):
        raised |= set(re.findall(r'ApiError\(\s*\d{3}\s*,\s*"([A-Z_]+)"', path.read_text(encoding="utf-8")))
    assert raised, "pattern found nothing"
    for lang in ("en", "ar"):
        messages = json.loads((root / "i18n" / f"{lang}.json").read_text(encoding="utf-8"))
        missing = raised - set(messages)
        assert not missing, (lang, sorted(missing))
