"""The desktop app and the window hear about news as they happen."""

from __future__ import annotations

import threading
import time

import numpy as np
import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from ultron import ultron_voice  # noqa: E402
from ultron.server import assistant_tools, sentinel_mode, ultron_brain  # noqa: E402
from ultron.server.app import create_app  # noqa: E402


@pytest.fixture
def client(monkeypatch, tmp_path) -> TestClient:
    monkeypatch.setattr(assistant_tools, "remember_said", lambda text: None)
    monkeypatch.setitem(assistant_tools._HUD_LISTENING, "at", 0.0)
    monkeypatch.setattr(sentinel_mode, "_FILE", tmp_path / "look.json")
    assistant_tools._EVENTS.clear()
    return TestClient(create_app(), base_url="http://127.0.0.1:8000")


def _events(http, **params):
    start = time.monotonic()
    r = http.get("/v1/ultron/events", params=params)
    assert r.status_code == 200
    return r.json(), time.monotonic() - start


def test_without_waiting_it_answers_at_once(client):
    d, took = _events(client, client="desktop")
    assert took < 0.5 and d["events"] == [] and d["tag"]
    assert d["pilot_on"] is False and "state" not in d


def test_it_waits_until_there_is_news(client):
    tag = _events(client, client="desktop")[0]["tag"]
    d, took = _events(client, client="desktop", seen=tag, wait=0.4)
    assert 0.35 < took < 1.5 and d["tag"] == tag

    threading.Timer(0.3, assistant_tools.push_event, ("reminder", "Pane")).start()
    d, took = _events(client, client="desktop", seen=tag, wait=10)
    assert [e["text"] for e in d["events"]] == ["Pane"]
    assert took < 2


def test_a_change_of_state_is_news_too(client):
    tag = _events(client, client="hud")[0]["tag"]
    threading.Timer(0.2, sentinel_mode.set_presence, ("speaking",)).start()
    d, took = _events(client, client="hud", seen=tag, wait=10)
    assert d["state"] == "speaking" and took < 2


def test_reminders_go_to_whoever_speaks(client):
    assistant_tools.push_event("reminder", "Pane")
    assert _events(client, client="hud")[0]["events"] == []  # its microphone is off
    d, _ = _events(client, client="hud", listening=True)
    assert [e["text"] for e in d["events"]] == ["Pane"]
    assert _events(client, client="desktop")[0]["hud_listening"] is True


def test_the_look_is_read_again_only_when_it_changes(client):
    assert sentinel_mode.look() == "orb"
    sentinel_mode.set_look("humanoid")
    assert sentinel_mode.look() == "humanoid"
    assert _events(client)[0]["look"] == "humanoid"


# -- the voice for the window ---------------------------------------------------------


def _speak(client, text="Ciao"):
    return client.post("/v1/ultron/speak", json={"text": text})


def test_the_voice_is_raw_sound(client, monkeypatch):
    parts = [
        (np.full(4, 0.5, np.float32), 24000),
        (np.full(2, -2.0, np.float32), 24000),
    ]
    monkeypatch.setattr(ultron_voice, "stream", lambda text: iter(parts))
    r = _speak(client)
    assert r.status_code == 200 and r.headers["x-rate"] == "24000"
    assert np.frombuffer(r.content, "<i2").tolist() == [16383] * 4 + [-32767] * 2


def test_no_voice_and_nothing_to_say(client, monkeypatch):
    def broken(text):
        raise OSError("no internet")
        yield

    monkeypatch.setattr(ultron_voice, "stream", broken)
    assert _speak(client).status_code == 503
    monkeypatch.setattr(ultron_voice, "stream", lambda text: iter([]))
    assert _speak(client).status_code == 204


def test_a_voice_that_breaks_off_keeps_what_came(client, monkeypatch):
    def half(text):
        yield np.zeros(4, np.float32), 24000
        raise OSError("connection lost")

    monkeypatch.setattr(ultron_voice, "stream", half)
    r = _speak(client)
    assert r.status_code == 200 and len(r.content) == 8


def test_presence_is_dropped_when_the_app_stops_reporting(monkeypatch):
    monkeypatch.setitem(sentinel_mode._presence, "state", "speaking")
    monkeypatch.setitem(sentinel_mode._presence, "at", time.time() - 200)
    assert sentinel_mode.presence()["state"] == "idle"
    assert ultron_brain._status("desktop")["look"] in ("orb", "humanoid")
