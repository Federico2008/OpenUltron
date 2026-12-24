from __future__ import annotations

import time
from datetime import datetime, timezone

import pytest

from ultron import gcal_link as g
from ultron.server import assistant_tools as at


@pytest.fixture(autouse=True)
def cfg(tmp_path, monkeypatch):
    monkeypatch.setattr(g, "TOKEN", tmp_path / "tok.json")
    monkeypatch.setattr(g, "CLIENT", tmp_path / "client.json")


def ev(**kw):
    base = dict(
        id="e1",
        calendar_id="primary",
        title="Dentista",
        start=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc),
        end=datetime(2026, 12, 22, 11, 0, tzinfo=timezone.utc),
        all_day=False,
        location="Via Roma",
    )
    base.update(kw)
    return g.Event(**base)


def test_not_connected_uses_ics(monkeypatch):
    monkeypatch.delenv("GOOGLE_CALENDAR_ICS", raising=False)
    with pytest.raises(RuntimeError, match="GOOGLE_CALENDAR_ICS"):
        at.calendar_events("today")


def test_connected_uses_gcal(monkeypatch):
    monkeypatch.setattr(g, "connected", lambda: True)
    monkeypatch.setattr(
        g,
        "list_events",
        lambda s, e, http=None: [ev(), ev(id="e2", title="Ferie", all_day=True)],
    )
    out = at.calendar_events("2026-12-22")
    assert out[0]["title"] == "Dentista" and out[0]["id"] == "e1"
    assert out[1]["title"] == "Ferie"


@pytest.mark.parametrize(
    "name,args",
    [
        ("add_calendar_event", {"title": "x", "start": "2030-01-02 18:30"}),
        ("update_calendar_event", {"event_id": "e1", "title": "y"}),
        ("delete_calendar_event", {"event_id": "e1", "title": "x"}),
    ],
)
def test_write_tools_not_connected(name, args, monkeypatch):
    monkeypatch.setattr(g, "connected", lambda: False)
    r = at.run(name, args, "")
    # told as it is: the model must not look for another way to do it
    assert "uv run python -m ultron.gcal_link connect" in r["final"]


def test_add_creates(monkeypatch):
    monkeypatch.setattr(g, "connected", lambda: True)
    seen = {}
    monkeypatch.setattr(
        g,
        "create_event",
        lambda t, s, m=60, location="", http=None: seen.update(t=t, m=m) or ev(title=t),
    )
    r = at.run(
        "add_calendar_event",
        {"title": "Cena", "start": "2030-01-02 18:30", "minutes": 90},
        "",
    )
    assert r.startswith("Ho aggiunto «Cena»") and seen == {"t": "Cena", "m": 90}


def test_update_calls(monkeypatch):
    monkeypatch.setattr(g, "connected", lambda: True)
    seen = {}
    monkeypatch.setattr(
        g, "update_event", lambda i, **kw: seen.update(i=i, **kw) or ev(title="Nuovo")
    )
    r = at.run("update_calendar_event", {"event_id": "e1", "title": "Nuovo"}, "")
    assert "Nuovo" in r and seen["i"] == "e1" and seen["title"] == "Nuovo"


def test_delete_needs_confirm_and_no_api(monkeypatch):
    monkeypatch.setattr(g, "connected", lambda: True)
    called = []
    monkeypatch.setattr(g, "delete_event", lambda *a, **k: called.append(a))
    monkeypatch.setattr(g, "get_event", lambda i, c="primary", http=None: ev())
    r = at.run(
        "delete_calendar_event",
        {"event_id": "e1", "title": "Titolo del modello", "when": "mai"},
        "",
    )
    assert isinstance(r, dict) and "“Dentista”" in r["confirm"]
    assert "Titolo del modello" not in r["confirm"] and "mai" not in r["confirm"]
    assert at._quando(ev().start) in r["confirm"]
    assert r["action"] == "delete_calendar_event" and called == []
    out = at.execute(r["action"], r["args"])
    assert called and out == "Deleted the calendar event."


