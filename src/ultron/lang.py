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
    "who_am_i": {
        "it": f"Sono Ultron, {PLACEHOLDER}, un'intelligenza artificiale "
        "creata dal tuo creatore.",
        "en": "I am Ultron, sir, an Artificial Intelligence created by your creator.",
    },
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


_POWER_IT = {
    "sleep": ("mettere il PC in stop", "metterlo in stop"),
    "restart": ("riavviare il PC", "riavviarlo"),
    "shut down": ("spegnere il PC", "spegnerlo"),
}


def _why_it(why: str) -> str:
    if why == "this text box":
        return "questa casella di testo"
    if m := re.fullmatch(r"the text box (“.*”)", why):
        return f"la casella di testo {m[1]}"
    if m := re.fullmatch(r"the (“.*”) button", why):
        return f"il pulsante {m[1]}"
    return why


# Ordered (anchored pattern, replacement) list; first match wins. Extend here.
_LOCALIZE: list[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]]] = [
    (re.compile(r"Okay, cancelled\."), "Va bene, annullato."),
    (re.compile(r"Done\."), "Fatto."),
    (
        re.compile(
            r"I'm about to close (?P<name>.+?) \((?P<n>\d+) process(?:es)?\)\. "
            r"(?P<warn>Unsaved work there may be lost\. )?"
            r"Say yes to close it, or cancel\."
        ),
        lambda m: (
            f"Sto per chiudere {m['name']} ({m['n']} "
            f"{'processo' if m['n'] == '1' else 'processi'}). "
            + ("Il lavoro non salvato potrebbe andare perso. " if m["warn"] else "")
            + "Dimmi sì per confermare, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to click (?P<t>“.+?”) in (?P<w>.+?)\. "
            r"That may delete, send, buy, install or change something\. "
            r"Say yes to click it, or cancel\."
        ),
        lambda m: (
            f"Sto per fare clic su {m['t']} in {m['w']}. Potrebbe eliminare, inviare, "
            "acquistare, installare o modificare qualcosa. "
            "Dimmi sì per procedere, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to click (?P<t>“.+?”) in the Ultron browser\. "
            r"That may buy, send, submit or change something\. "
            r"Say yes to click it, or cancel\."
        ),
        lambda m: (
            f"Sto per fare clic su {m['t']} nel browser di Ultron. "
            "Potrebbe acquistare, inviare, confermare o modificare qualcosa. "
            "Dimmi sì per procedere, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to press (?P<k>\S+) in (?P<w>.+?)\. "
            r"That can close or delete things\. Say yes to press it, or cancel\."
        ),
        lambda m: (
            f"Sto per premere {m['k']} in "
            f"{'la finestra attiva' if m['w'] == 'the active window' else m['w']}. "
            "Potrebbe chiudere o eliminare qualcosa. "
            "Dimmi sì per premere, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to press (?P<k>\S+) in (?P<w>.+?)\. With (?P<why>.+?) there, "
            r"that may send, post or submit what's typed\. "
            r"Say yes to press it, or cancel\."
        ),
        lambda m: (
            f"Sto per premere {m['k']} in {m['w']}. Con {_why_it(m['why'])} lì, "
            "potrebbe inviare, pubblicare o confermare quanto scritto. "
            "Dimmi sì per premere, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'd like to open (?P<h>.+?)(?P<b> in the Ultron browser)?\. "
            r"Say yes to open it, or cancel\."
        ),
        lambda m: (
            f"Vorrei aprire {m['h']}{' nel browser di Ultron' if m['b'] else ''}. "
            "Dimmi sì per aprirlo, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I can delete (?P<n>\d+) temp files older than a day, "
            r"freeing about (?P<mb>\d+) MB\. Say yes to clean them, or cancel\."
        ),
        lambda m: (
            f"Posso eliminare {m['n']} file temporanei più vecchi di un giorno, "
            f"liberando circa {m['mb']} MB. Dimmi sì per pulirli, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to (?P<v>enable|disable) (?P<n>.+?) starting with Windows\. "
            r"Say yes to confirm, or cancel\."
        ),
        lambda m: (
            f"Sto per {'attivare' if m['v'] == 'enable' else 'disattivare'} {m['n']} "
            "all'avvio di Windows. Dimmi sì per confermare, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to move (?P<f>.+?) to (?P<d>.+?)\. "
            r"Say yes to move it, or cancel\."
        ),
        lambda m: (
            f"Sto per spostare {m['f']} in {m['d']}. "
            "Dimmi sì per spostarlo, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"(?P<f>.+?) is a program or script; opening it runs it\. "
            r"Say yes to run it, or cancel\."
        ),
        lambda m: (
            f"{m['f']} è un programma o uno script: aprirlo lo esegue. "
            "Dimmi sì per eseguirlo, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to (?P<a>sleep|restart|shut down) the PC\. "
            r"Unsaved work may be lost\. Say yes to (?P=a), or cancel\."
        ),
        lambda m: (
            f"Sto per {_POWER_IT[m['a']][0]}. Il lavoro non salvato potrebbe andare "
            f"perso. Dimmi sì per {_POWER_IT[m['a']][1]}, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"A deep scan of (?P<h>.+?) sends many active requests "
            r"\(sensitive-path probes(?P<nu> and nuclei)?\)\. It's in scope\. "
            r"Say yes to run it, or cancel\."
        ),
        lambda m: (
            f"Una scansione approfondita di {m['h']} invia molte richieste attive "
            f"(sonde su percorsi sensibili{' e nuclei' if m['nu'] else ''}). "
            "È nel perimetro autorizzato. Dimmi sì per eseguirla, oppure annulla."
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
    return _fill(text, user_name())


def strip_name(text: str) -> str:
    """Drop the placeholder (and its comma), e.g. from web-search queries."""
    return _fill(text, "")


def _fill(text: str, name: str) -> str:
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


_PARTICLES = set(
    "del dal dei della dello delle degli di da de la lo le il san santo van von der "
    "du dell".split()
)


def mask_name(text: str) -> str:
    """Italian mode: the real name (whole, and each part of 3+ letters) becomes the
    placeholder before anything goes to the cloud (English never had it in prompts)."""
    name = user_name()
    if current() != "it" or not name:
        return text
    out = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", PLACEHOLDER, text, flags=re.I)
    # Single parts only when capitalised and not a particle ("della" stays a word).
    parts = {
        p.capitalize()
        for p in re.split(r"\W+", name)
        if len(p) >= 3 and p.lower() not in _PARTICLES
    }
    if parts:
        alt = "|".join(re.escape(p) for p in sorted(parts, key=len, reverse=True))
        out = re.sub(rf"(?<!\w)(?:{alt})(?!\w)", PLACEHOLDER, out)
    return out


def mask_messages(messages: list) -> list:
    """Copy of chat messages with every string (content, text parts) masked."""
    if current() != "it" or not user_name():
        return messages
    out = []
    for m in messages:
        c = m.get("content")
        if isinstance(c, str):
            m = {**m, "content": mask_name(c)}
        elif isinstance(c, list):
            m = {
                **m,
                "content": [
                    {**p, "text": mask_name(p["text"])}
                    if isinstance(p, dict) and isinstance(p.get("text"), str)
                    else p
                    for p in c
                ],
            }
        out.append(m)
    return out
