from __future__ import annotations

import json
import os
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from ultron import gcal_link as g

TZ = timezone(timedelta(hours=1))
# time.tzset does not exist on Windows: tests that need Italian time are skipped there.
HAS_TZSET = hasattr(time, "tzset")
rome = pytest.mark.skipif(not HAS_TZSET, reason="no time.tzset on Windows")


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code = status
        self._b = body
        self.content = b"" if body is None else b"x"

    def json(self):
        return self._b


class Fake:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        r = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        return r(method, url, kw) if callable(r) else r


@pytest.fixture(autouse=True)
def cfg(tmp_path, monkeypatch):
    monkeypatch.setattr(g, "TOKEN", tmp_path / "tok.json")
    monkeypatch.setattr(g, "CLIENT", tmp_path / "client.json")
    if HAS_TZSET:
        monkeypatch.setenv("TZ", "Europe/Rome")
        time.tzset()
    monkeypatch.delenv("ULTRON_CALENDARS", raising=False)
    (tmp_path / "client.json").write_text(
        json.dumps({"installed": {"client_id": "cid", "client_secret": "sec"}})
    )
    yield tmp_path
    monkeypatch.undo()
    if HAS_TZSET:
        time.tzset()


def token(expired=False):
    g._save_token(
        {
            "access_token": "AT",
            "refresh_token": "RT",
            "expires_at": 0 if expired else 9e12,
        }
    )


def test_consent_url_only_calendar_scope_and_pkce():
    v, ch = g._pkce()
    u = g.consent_url("cid", "http://127.0.0.1:1", ch, "st")
    q = parse_qs(urlparse(u).query)
    assert q["scope"] == [g.SCOPE]
    assert q["code_challenge_method"] == ["S256"]
    assert q["access_type"] == ["offline"]
    assert "gmail" not in u and "drive" not in u


def test_connect_flow_with_fake_receiver(cfg):
    opened = []
    http = Fake(
        Resp(200, {"access_token": "a", "refresh_token": "r", "expires_in": 3600})
    )
    g.connect(
        open_browser=opened.append,
        http=http,
        receiver=lambda srv, state, t: "THECODE",
    )
    assert "code_challenge_method=S256" in opened[0]
    data = http.calls[0][2]["data"]
    assert data["code"] == "THECODE" and data["code_verifier"]
    assert g.connected()
    if os.name != "nt":
        assert oct((cfg / "tok.json").stat().st_mode & 0o777) == "0o600"


def test_loopback_receiver_real_local_server():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    srv = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    port = srv.server_address[1]
    threading.Timer(
        0.2,
        lambda: urllib.request.urlopen(
            f"http://127.0.0.1:{port}/?state=S&code=C", timeout=5
        ).read(),
    ).start()
    assert g._wait_for_code(srv, "S", 5) == "C"
    srv.server_close()


def test_not_connected_without_token():
    assert not g.connected()


@rome
def test_list_events_each_calendar_and_all_day(monkeypatch):
    token()
    monkeypatch.setenv("ULTRON_CALENDARS", "work@x.it, primary")
    items = {
        "items": [
            {
                "id": "1",
                "summary": "Dentista",
                "start": {"dateTime": "2026-12-22T10:00:00+01:00"},
                "end": {"dateTime": "2026-12-22T11:00:00+01:00"},
                "location": "Via Roma",
            },
            {
                "id": "2",
                "summary": "Ferie",
                "start": {"date": "2026-12-22"},
                "end": {"date": "2026-12-23"},
            },
        ]
    }
    http = Fake(Resp(200, items))
    evs = g.list_events(  # the calendars are asked together: no first and last
        datetime(2026, 12, 22, tzinfo=TZ), datetime(2026, 12, 23, tzinfo=TZ), http
    )
    assert g.calendars() == ["primary", "work@x.it"]
    assert len(http.calls) == 2
    assert sum("work%40x.it" in url for _method, url, _kw in http.calls) == 1
    p = http.calls[0][2]["params"]
    assert p["singleEvents"] == "true" and p["orderBy"] == "startTime"
    assert http.calls[0][2]["headers"]["Authorization"] == "Bearer AT"
    d = next(e for e in evs if e.id == "1")
    a = next(e for e in evs if e.id == "2")
    assert not d.all_day and d.location == "Via Roma" and d.start.hour == 10
    assert a.all_day


def test_refresh_on_401_then_retry_once():
    token()
    seq = [
        Resp(401, {}),
        Resp(200, {"access_token": "NEW", "expires_in": 3600}),
        Resp(200, {"items": []}),
    ]
    http = Fake(*seq)
    g.list_events(
        datetime(2026, 12, 22, tzinfo=TZ), datetime(2026, 12, 23, tzinfo=TZ), http
    )
    assert len(http.calls) == 3
    assert http.calls[2][2]["headers"]["Authorization"] == "Bearer NEW"
    assert g.connected()


