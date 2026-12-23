"""App usage: counted in memory, written to disk once a minute."""

from __future__ import annotations

import sqlite3

import pytest

from ultron.server import app_tracker


@pytest.fixture
def tracker(monkeypatch, tmp_path):
    monkeypatch.setattr(app_tracker, "DB_PATH", tmp_path / "usage.db")
    app_tracker._unsaved.clear()
    now = {"app": "Chrome"}
    monkeypatch.setattr(app_tracker, "_foreground_app", lambda: now["app"])
    yield now
    app_tracker._unsaved.clear()


def test_adds_up_and_answers_with_what_is_not_saved_yet(tracker):
    for app in ("Chrome", "Chrome", None, "Gioco"):
        tracker["app"] = app
        app_tracker._sample()
    assert not app_tracker.DB_PATH.exists()
    got = app_tracker.usage("today")
    assert [a["app"] for a in got["apps"]] == ["Chrome", "Gioco"]
    assert got["current_app"] == "Gioco" and not app_tracker._unsaved
    app_tracker._sample()
    app_tracker._save()
    with sqlite3.connect(app_tracker.DB_PATH) as con:
        rows = dict(con.execute("SELECT app, seconds FROM usage"))
    assert rows == {"Chrome": 20, "Gioco": 20}


def test_nothing_is_lost_when_the_disk_fails(tracker, monkeypatch):
    app_tracker._sample()
    monkeypatch.setattr(app_tracker, "_db", lambda: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        app_tracker._save()
    assert sum(app_tracker._unsaved.values()) == app_tracker.INTERVAL_S
