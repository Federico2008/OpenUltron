from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from ultron import calendar_alerts, gcal_link, notify
from ultron.gcal_link import Event, GcalError
from ultron.server import assistant_tools, ultron_safety

TODAY = datetime(2026, 12, 21)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(ultron_safety, "DB_PATH", tmp_path / "ultron.db")
    monkeypatch.setattr(gcal_link, "TOKEN", tmp_path / "token.json")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.setattr(notify, "_senders", {})
    monkeypatch.setattr(calendar_alerts, "_last_run", None)


def at(h, m=0, s=0, day=TODAY):
    return day.replace(hour=h, minute=m, second=s)


def ev(
    title="Storia",
    start=None,
    minutes=60,
    all_day=False,
    location="",
    id="e1",
    end=None,
):
    start = (start or at(10)).astimezone()
    if end is None:
        end = start + timedelta(minutes=minutes)
    return Event(id, "primary", title, start, end, all_day, location)


def day_ev(title, d, days=1, id="d1"):
    s = datetime(d.year, d.month, d.day).astimezone()
    e = (datetime(d.year, d.month, d.day) + timedelta(days=days)).astimezone()
    return Event(id, "primary", title, s, e, True, "")


class Rec:
    def __init__(self):
        self.calls = []

    def __call__(self, kind, text, key=None, *, due=None, now=time.time):
        if key is not None:
            if assistant_tools._kv(f"notified:{key}") is not None:
                return False
            assistant_tools._kv(f"notified:{key}", "1")
        self.calls.append((kind, text, key, due))
        return True

    @property
    def texts(self):
        return [c[1] for c in self.calls]


def overlapping(events):
    """Fake list_events: every event overlapping [start, end), like Google."""
    seen = []

    def f(start, end):
        seen.append((start, end))
        return [e for e in events if e.start < end and e.end > start]

    f.seen = seen
    return f


TOMORROW = datetime(2026, 12, 22)


def test_no_events_tomorrow_no_summary():
    send = Rec()
    calendar_alerts.tick(at(21), events=overlapping([]), send=send)
    assert send.calls == []


def test_summary_text_and_once():
    send = Rec()
    events = overlapping(
        [
            ev("Palestra", at(15, 30, day=TOMORROW), id="c"),
            ev("Matematica", at(8, day=TOMORROW), location="aula 3", id="a"),
            day_ev("Gita", TOMORROW),
            ev("Storia", at(10, day=TOMORROW), id="b"),
        ]
    )
    calendar_alerts.tick(at(21), events=events, send=send)
    calendar_alerts.tick(at(21, 5), events=events, send=send)
    assert send.texts == [
        "📅 Domani: Tutto il giorno: Gita · 08:00 Matematica (aula 3)"
        " · 10:00 Storia · 15:30 Palestra"
    ]
    kind, _t, key, due = send.calls[0]
    assert key == "summary:2026-12-22"
    assert due == datetime(2026, 12, 21, 23, 59, 59).timestamp()


def test_no_summary_query_outside_window_or_after_sent():
    send = Rec()
    events = overlapping([ev("Storia", at(10, day=TOMORROW))])
    calendar_alerts.tick(at(20, 59), events=events, send=send)
    assert all(s.date() == TODAY.date() for s, _ in events.seen)
    assert send.calls == []
    calendar_alerts.tick(at(21), events=events, send=send)
    n = len(events.seen)
    calendar_alerts.tick(at(21, 5), events=events, send=send)
    # second tick: only the 15 min query, none for tomorrow
    assert len(events.seen) == n + 1
    assert events.seen[-1][0].date() == TODAY.date()


def test_no_summary_after_midnight():
    send = Rec()
    events = overlapping([ev("Storia", at(10, day=TOMORROW))])
    calendar_alerts.tick(at(0, 5, day=TOMORROW), events=events, send=send)
    assert send.calls == []