def test_second_401_keeps_token_google_just_honoured():
    token()
    http = Fake(
        Resp(401, {}),
        Resp(200, {"access_token": "NEW", "expires_in": 3600}),
        Resp(401, {}),
    )
    with pytest.raises(g.GcalError, match="rifiutato"):
        g.list_events(
            datetime(2026, 12, 22, tzinfo=TZ), datetime(2026, 12, 23, tzinfo=TZ), http
        )
    assert g.connected()


def test_refresh_failure_disconnects():
    token(expired=True)
    http = Fake(Resp(400, {"error": "invalid_grant"}))
    with pytest.raises(g.GcalError, match="Ricollega Google Calendar"):
        g.list_events(
            datetime(2026, 12, 22, tzinfo=TZ), datetime(2026, 12, 23, tzinfo=TZ), http
        )
    assert not g.connected()


@rome
def test_create_update_delete():
    token()
    created = {
        "id": "n",
        "summary": "Cena",
        "start": {"dateTime": "2026-12-22T20:00:00+01:00"},
        "end": {"dateTime": "2026-12-22T21:00:00+01:00"},
    }
    http = Fake(Resp(200, created))
    ev = g.create_event("Cena", datetime(2026, 12, 22, 20, 0), 60, http=http)
    m, url, kw = http.calls[0]
    assert m == "POST" and kw["json"]["summary"] == "Cena"
    assert kw["json"]["start"]["dateTime"].endswith("+01:00")
    assert ev.id == "n"

    http = Fake(Resp(200, created))
    g.update_event("n", title="Pranzo", http=http)
    assert http.calls[0][0] == "PATCH" and http.calls[0][2]["json"] == {
        "summary": "Pranzo"
    }

    http = Fake(Resp(200, created), Resp(200, created))
    g.update_event("n", start=datetime(2026, 12, 22, 19, 0), http=http)
    assert http.calls[0][0] == "GET" and http.calls[1][0] == "PATCH"
    assert http.calls[1][2]["json"]["end"]["dateTime"].startswith("2026-12-22T20:00")

    http = Fake(Resp(204))
    g.delete_event("n", http=http)
    assert http.calls[0][0] == "DELETE"


# -- C1: il token si cancella solo con invalid_grant / invalid_client ---------------

DAY = (datetime(2026, 12, 22, tzinfo=TZ), datetime(2026, 12, 23, tzinfo=TZ))


def _boom(exc):
    def f(method, url, kw):
        raise exc

    return f


@pytest.mark.parametrize("err", ["invalid_grant", "invalid_client"])
def test_refresh_dead_token_deletes(err):
    token(expired=True)
    with pytest.raises(g.GcalError, match="Ricollega Google Calendar"):
        g.list_events(*DAY, Fake(Resp(400, {"error": err})))
    assert not g.connected()


@pytest.mark.parametrize(
    "resp",
    [
        _boom(httpx.ConnectError("x")),
        Resp(503, {"error": "backend_error"}),
        Resp(429, {"error": "rate"}),
        Resp(400, {"error": "temporarily_unavailable"}),
        Resp(401, None),
        Resp(200, {}),
    ],
)
def test_refresh_transient_keeps_token(resp):
    token(expired=True)
    with pytest.raises(g.GcalError, match="non è raggiungibile"):
        g.list_events(*DAY, Fake(resp))
    assert g.connected()


def test_refresh_unparseable_keeps_token():
    class Bad(Resp):
        def json(self):
            raise ValueError("no json")

    token(expired=True)
    with pytest.raises(g.GcalError, match="non è raggiungibile"):
        g.list_events(*DAY, Fake(Bad(400, None)))
    assert g.connected()


def test_refresh_missing_client_keeps_token(cfg):
    token(expired=True)
    (cfg / "client.json").unlink()
    with pytest.raises(g.GcalError, match="google_client.json"):
        g.list_events(*DAY, Fake(Resp(200, {})))
    assert g.connected()
    (cfg / "client.json").write_text("{}")
    with pytest.raises(g.GcalError, match="non è valido"):
        g.list_events(*DAY, Fake(Resp(200, {})))
    assert g.connected()


def test_call_network_error_is_gcalerror():
    token()
    with pytest.raises(g.GcalError, match="non è raggiungibile"):
        g.list_events(*DAY, Fake(_boom(httpx.ReadTimeout("x"))))
    assert g.connected()


