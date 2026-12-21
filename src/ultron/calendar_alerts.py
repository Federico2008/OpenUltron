"""Avvisi del calendario: riepilogo serale (21:00) e avviso 15 minuti prima.

``tick`` non solleva mai eccezioni e nei log finisce solo il nome dell'errore,
mai il contenuto degli eventi. Un errore non segna nulla come già avvisato.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from ultron import gcal_link, notify

logger = logging.getLogger(__name__)

ALERT_MIN = 15
SUMMARY_FROM_HOUR = 21
INTERVAL_S = 300

_run_lock = threading.Lock()
_last_run: float | None = None  # None: mai eseguito


def _summary_text(events: list[gcal_link.Event]) -> str:
    parts = []
    for e in events:
        if e.all_day:
            parts.append(f"Tutto il giorno: {e.title}")
        else:
            loc = f" ({e.location})" if e.location else ""
            parts.append(f"{e.start.astimezone():%H:%M} {e.title}{loc}")
    return "📅 Domani: " + " · ".join(parts)


def _tomorrow_events(
    now: datetime, events: Callable[[datetime, datetime], list[gcal_link.Event]]
) -> list[gcal_link.Event]:
    first = now.date() + timedelta(days=1)
    start = datetime.combine(first, datetime.min.time()).astimezone()
    end = datetime.combine(first + timedelta(days=1), datetime.min.time()).astimezone()
    seen: set[tuple[str, datetime]] = set()
    out = []
    for e in events(start, end):
        if e.all_day:
            if not (e.start < end and e.end > start):
                continue
        elif not (start <= e.start < end):
            continue  # iniziato prima di domani: non è "di domani"
        k = (e.id, e.start.astimezone(timezone.utc))
        if k in seen:
            continue
        seen.add(k)
        out.append(e)
    out.sort(key=lambda e: (not e.all_day, e.start))
    return out


def _summary(now, events, send) -> None:
    day = now.date() + timedelta(days=1)
    key = f"summary:{day.isoformat()}"
    if now.hour < SUMMARY_FROM_HOUR:
        return
    from ultron.server import assistant_tools

    if assistant_tools._kv(f"notified:{key}") is not None:
        return  # già inviato: niente richiesta a Google
    todays = _tomorrow_events(now, events)
    if not todays:
        return
    due = datetime.combine(now.date(), datetime.max.time()).replace(microsecond=0)
    send("calendar", _summary_text(todays), key=key, due=due.timestamp())


def _alerts(now, events, send) -> None:
    now_aw = now.astimezone()
    window = timedelta(minutes=ALERT_MIN)
    for e in events(now_aw, now_aw + window + timedelta(seconds=1)):
        if e.all_day:
            continue
        delta = e.start - now_aw
        if not timedelta(0) < delta <= window:
            continue
        minutes = max(1, math.ceil(delta.total_seconds() / 60))
        text = f"⏳ Tra {minutes} min: {e.title}" + (
            f", {e.location}" if e.location else ""
        )
        start_utc = e.start.astimezone(timezone.utc).isoformat()
        send("calendar", text, key=f"event:{e.id}:{start_utc}:15min", due=None)


def _expired(now, events, send) -> None:
    """Un solo avviso per ogni scadenza del permesso di Google."""
    if (when := gcal_link.expired_at()) is not None:
        send("calendar", gcal_link.EXPIRED_NOTICE, key=f"gcal_expired:{when}")


def tick(
    now: datetime,
    events: Callable[[datetime, datetime], list[gcal_link.Event]] | None = None,
    send: Callable[..., bool] | None = None,
) -> None:
    """Un passaggio. ``now`` è l'ora locale senza fuso."""
    try:
        if events is None:
            events = gcal_link.list_events if gcal_link.connected() else None
        send = send or notify.notify
    except Exception as exc:
        logger.warning("Avvisi calendario: %s", type(exc).__name__)
        return
    # Per ultimo: la scadenza può scoprirla proprio una delle letture prima.
    for step in (_summary, _alerts, _expired) if events else (_expired,):
        try:
            step(now, events, send)
        except Exception as exc:
            logger.warning(
                "Avvisi calendario (%s): %s", step.__name__, type(exc).__name__
            )


def maybe_tick(
    now: datetime | None = None, clock: Callable[[], float] = time.monotonic
) -> threading.Thread | None:
    """Ogni 5 minuti lancia ``tick`` in un thread, mai due insieme."""
    global _last_run
    t = clock()
    if _last_run is not None and t - _last_run < INTERVAL_S:
        return None
    if not _run_lock.acquire(blocking=False):
        return None
    _last_run = t
    when = now or datetime.now()

    def run() -> None:
        try:
            tick(when)
        except Exception as exc:
            logger.warning("Avvisi calendario: %s", type(exc).__name__)
        finally:
            _run_lock.release()

    th = threading.Thread(target=run, name="calendar-alerts", daemon=True)
    th.start()
    return th