def test_gcal_error_text(monkeypatch):
    monkeypatch.setattr(g, "connected", lambda: True)

    def boom(*a, **k):
        raise g.GcalError("Ricollega Google Calendar")

    monkeypatch.setattr(g, "create_event", boom)
    r = at.run("add_calendar_event", {"title": "x", "start": "2030-01-02 18:30"}, "")
    assert "Ricollega Google Calendar" in r


def test_delete_error_no_pending_confirmation(monkeypatch):
    monkeypatch.setattr(g, "connected", lambda: True)

    def boom(*a, **k):
        raise g.GcalError("Google Calendar non è raggiungibile ora.")

    monkeypatch.setattr(g, "get_event", boom)
    r = at.run("delete_calendar_event", {"event_id": "e1", "title": "x"}, "")
    assert r == "Google Calendar non è raggiungibile ora."


def test_delete_schema_no_title_when():
    fn = next(
        t["function"]
        for t in at.TOOLS
        if t["function"]["name"] == "delete_calendar_event"
    )
    assert set(fn["parameters"]["properties"]) == {"event_id", "calendar_id"}


def test_calendar_events_gcal_error_is_italian_text(monkeypatch):
    monkeypatch.setattr(g, "connected", lambda: True)

    def boom(*a, **k):
        raise g.GcalError("Ricollega Google Calendar")

    monkeypatch.setattr(g, "list_events", boom)
    assert at.calendar_events("today") == "Ricollega Google Calendar"
    out = at.run("calendar_events", {"day": "today"}, "")
    assert "Ricollega Google Calendar" in str(out)


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="no time.tzset on Windows")
def test_calendar_end_of_dst_day_is_next_midnight(monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Rome")
    time.tzset()
    seen = {}
    monkeypatch.setattr(g, "connected", lambda: True)
    monkeypatch.setattr(
        g, "list_events", lambda s, e, http=None: seen.update(s=s, e=e) or []
    )
    try:
        at.calendar_events("2026-03-29", 1)
        assert (seen["e"] - seen["s"]).total_seconds() == 23 * 3600
    finally:
        monkeypatch.undo()
        time.tzset()


# -- Google scaduto, calendario extra sbagliato ------------------------------------

CONNECT = "uv run python -m ultron.gcal_link connect"


def test_expired_says_reconnect_not_ics(monkeypatch):
    monkeypatch.delenv("GOOGLE_CALENDAR_ICS", raising=False)
    g._mark_expired()
    out = at.calendar_events("today")
    assert "scollegato" in out and CONNECT in out and "ICS" not in out
    for name, args in (
        ("add_calendar_event", {"title": "x", "start": "2030-01-02 18:30"}),
        ("update_calendar_event", {"event_id": "e1"}),
        ("delete_calendar_event", {"event_id": "e1"}),
    ):
        assert at.run(name, args, "") == {"final": out}


def test_expired_with_ics_shows_events_and_says_google_expired(monkeypatch):
    import icalendar

    monkeypatch.setenv("GOOGLE_CALENDAR_ICS", "https://x.test/a.ics")
    monkeypatch.setattr(at, "_calendar", lambda: icalendar.Calendar())
    g._mark_expired()
    out = at.calendar_events("today")
    assert len(out) == 1 and CONNECT in out[0]["note"]


def test_unreadable_extra_calendar_is_mentioned(monkeypatch):
    monkeypatch.setattr(g, "connected", lambda: True)
    monkeypatch.setattr(g, "list_events", lambda s, e, http=None: [ev()])
    monkeypatch.setattr(g, "unreadable", lambda: [2])
    out = at.calendar_events("today")
    assert out[0]["title"] == "Dentista"
    assert "ULTRON_CALENDARS" in out[-1]["note"] and "2" in out[-1]["note"]
