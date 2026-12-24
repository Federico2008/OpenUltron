"""The server crashed while the desktop app went on: Ultron stayed mute until restarted
by hand. Now the app starts it again."""

from types import SimpleNamespace as NS

import pytest

from ultron import ultron_desktop as d


@pytest.fixture
def started(monkeypatch):
    out: list[int] = []
    monkeypatch.setattr(d, "API", "http://127.0.0.1:8123")
    monkeypatch.setattr(d, "_port_open", lambda port: False)
    monkeypatch.setattr(d, "_start_server", lambda port: out.append(port))
    return out


def test_a_server_that_is_gone_is_started_again(started):
    lost, now = d.Lost(), 100.0
    for _ in range(4):  # it may be slow, or be restarting: wait a little
        lost.look(now)
        now += 0.5
    assert started == []
    lost.look(now + 1)
    assert started == [8123]


def test_one_that_keeps_falling_is_tried_less_and_less(started):
    lost = d.Lost()
    for second in range(0, 200):
        lost.look(100.0 + second)
    assert len(started) == 3  # after 3, 33 and 93 seconds
    lost.found()
    for second in range(0, 5):
        lost.look(500.0 + second)
    assert len(started) == 4  # it had come back: hurry again


def test_a_server_that_is_only_slow_is_left_alone(started, monkeypatch):
    monkeypatch.setattr(d, "_port_open", lambda port: True)
    lost = d.Lost()
    for second in range(0, 60):
        lost.look(100.0 + second)
    assert started == []


def test_the_app_looks_when_the_server_does_not_answer(started, monkeypatch):
    app = d.UltronApp.__new__(d.UltronApp)
    app.done, looks = False, []

    def look(_self, _now):
        looks.append(1)
        app.done = len(looks) > 1  # and closing Ultron stops it

    monkeypatch.setattr(d.Lost, "look", look)
    monkeypatch.setattr(d, "_http", NS(get=lambda *a, **k: 1 / 0))
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    app._events()
    assert len(looks) == 2


def test_closing_ultron_leaves_nothing_behind(monkeypatch):
    """After a crash the app finds the server of the copy before it: "Chiudi Ultron"
    left it running, and the window open on nothing."""
    did = []
    app = d.UltronApp.__new__(d.UltronApp)
    app.done, app.mouth = False, NS(stop=lambda: did.append("mouth"))
    monkeypatch.setattr(d, "stop_services", lambda: did.append(("services", app.done)))
    monkeypatch.setattr(d, "stop_server", lambda: did.append("server"))
    monkeypatch.setattr(d, "close_windows", lambda: did.append("window"))
    app.quit(NS(stop=lambda: did.append("icon")), None)
    # done first: or the app would start again the server it has just stopped
    assert did == ["mouth", ("services", True), "server", "window", "icon"]


def test_looking_for_the_window_asks_nothing_of_ours(monkeypatch):
    """Closing Ultron hung here: the orb's thread had ended, and can't tell a title."""
    kinds = {1: "TkTopLevel", 2: "Chrome_WidgetWin_1", 3: "Chrome_WidgetWin_1"}
    titles = {2: "Posta - Google Chrome", 3: "Ultron"}  # asking 1 is a KeyError
    fake = NS(
        EnumWindows=lambda each, _: [each(h, 0) for h in kinds],
        GetClassNameW=lambda h, buf, n: setattr(buf, "value", kinds[h]),
        GetWindowTextW=lambda h, buf, n: setattr(buf, "value", titles[h]),
    )
    monkeypatch.setattr(d.ctypes, "windll", NS(user32=fake))
    assert d._hud_window() == 3


@pytest.mark.parametrize("hud,start,closed", [(3, 7, [3, 7]), (0, 7, [7]), (3, 0, [3])])
def test_both_windows_are_closed(monkeypatch, hud, start, closed):
    """The start window stays when it asks for something, e.g. to link WhatsApp."""
    got = []
    fake = NS(FindWindowW=lambda *a: start, PostMessageW=lambda h, *a: got.append(h))
    monkeypatch.setattr(d.ctypes, "windll", NS(user32=fake))
    monkeypatch.setattr(d, "_hud_window", lambda: hud)
    d.close_windows()
    assert got == closed
