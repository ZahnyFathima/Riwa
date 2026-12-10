import json
from functools import lru_cache
from pathlib import Path
from typing import Any

SUPPORTED = ("en", "ar")
_DIR = Path(__file__).parent


@lru_cache
def _catalog(lang: str) -> dict[str, str]:
    with open(_DIR / f"{lang}.json", encoding="utf-8") as f:
        return json.load(f)


def translate(code: str, lang: str, **params: Any) -> str:
    lang = lang if lang in SUPPORTED else "en"
    template = _catalog(lang).get(code) or _catalog("en").get(code) or code
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError):
        return template


def pick_lang(accept_language: str | None, user_pref: str | None, default: str) -> str:
    """A logged-in user's preferred_lang wins; otherwise the first supported Accept-Language."""
    if user_pref in SUPPORTED:
        return user_pref  # type: ignore[return-value]
    if accept_language:
        for part in accept_language.split(","):
            tag = part.split(";")[0].strip().lower()[:2]
            if tag in SUPPORTED:
                return tag
    return default