def test_summary_multiday_dupes_and_earlier_timed():
    send = Rec()
    events = overlapping(
        [
            day_ev("Fiera", TODAY, days=3, id="f"),
            ev(
                "Notte",
                at(22, day=TODAY),
                id="n",
                end=at(2, day=TOMORROW).astimezone(),
            ),
            ev("Storia", at(10, day=TOMORROW), id="b"),
            ev("Storia", at(10, day=TOMORROW), id="b"),  # second calendar
        ]
    )
    calendar_alerts.tick(at(21), events=events, send=send)
    assert send.texts == ["📅 Domani: Tutto il giorno: Fiera · 10:00 Storia"]


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="no time.tzset on Windows")
def test_summary_dst_window(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Rome")
    time.tzset()
    try:
        events = overlapping([])
        day = datetime(2026, 3, 28)
        calendar_alerts.tick(day.replace(hour=21), events=events, send=Rec())
        tom = [
            (s, e) for s, e in events.seen if s.date() == datetime(2026, 3, 29).date()
        ]
        assert tom and tom[0][1] - tom[0][0] == timedelta(hours=23)
    finally:
        monkeypatch.undo()
        time.tzset()


def test_alert_13_minutes_with_location():
    send = Rec()
    events = overlapping([ev("Storia", at(10), location="aula 3")])
    calendar_alerts.tick(at(9, 40), events=events, send=send)
    assert send.calls == []
    calendar_alerts.tick(at(9, 47), events=events, send=send)
    calendar_alerts.tick(at(9, 52), events=events, send=send)
    assert send.texts == ["⏳ Tra 13 min: Storia, aula 3"]
    assert send.calls[0][3] is None
    assert send.calls[0][2].startswith("event:e1:")
    assert send.calls[0][2].endswith(":15min")


def test_alert_exactly_15_and_rounding_up():
    send = Rec()
    events = overlapping([ev("Storia", at(10))])
    calendar_alerts.tick(at(9, 45), events=events, send=send)
    assert send.texts == ["⏳ Tra 15 min: Storia"]
    send2 = Rec()
    events = overlapping([ev("Storia", at(10), id="x")])
    calendar_alerts.tick(at(9, 59, 30), events=events, send=send2)
    assert send2.texts == ["⏳ Tra 1 min: Storia"]


def test_moved_event_alerts_again_once():
    send = Rec()
    calendar_alerts.tick(at(9, 47), events=overlapping([ev("Storia")]), send=send)
    moved = overlapping([ev("Storia", at(10, 30))])
    calendar_alerts.tick(at(10, 17), events=moved, send=send)
    calendar_alerts.tick(at(10, 20), events=moved, send=send)
    assert send.texts == ["⏳ Tra 13 min: Storia", "⏳ Tra 13 min: Storia"]
    assert len({c[2] for c in send.calls}) == 2


def test_key_same_instant_in_other_timezone():
    keys = []
    for tz in (timezone.utc, timezone(timedelta(hours=1))):
        send = Rec()
        s = at(10).astimezone().astimezone(tz)
        e = Event("e1", "primary", "S", s, s + timedelta(hours=1), False, "")
        calendar_alerts.tick(at(9, 47), events=overlapping([e]), send=send)
        keys.append(send.calls[0][2] if send.calls else None)
    assert keys[0] is not None
    assert keys[1] is None  # same instant, same key: blocked as already sent


def test_key_is_utc_iso():
    send = Rec()
    s = at(10).astimezone()
    calendar_alerts.tick(at(9, 47), events=overlapping([ev()]), send=send)
    assert (
        send.calls[0][2] == f"event:e1:{s.astimezone(timezone.utc).isoformat()}:15min"
    )


def test_all_day_no_alert():
    send = Rec()
    calendar_alerts.tick(
        at(9, 47),
        events=overlapping([day_ev("Gita", TODAY, id="g")]),
        send=send,
    )
    assert send.calls == []


def test_late_tick_2_min_then_started():
    send = Rec()
    events = overlapping([ev("Storia", at(10))])
    calendar_alerts.tick(at(10, 1), events=events, send=send)
    assert send.calls == []
    calendar_alerts.tick(at(9, 58), events=events, send=send)
    assert send.texts == ["⏳ Tra 2 min: Storia"]


def test_failure_never_raises_marks_nothing_logs_type_only(caplog):
    def boom(s, e):
        raise GcalError("Segreto Titolo Riservato")

    send = Rec()
    with caplog.at_level("DEBUG"):
        calendar_alerts.tick(at(21), events=boom, send=send)
    assert send.calls == []
    assert assistant_tools._kv("notified:summary:2026-12-22") is None
    assert "Riservato" not in caplog.text
    assert "GcalError" in caplog.text


def test_unexpected_exception_does_not_raise():
    def boom(s, e):
        raise ValueError("x")

    calendar_alerts.tick(at(21), events=boom, send=Rec())


def test_summary_failure_does_not_stop_alerts():
    good = overlapping([ev("Storia", at(21, 10))])

    def f(s, e):
        if s.date() != TODAY.date():
            raise GcalError("x")
        return good(s, e)

    send = Rec()
    calendar_alerts.tick(at(21, 0), events=f, send=send)
    assert send.texts == ["⏳ Tra 10 min: Storia"]


def test_alert_failure_does_not_stop_summary():
    tomorrow = overlapping([ev("Storia", at(10, day=TOMORROW))])

    def f(s, e):
        if s.date() == TODAY.date():
            raise GcalError("x")
        return tomorrow(s, e)

    send = Rec()
    calendar_alerts.tick(at(21), events=f, send=send)
    assert send.texts == ["📅 Domani: 10:00 Storia"]


def test_send_failure_does_not_raise():
    def bad(*a, **k):
        raise RuntimeError("x")

    calendar_alerts.tick(at(9, 47), events=overlapping([ev()]), send=bad)


def test_not_connected_default_does_nothing(monkeypatch):
    def never(*a, **k):
        raise AssertionError("no call")

    monkeypatch.setattr(gcal_link, "list_events", never)
    monkeypatch.setattr(notify, "notify", never)
    calendar_alerts.tick(at(21))


def test_connected_default_uses_collaborators(monkeypatch):
    gcal_link.TOKEN.write_text('{"refresh_token": "r"}')
    got = Rec()
    monkeypatch.setattr(gcal_link, "list_events", overlapping([ev()]))
    monkeypatch.setattr(notify, "notify", got)
    calendar_alerts.tick(at(9, 47))
    assert got.texts == ["⏳ Tra 13 min: Storia"]


def test_maybe_tick_throttled_off_thread_no_overlap(monkeypatch):
    started = threading.Event()
    release = threading.Event()
    ran = []

    def slow(now, **k):
        ran.append(threading.current_thread())
        started.set()
        release.wait(5)

    monkeypatch.setattr(calendar_alerts, "tick", slow)
    t0 = time.monotonic()
    th = calendar_alerts.maybe_tick(at(9, 0), clock=lambda: 1000.0)
    assert time.monotonic() - t0 < 1  # did not wait for the slow tick
    assert started.wait(5) and th is not None
    # inside 5 minutes: skipped
    assert calendar_alerts.maybe_tick(at(9, 1), clock=lambda: 1100.0) is None
    # 5 minutes later but previous tick still running: skipped
    assert calendar_alerts.maybe_tick(at(9, 5), clock=lambda: 1301.0) is None
    release.set()
    th.join(5)
    th2 = calendar_alerts.maybe_tick(at(9, 10), clock=lambda: 1602.0)
    assert th2 is not None
    th2.join(5)
    assert len(ran) == 2 and ran[0] is not threading.main_thread()


def test_first_tick_runs_right_after_pc_boot(monkeypatch):
    # su Windows monotonic() riparte da zero all'accensione del PC
    ran = []
    monkeypatch.setattr(calendar_alerts, "tick", ran.append)
    th = calendar_alerts.maybe_tick(at(9), clock=lambda: 40.0)
    assert th is not None
    th.join(5)
    assert ran == [at(9)]


def test_maybe_tick_survives_tick_error(monkeypatch):
    def boom(now, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(calendar_alerts, "tick", boom)
    th = calendar_alerts.maybe_tick(at(9), clock=lambda: 5000.0)
    th.join(5)


# -- Google scaduto --------------------------------------------------------------------

NOTICE = (
    "📅 Google Calendar si è scollegato. Ricollegalo dal PC con: "
    "uv run python -m ultron.gcal_link connect"
)


def test_one_notice_per_expiry(monkeypatch):
    sent = []
    notify.register("t", lambda text: sent.append(text) or True)
    gcal_link.TOKEN.write_text('{"refresh_token": "r"}')

    def expires(start, end):
        gcal_link._mark_expired()
        raise GcalError("x")

    monkeypatch.setattr(gcal_link, "list_events", expires)
    calendar_alerts.tick(at(9))  # this very tick finds out
    calendar_alerts.tick(at(9, 5))
    assert sent == ["🤖 " + NOTICE]
    # reconnected, then expired again: a new notice
    gcal_link._expired_path().unlink()
    gcal_link.TOKEN.write_text('{"refresh_token": "r2"}')
    calendar_alerts.tick(at(9, 10))
    assert sent == ["🤖 " + NOTICE] * 2


def test_expiry_found_by_a_chat_is_notified_by_the_next_tick():
    send = Rec()
    gcal_link._mark_expired()
    calendar_alerts.tick(at(9), send=send)
    assert send.texts == [NOTICE]


def test_expiry_notice_waits_for_a_sender():
    gcal_link._mark_expired()
    calendar_alerts.tick(at(9))  # nobody can send yet
    sent = []
    notify.register("t", lambda text: sent.append(text) or True)
    calendar_alerts.tick(at(9, 5))
    assert len(sent) == 1
