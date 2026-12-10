import time

import pytest

from app.config import get_settings
from app.services import qr
from tests import factories as f


@pytest.fixture
def stall(db):
    _, biz = f.business(db)
    return f.stall(db, biz, f.edition(db))


def test_current_and_previous_step_verify(db, stall):
    step = get_settings().qr_step_seconds
    now = time.time()
    token, expires_in = qr.generate_token(stall, now)
    assert 1 <= expires_in <= step
    assert token.startswith(f"rawi:s:{stall.id}:")
    assert qr.verify_token(db, token, now).id == stall.id
    # A token from the previous step is still accepted...
    assert qr.verify_token(db, token, now + step).id == stall.id


def test_two_steps_old_fails(db, stall):
    step = get_settings().qr_step_seconds
    now = time.time()
    token, _ = qr.generate_token(stall, now)
    assert qr.verify_token(db, token, now + 2 * step) is None


def test_future_step_fails(db, stall):
    step = get_settings().qr_step_seconds
    now = time.time()
    token, _ = qr.generate_token(stall, now + step)
    assert qr.verify_token(db, token, now) is None


def test_other_stall_fails(db, stall):
    _, biz2 = f.business(db)
    ed2 = f.edition(db, current=False)
    other = f.stall(db, biz2, ed2)
    now = time.time()
    token, _ = qr.generate_token(stall, now)
    # Same step and signature but claiming another stall's id.
    forged = token.replace(str(stall.id), str(other.id))
    assert qr.verify_token(db, forged, now) is None


def test_tampered_signature_fails(db, stall):
    now = time.time()
    token, _ = qr.generate_token(stall, now)
    sig = token.rsplit(":", 1)[1]
    flipped = ("A" if sig[0] != "A" else "B") + sig[1:]
    assert qr.verify_token(db, token.rsplit(":", 1)[0] + ":" + flipped, now) is None


def test_malformed_and_inactive(db, stall):
    now = time.time()
    for bad in ["", "rawi:s:x:y:z", "garbage", "rawi:e:" + str(stall.id) + ":1:abc", "a" * 500]:
        assert qr.verify_token(db, bad, now) is None
    token, _ = qr.generate_token(stall, now)
    stall.is_active = False
    db.commit()
    assert qr.verify_token(db, token, now) is None


def test_png_data_url():
    assert qr.png_data_url("rawi:s:test:1:abc").startswith("data:image/png;base64,")
