"""One yes per task for commands that arrive from WhatsApp.

Risky tools (PC control, browser, files, calendar writes, drafts...) are held
until Federico says SI to a plan. The yes lasts 10 minutes, or until the task
ends, STOP, or a new request. Definitive actions (send, delete, buy, install,
power off) keep their own "confirm" drafts and always need their own yes.
Local conversations are never touched.
"""

from __future__ import annotations

import threading
import time
import unicodedata
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from ultron.server import pilot_mode

REMOTE_CONV = "whatsapp"
WAIT_SECONDS = 120  # the plan waits this long for a yes
PERMISSION_SECONDS = 600
ASK = "\n\nRispondi SÌ per confermare (scade tra 2 minuti)."
STOPPED = "🤖 Fermato."
CANCELLED = "Va bene, annullato."
SYSTEM_NOTE = "L'utente scrive da WhatsApp e non è necessariamente davanti al PC."
APPROVED_NOTE = "The user approved the plan; carry it out now."
EARLY = "Il tuo sì è arrivato prima della domanda, quindi non vale."
# A yes must be written after its question. Message times come from WhatsApp, the
# question's from this PC: 5 s covers a PC clock slightly off, and nobody reads a plan
# and answers it in less, so an older "ok" about something else hardly slips through.
CLOCK_SKEW_SECONDS = 5
STOPPED_TEXT = "STOPPED: the user stopped this task. Run no more tools and end now."
HELD_TEXT = (
    "HELD: remote request. Do NOT run tools now. In one or two short lines tell "
    "the user the whole plan you will carry out, in Italian."
)

RISKY: frozenset[str] = frozenset(
    {
        "pilot",
        "open_website",
        "open_app",
        "lock_pc",
        "sentinel_mode",
        "bugbounty_scope",
        "bugbounty_recon",
        "desktop_click",
        "desktop_type",
        "desktop_keys",
        "desktop_point",
        "browser_open",
        "browser_click",
        "browser_type",
        "browser_key",
        "browser_devtools",
        "open_file",
        "move_file",
        "close_app",
        "clean_temp_files",
        "set_startup_app",
        "power",
        "self_dev",
        "bugbounty_scan",
        "add_calendar_event",
        "update_calendar_event",
        "delete_calendar_event",
        "draft_email",
        # instant commands that are no tool (ultron_brain._Local)
        "pilot_on",
        "vision_on",
        "restart",
        "voice_setup",
    }
)

_LOCK = threading.RLock()
_PENDING: dict[str, float] = {}  # conv -> when the plan was held
_PERMIT: dict[str, float] = {}  # conv -> permission valid until
_REQUEST: dict[str, str] = {}  # conv -> the user's last real request
_ASKED: set[str] = set()  # a plan was just held: finish_reply adds the question
_SHOWN: dict[str, float] = {}  # conv -> when the question was put to the user
_TASK = threading.local()  # the command this thread is running


@contextmanager
def task(
    cancelled: Callable[[], bool] | None = None, ts: float | None = None
) -> Iterator[None]:
    """The command of this thread: whether a STOP came after it, when it was written."""
    _TASK.cancelled, _TASK.ts = cancelled, ts
    try:
        yield
    finally:
        _TASK.cancelled = _TASK.ts = None


def cancelled(conv: str) -> bool:
    """A STOP came after the command this thread is running."""
    check = getattr(_TASK, "cancelled", None)
    return is_remote(conv) and check is not None and check()


def reset() -> None:
    with _LOCK:
        _SHOWN.clear()
        _PENDING.clear()
        _PERMIT.clear()
        _REQUEST.clear()
        _ASKED.clear()


def is_remote(conv: str) -> bool:
    return conv == REMOTE_CONV


def _plain(text: str) -> str:
    """Accent-insensitive: 'SÌ', 'sí' and 'si' all read 'si'."""
    nfd = unicodedata.normalize("NFD", text)
    return "".join(c for c in nfd if not unicodedata.combining(c))


def _is_yes(text: str) -> bool:
    from ultron.server import ultron_brain

    return bool(ultron_brain._YES.match(_plain(text)))


def _is_no(text: str) -> bool:
    from ultron.server import ultron_brain

    return bool(ultron_brain._NO.match(_plain(text)))


def _is_stop(text: str) -> bool:
    from ultron import whatsapp_link

    return whatsapp_link.is_stop(text)


def remember_request(conv: str, text: str) -> None:
    with _LOCK:
        _REQUEST[conv] = text


def gate(
    conv: str, name: str, args: dict[str, Any], now: Any = time.time
) -> str | None:
    """None: run it. A string: the action is held, this is the tool result."""
    if not is_remote(conv):
        return None
    t = now()
    # Under the lock: a STOP that comes right after this check clears what it adds.
    with _LOCK:
        if cancelled(conv):
            return STOPPED_TEXT
        if name not in RISKY:
            return None
        if _PERMIT.get(conv, 0.0) > t:
            return None
        if conv not in _PENDING or t - _PENDING[conv] > WAIT_SECONDS:
            _PENDING[conv] = t
        _ASKED.add(conv)
    return HELD_TEXT