def test_call_refresh_ok_then_network_error():
    token(expired=True)
    http = Fake(
        Resp(200, {"access_token": "NEW", "expires_in": 3600}),
        _boom(httpx.ConnectError("x")),
    )
    with pytest.raises(g.GcalError, match="non è raggiungibile"):
        g.list_events(*DAY, http)
    assert g.connected()


@pytest.mark.parametrize("status", [429, 503])
def test_call_api_error_keeps_token(status):
    token()
    with pytest.raises(g.GcalError, match=str(status)):
        g.list_events(*DAY, Fake(Resp(status, {})))
    assert g.connected()


# -- I3: ora legale ------------------------------------------------------------------


@rome
def test_create_in_winter_for_july_uses_summer_offset():
    token()
    http = Fake(Resp(200, {"id": "n", "start": {"dateTime": "x"}, "end": {}}))
    try:
        g.create_event("Mare", datetime(2027, 7, 10, 9, 0), 60, http=http)
    except Exception:
        pass
    js = http.calls[0][2]["json"]
    assert js["start"]["dateTime"] == "2027-07-10T09:00:00+02:00"
    assert js["end"]["dateTime"] == "2027-07-10T10:00:00+02:00"


@rome
def test_parse_july_event_and_all_day_local():
    ev = g._parse(
        {
            "id": "1",
            "start": {"dateTime": "2027-07-10T09:00:00+02:00"},
            "end": {"dateTime": "2027-07-10T10:00:00+02:00"},
        },
        "primary",
    )
    assert (ev.start.hour, ev.end.hour) == (9, 10)
    assert ev.start.utcoffset() == timedelta(hours=2)
    ad = g._parse(
        {"id": "2", "start": {"date": "2027-07-10"}, "end": {"date": "2027-07-11"}},
        "primary",
    )
    assert ad.all_day and ad.start.utcoffset() == timedelta(hours=2)
    assert (ad.start.hour, ad.start.day) == (0, 10)
    wd = g._parse(
        {"id": "3", "start": {"date": "2026-12-22"}, "end": {"date": "2026-12-23"}},
        "primary",
    )
    assert wd.start.utcoffset() == timedelta(hours=1)


@rome
def test_update_across_dst_keeps_real_duration():
    token()
    cur = {
        "id": "n",
        "start": {"dateTime": "2026-03-28T22:00:00+01:00"},
        "end": {"dateTime": "2026-03-28T23:00:00+01:00"},
    }
    http = Fake(Resp(200, cur), Resp(200, cur))
    g.update_event("n", start=datetime(2026, 3, 29, 1, 30), http=http)
    js = http.calls[1][2]["json"]
    s = datetime.fromisoformat(js["start"]["dateTime"])
    e = datetime.fromisoformat(js["end"]["dateTime"])
    assert e - s == timedelta(hours=1)
    assert s.utcoffset() == timedelta(hours=1)


# -- minori --------------------------------------------------------------------------


def _hit(port, query):
    import threading

    def go():
        try:
            urllib.request.urlopen(
                f"http://127.0.0.1:{port}/?{query}", timeout=5
            ).read()
        except Exception:
            pass

    t = threading.Timer(0.2, go)
    t.start()
    return t


def test_wait_denied_stops_at_once_and_wrong_state_does_not():
    from http.server import BaseHTTPRequestHandler, HTTPServer

    srv = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    port = srv.server_address[1]
    _hit(port, "state=WRONG&error=access_denied")
    _hit(port, "state=S&code=C")
    assert g._wait_for_code(srv, "S", 5) == "C"
    srv.server_close()

    srv = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    _hit(srv.server_address[1], "state=S&error=access_denied")
    t0 = time.time()
    with pytest.raises(g.GcalError, match="negato"):
        g._wait_for_code(srv, "S", 30)
    assert time.time() - t0 < 10
    srv.server_close()


def test_exchange_network_error_is_gcalerror():
    with pytest.raises(g.GcalError, match="non è raggiungibile"):
        g.exchange_code(
            "c", "v", "http://127.0.0.1:1", Fake(_boom(httpx.ConnectError("x")))
        )


def test_calendars_dedup_keeps_order(monkeypatch):
    monkeypatch.setenv("ULTRON_CALENDARS", "b@x, a@x, b@x, primary, a@x")
    assert g.calendars() == ["primary", "b@x", "a@x"]


def test_update_all_day_stays_all_day():
    token()
    cur = {"id": "n", "start": {"date": "2026-12-22"}, "end": {"date": "2026-12-24"}}
    http = Fake(Resp(200, cur), Resp(200, cur))
    g.update_event("n", start=datetime(2026, 12, 30, 0, 0), http=http)
    js = http.calls[1][2]["json"]
    assert js["start"] == {"date": "2026-12-30", "dateTime": None}
    assert js["end"] == {"date": "2027-01-01", "dateTime": None}


