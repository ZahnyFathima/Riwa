"""Safeguarding helpers: contact redaction in message threads (brief §6, rule 3).

Minors: phones (Western/Arabic-Indic digits, spaces, dashes), emails, @handles,
wa.me / t.me / Snapchat / Instagram links, and 7+ digit numbers written out in words.
Adults: phones and emails only."""

import re
from dataclasses import dataclass, field

HIDDEN = "[hidden]"

_D = r"[0-9٠-٩۰-۹]"  # Western, Arabic-Indic, Extended Arabic-Indic
_SEP = r"[\s\-\.\(\) ‎‏]"

LINK_RE = re.compile(
    r"(?:https?://)?(?:www\.)?"
    r"(?:wa\.me|api\.whatsapp\.com|chat\.whatsapp\.com|t\.me|telegram\.me|"
    r"snapchat\.com|story\.snapchat\.com|instagram\.com|instagr\.am)"
    r"(?:/[^\s]*)?",
    re.IGNORECASE,
)
EMAIL_RE = re.compile(
    r"[A-Za-z0-9._%+\-]+\s*(?:@|\(at\)|\[at\])\s*[A-Za-z0-9\-]+(?:\s*(?:\.|\(dot\)|\[dot\])\s*[A-Za-z0-9\-]+)+",
    re.IGNORECASE,
)
HANDLE_RE = re.compile(r"(?<![\w@])@[A-Za-z0-9_.]{2,30}")
# 7+ digits, optionally led by + or 00, with separators allowed between digits.
PHONE_RE = re.compile(rf"(?:\+{_SEP}*)?{_D}(?:{_SEP}{{0,3}}{_D}){{6,}}")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_EN_WORDS = r"zero|oh|one|two|three|four|five|six|seven|eight|nine"
_AR_WORDS = (
    r"صفر|واحد|واحده|واحدة|اثنان|اثنين|إثنان|إثنين|ثنين|ثلاثة|ثلاثه|ثلاث|أربعة|اربعة|أربعه|اربعه|أربع|اربع|"
    r"خمسة|خمسه|خمس|ستة|سته|ست|سبعة|سبعه|سبع|ثمانية|ثمانيه|ثماني|ثمان|تسعة|تسعه|تسع"
)
_NUM_TOKEN = rf"(?:(?:{_EN_WORDS})\b|و?(?:{_AR_WORDS})(?![ء-ي])|{_D})"
WORD_NUMBER_RE = re.compile(
    rf"(?<![\wء-ي]){_NUM_TOKEN}(?:[\s,\-\.]+{_NUM_TOKEN}){{6,}}",
    re.IGNORECASE,
)


@dataclass
class RedactionResult:
    text: str
    kinds: list[str] = field(default_factory=list)

    @property
    def was_redacted(self) -> bool:
        return bool(self.kinds)


def _sub(pattern: re.Pattern[str], text: str, kind: str, kinds: list[str], skip=None) -> str:
    def repl(m: re.Match[str]) -> str:
        if skip and skip(m.group(0)):
            return m.group(0)
        if kind not in kinds:
            kinds.append(kind)
        return HIDDEN

    return pattern.sub(repl, text)


def _is_date(s: str) -> bool:
    return bool(ISO_DATE_RE.match(s.strip()))


def redact(text: str, *, minor: bool) -> RedactionResult:
    kinds: list[str] = []
    out = text
    if minor:
        out = _sub(LINK_RE, out, "link", kinds)
    out = _sub(EMAIL_RE, out, "email", kinds)
    if minor:
        out = _sub(HANDLE_RE, out, "handle", kinds)
    out = _sub(PHONE_RE, out, "phone", kinds, skip=_is_date)
    if minor:
        out = _sub(WORD_NUMBER_RE, out, "written_number", kinds)
    return RedactionResult(out, kinds)