def is_held(result: str) -> bool:
    return isinstance(result, str) and result.startswith("HELD")


def strip_note(text: str) -> str:
    """The request without the 'approved' note added when a plan is replayed."""
    return text.split(f"\n\n[{APPROVED_NOTE}]")[0]


def hold_plan(conv: str, request: str, now: Any = time.time) -> None:
    """A plan waiting for a yes (e.g. Pilot's "continue?"): a yes replays `request`."""
    with _LOCK:
        if cancelled(conv):
            return
        _REQUEST[conv] = request
        _PENDING[conv] = now()
        _ASKED.add(conv)


def ask(conv: str) -> None:
    """The reply holds a definitive action (a draft): end it with the question."""
    with _LOCK:
        if not cancelled(conv):
            _ASKED.add(conv)


def revoke(conv: str) -> None:
    with _LOCK:
        _SHOWN.pop(conv, None)
        _PERMIT.pop(conv, None)
        _PENDING.pop(conv, None)
        _ASKED.discard(conv)


def _early_yes(conv: str, last: str, yes: bool, t: float) -> str | None:
    """The answer to a yes written before its question was shown (it approves nothing
    and the question stays), or None."""
    from ultron.server import ultron_brain

    ts, shown = getattr(_TASK, "ts", None), _SHOWN.get(conv)
    if ts is None or shown is None or ts >= shown - CLOCK_SKEW_SECONDS:
        return None
    draft, pending = ultron_brain._DRAFTS.get(conv), _PENDING.get(conv)
    if draft is not None and t - draft.get("ts", t) <= ultron_brain.PENDING_SECONDS:
        if not (yes or ultron_brain._restates(last, draft.get("say", ""))):
            return None
        draft["ts"] = t
        plan = ultron_brain._announce(draft)
    elif yes and pending is not None and t - pending <= WAIT_SECONDS:
        _PENDING[conv] = t
        plan = f"Farò questo: {_REQUEST.get(conv, '').strip()}."
    else:
        return None
    return f"{EARLY} {plan}{ASK}"


def before_reply(conv: str, last: str, now: Any = time.time) -> tuple[str | None, str]:
    """(direct answer or None, message to process)."""
    if not is_remote(conv):
        return None, last
    t = now()
    if _is_stop(last):
        pilot_mode.request_stop("Fermato da WhatsApp")
        revoke(conv)
        try:  # a half-ready send/delete must not survive a STOP
            from ultron.server import ultron_brain

            ultron_brain._DRAFTS.pop(conv, None)
        except Exception:  # noqa: BLE001, S110
            pass
        return STOPPED, last
    yes, no = _is_yes(last), _is_no(last)
    with _LOCK:
        _ASKED.discard(conv)  # a new turn starts: no question owed yet
        if (early := _early_yes(conv, last, yes, t)) is not None:
            return early, last
        _SHOWN.pop(conv, None)
        pending = _PENDING.pop(conv, None)
        if pending is not None and t - pending <= WAIT_SECONDS:
            if yes:
                _PERMIT[conv] = t + PERMISSION_SECONDS
                request = _REQUEST.get(conv, "")
                return None, f"{request}\n\n[{APPROVED_NOTE}]" if request else last
            if no:
                return CANCELLED, last
        # a plan that expired or got another answer is dropped
        if yes:
            return None, last  # a yes is no new request: keep any permission
        _PERMIT.pop(conv, None)  # a new request revokes the permission
        _REQUEST[conv] = last
    return None, last


def finish_reply(conv: str, text: str) -> str:
    if not is_remote(conv):
        return text
    from ultron.server import ultron_brain

    with _LOCK:
        # never show the tool's English note, nor a question about nothing
        if is_held(text) or "HELD:" in text or (conv in _ASKED and not text.strip()):
            text = (
                f"Farò questo: {_REQUEST.get(conv, '').strip() or 'quanto richiesto'}."
            )
            _ASKED.add(conv)
        if conv in _ASKED or conv in ultron_brain._DRAFTS:
            _SHOWN.setdefault(conv, time.time())
        if conv in _ASKED:
            _ASKED.discard(conv)
            return text.rstrip() + ASK
        _PERMIT.pop(conv, None)  # task over: the permission ends with it
    return text


def prepare(conv: str, messages: list[dict[str, Any]]):
    """For ultron_brain.reply: (direct answer or None, messages to answer)."""
    idx = next(
        (
            i
            for i in range(len(messages) - 1, -1, -1)
            if messages[i].get("role") == "user"
        ),
        None,
    )
    if idx is None:
        return None, messages
    last = messages[idx].get("content") or ""
    if not isinstance(last, str):
        return None, messages
    direct, todo = before_reply(conv, last)
    if direct is not None:
        return direct, messages
    out = list(messages)
    out[idx] = {**out[idx], "content": todo}
    return None, [{"role": "system", "content": SYSTEM_NOTE}, *out]
