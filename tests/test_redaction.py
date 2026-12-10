import pytest

from app.services.safeguarding import HIDDEN, redact


@pytest.mark.parametrize("text", [
    "call me 0501234567",
    "my number is +971 50 123 4567",
    "whatsapp 050-123-4567",
    "رقمي ٠٥٠١٢٣٤٥٦٧",
    "رقمي ٠٥٠ ١٢٣ ٤٥٦٧",
    "number: 00971 50 123 4567",
    "(050) 123.4567",
])
def test_phones_hidden_for_minors_and_adults(text):
    for minor in (True, False):
        r = redact(text, minor=minor)
        assert HIDDEN in r.text, (text, minor, r.text)
        assert "phone" in r.kinds
        assert not any(c.isdigit() and c not in "" for c in r.text.replace(HIDDEN, "")), r.text


@pytest.mark.parametrize("text", ["mail sara.k@example.com now", "sara (at) gmail (dot) com"])
def test_emails_hidden_for_everyone(text):
    for minor in (True, False):
        r = redact(text, minor=minor)
        assert HIDDEN in r.text and "email" in r.kinds
        assert "@" not in r.text and "gmail" not in r.text


@pytest.mark.parametrize("text,kind", [
    ("follow @sara_films", "handle"),
    ("message me on wa.me/971501234567", "link"),
    ("https://t.me/sarafilms", "link"),
    ("my snap snapchat.com/add/sara", "link"),
    ("see https://www.instagram.com/sara.films/", "link"),
    ("zero five zero one two three four five six seven", "written_number"),
    ("صفر خمسة صفر واحد اثنين ثلاثة أربعة", "written_number"),
])
def test_minor_only_rules(text, kind):
    minor = redact(text, minor=True)
    assert HIDDEN in minor.text and kind in minor.kinds, minor
    adult = redact(text, minor=False)
    assert kind not in adult.kinds, adult


def test_handle_link_and_written_number_left_for_adults():
    text = "follow @sara_films and see instagram.com/sara"
    assert redact(text, minor=False).text == text


def test_normal_text_untouched():
    for text in [
        "Let's meet on 2026-12-10 at 10:30 at the festival gate.",
        "The fee is 300 AED for 3 reels.",
        "نلتقي في السوق الساعة ١٠ صباحًا",
        "I have one or two questions",
    ]:
        r = redact(text, minor=True)
        assert r.text == text and not r.was_redacted, r
