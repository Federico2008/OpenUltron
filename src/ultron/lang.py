"""Spoken-language support: current language, fixed phrases, local user name, dates.

The language is read from ``ULTRON_LANGUAGE`` on every call (``load_env()`` may
populate it after import). Unknown values fall back to English.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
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
_LOCALIZE: list[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]]] = [
    (re.compile(r"Okay, cancelled\."), "Va bene, annullato."),
    (re.compile(r"Done\."), "Fatto."),
    (
        re.compile(
            r"I'm about to close (?P<name>.+?) \((?P<n>\d+) process(?:es)?\)\. "
            r"Say yes to close it, or cancel\."
        ),
        lambda m: (
            f"Sto per chiudere {m['name']} ({m['n']} "
            f"{'processo' if m['n'] == '1' else 'processi'}). "
            "Dimmi sì per confermare, oppure annulla."
        ),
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
    ph = rf"{PLACEHOLDER}\b"
    # Leading placeholder: drop it with a following comma, capitalise the rest.
    m = re.match(rf"{ph}[ \t]*,?[ \t]*", text)
    if m:
        text = text[m.end() :]
        return text[:1].upper() + text[1:]
    # Mid-text: drop it with the preceding ", " or " ".
    text = re.sub(rf"(?:[ \t]*,[ \t]+|[ \t]+){ph}", "", text)
    # Any other occurrence (e.g. start of a later line).
    return re.sub(rf"{ph}[ \t]*,?[ \t]*", "", text)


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
