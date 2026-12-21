"""Spoken-language support: current language, fixed phrases, local user name, dates.

The language is read from ``ULTRON_LANGUAGE`` on every call (``load_env()`` may
populate it after import). Unknown values fall back to English.
"""

from __future__ import annotations

import os
import re
from datetime import datetime
from typing import Literal

PLACEHOLDER = "NOMEUTENTE"

_PHRASES: dict[str, dict[str, str]] = {
    "yes_name": {"it": f"Sì, {PLACEHOLDER}?", "en": "Yes, sir?"},
    "online": {"it": "Ultron è attivo.", "en": "Ultron online."},
    "cancelled": {"it": "Va bene, annullato.", "en": "Okay, cancelled."},
    "draft_discarded": {
        "it": "Va bene, ho scartato la bozza.",
        "en": "Okay, I've discarded that draft.",
    },
    "done": {"it": "Fatto.", "en": "Done."},
    "action_disabled": {
        "it": "Quell'azione è disattivata.",
        "en": "That action is disabled.",
    },
}

_DAYS = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
_MONTHS = [
    "gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno",
    "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre",
]  # fmt: skip

# Ordered (anchored pattern, replacement) list; first match wins. Extend here.
_LOCALIZE: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"Okay, cancelled\."), "Va bene, annullato."),
    (re.compile(r"Done\."), "Fatto."),
    (
        re.compile(
            r"I'm about to close (?P<name>.+?) \((?P<n>\d+) processes\)\. "
            r"Say yes to close it, or cancel\."
        ),
        r"Sto per chiudere \g<name> (\g<n> processi). "
        r"Dimmi sì per confermare, oppure annulla.",
    ),
]


def current() -> Literal["it", "en"]:
    return (
        "it" if os.environ.get("ULTRON_LANGUAGE", "").strip().lower() == "it" else "en"
    )


def user_name() -> str:
    return os.environ.get("ULTRON_CREATOR", "").strip()


def t(key: str) -> str:
    return _PHRASES[key][current()]


def fill_name(text: str) -> str:
    name = user_name()
    if name:
        return text.replace(PLACEHOLDER, name)
    if PLACEHOLDER not in text:
        return text
    # Drop the placeholder with a preceding ", " or " ", else with a following ", ".
    text = re.sub(rf"(?:,\s*|\s+){PLACEHOLDER}", "", text)
    text = re.sub(rf"{PLACEHOLDER}\s*,\s*", "", text)
    text = text.replace(PLACEHOLDER, "")
    text = re.sub(r"\s{2,}", " ", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text).strip()
    return text[:1].upper() + text[1:] if text else text


def now_text(dt: datetime) -> str:
    if current() == "it":
        day, month = _DAYS[dt.weekday()], _MONTHS[dt.month - 1]
        return f"{day} {dt.day} {month} {dt.year}, {dt:%H:%M}"
    return f"{dt:%A %d %B %Y, %I:%M %p}"


def localize(text: str) -> str:
    if current() != "it":
        return text
    for pattern, repl in _LOCALIZE:
        if pattern.fullmatch(text):
            return pattern.sub(repl, text)
    return text
