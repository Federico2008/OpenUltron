from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest

from ultron import gcal_link as g

TZ = timezone(timedelta(hours=1))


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
    monkeypatch.setattr(g, "local_tz", lambda: TZ)
    monkeypatch.delenv("ULTRON_CALENDARS", raising=False)
    (tmp_path / "client.json").write_text(
        json.dumps({"installed": {"client_id": "cid", "client_secret": "sec"}})
    )
    return tmp_path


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
    evs = g.list_events(
        datetime(2026, 12, 22, tzinfo=TZ), datetime(2026, 12, 23, tzinfo=TZ), http
    )
    assert g.calendars() == ["primary", "work@x.it"]
    assert len(http.calls) == 2
    assert "work%40x.it" in http.calls[1][1]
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


def test_second_401_disconnects():
    token()
    http = Fake(
        Resp(401, {}),
        Resp(200, {"access_token": "NEW", "expires_in": 3600}),
        Resp(401, {}),
    )
    with pytest.raises(g.GcalError, match="Ricollega Google Calendar"):
        g.list_events(
            datetime(2026, 12, 22, tzinfo=TZ), datetime(2026, 12, 23, tzinfo=TZ), http
        )
    assert not g.connected()


def test_refresh_failure_disconnects():
    token(expired=True)
    http = Fake(Resp(400, {"error": "invalid_grant"}))
    with pytest.raises(g.GcalError, match="Ricollega Google Calendar"):
        g.list_events(
            datetime(2026, 12, 22, tzinfo=TZ), datetime(2026, 12, 23, tzinfo=TZ), http
        )
    assert not g.connected()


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