@rome
def test_update_all_day_to_timed_nulls_date():
    token()
    cur = {"id": "n", "start": {"date": "2026-12-22"}, "end": {"date": "2026-12-23"}}
    http = Fake(Resp(200, cur), Resp(200, cur))
    g.update_event("n", start=datetime(2026, 12, 22, 15, 0), minutes=45, http=http)
    js = http.calls[1][2]["json"]
    assert js["start"] == {"dateTime": "2026-12-22T15:00:00+01:00", "date": None}
    assert js["end"] == {"dateTime": "2026-12-22T15:45:00+01:00", "date": None}


def test_delete_404_410_ok():
    token()
    for st in (404, 410):
        g.delete_event("n", http=Fake(Resp(st, {})))
    with pytest.raises(g.GcalError):
        g.delete_event("n", http=Fake(Resp(500, {})))


# -- permesso scaduto ------------------------------------------------------------------


def expire():
    token(expired=True)
    with pytest.raises(g.GcalError) as e:
        g.list_events(*DAY, Fake(Resp(400, {"error": "invalid_grant"})))
    return str(e.value)


def test_expiry_is_remembered_until_the_next_connect(cfg):
    assert g.expired_at() is None
    text = expire()
    assert "uv run python -m ultron.gcal_link connect" in text
    assert g.expired_at() and not g.connected()
    first = g.expired_at()
    g._mark_expired()  # a second thread notices the same expiry
    assert g.expired_at() == first
    http = Fake(Resp(200, {"access_token": "a", "refresh_token": "r"}))
    g.connect(open_browser=lambda u: None, http=http, receiver=lambda *a: "C")
    assert g.connected() and g.expired_at() is None


def test_not_connected_while_expired_even_if_the_token_file_stays(cfg):
    expire()
    token()  # e.g. Windows refused to delete it
    assert not g.connected()


def test_a_removed_token_is_not_an_expiry(cfg):
    token()
    (cfg / "tok.json").unlink()
    assert not g.connected() and g.expired_at() is None


# -- calendario extra sbagliato --------------------------------------------------------

ONE = {
    "items": [
        {"id": "1", "summary": "Dentista", "start": {"date": "2026-12-22"}, "end": {}}
    ]
}


def by_calendar(status):
    """Fake Google: a status for each calendar whose id is in the url."""

    def answer(method, url, kw):
        for name, code in status.items():
            if name in url:
                return Resp(code, {"error": "x"})
        return Resp(200, ONE)

    return Fake(answer)


@pytest.mark.parametrize("status", [404, 403])
def test_bad_extra_calendar_is_skipped(monkeypatch, caplog, status):
    token()
    monkeypatch.setenv("ULTRON_CALENDARS", "buono, segreto, altro")
    with caplog.at_level("DEBUG"):
        evs = g.list_events(*DAY, by_calendar({"segreto": status}))
    assert [e.calendar_id for e in evs] == ["primary", "buono", "altro"]
    assert g.unreadable() == [2]
    assert "segreto" not in caplog.text and "2" in caplog.text
    g.list_events(*DAY, by_calendar({}))
    assert g.unreadable() == []


@pytest.mark.parametrize(
    "status", [{"primary": 404}, {"primary": 403}, {"extra": 500}, {"extra": 429}]
)
def test_primary_or_passing_errors_still_raise(monkeypatch, status):
    token()
    monkeypatch.setenv("ULTRON_CALENDARS", "extra")
    with pytest.raises(g.GcalError, match=str(list(status.values())[0])):
        g.list_events(*DAY, by_calendar(status))


def test_calendars_are_asked_together(monkeypatch):
    token()
    monkeypatch.setenv("ULTRON_CALENDARS", "a, b, c")
    together = threading.Barrier(4)

    class Http:
        def request(self, method, url, **kw):
            together.wait(5)  # breaks if they come one after the other
            return Resp(200, {"items": []})

    assert g.list_events(*DAY, Http()) == []


def test_calendars_together_renew_the_permission_once(monkeypatch):
    token()
    monkeypatch.setenv("ULTRON_CALENDARS", "a, b, c")
    renewals = []

    class Http:
        def request(self, method, url, **kw):
            if "token" in url:
                renewals.append(1)
                return Resp(200, {"access_token": "NEW", "expires_in": 3600})
            ok = kw["headers"]["Authorization"] == "Bearer NEW"
            return Resp(200, {"items": []}) if ok else Resp(401, {})

    assert g.list_events(*DAY, Http()) == []
    assert renewals == [1]
