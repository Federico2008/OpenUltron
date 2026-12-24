"""The floating orb draws only the looks it shows."""

from __future__ import annotations

import threading

import pytest

ud = pytest.importorskip("ultron.ultron_desktop")
pytest.importorskip("PIL")


def _wait() -> None:
    for t in threading.enumerate():
        if t.name == "ultron-look":
            t.join(2)


@pytest.fixture
def looks():
    clock, drawn = [1000.0], []

    def draw(look, size):
        drawn.append(look)
        return [f"{look[0]}{i}" for i in range(3)]

    it = ud.Looks(96, photo=lambda f: f"photo {f}", draw=draw, now=lambda: clock[0])
    it.clock, it.log = clock, drawn
    return it


def test_a_look_is_drawn_once_when_needed(looks):
    assert looks.get("idle") == []
    _wait()
    assert looks.get("idle") == ["photo idle0", "photo idle1", "photo idle2"]
    assert looks.get("idle") and looks.log == [("idle", False)]
    assert looks.drawn == {}  # the picture itself is not kept twice


def test_the_last_look_stands_in_meanwhile(looks):
    looks.get("idle")
    _wait()
    looks.get("idle")
    assert looks.get("hearing")[0] == "photo idle0"
    _wait()
    assert looks.get("hearing")[0] == "photo hearing0"
    assert looks.get("follow")[0] == "photo hearing0"  # the same loop


def test_looks_are_forgotten_when_calm(looks):
    for state in ("idle", "hearing", "idle"):
        looks.get(state)
        _wait()
        looks.get(state)
    looks.clock[0] += 61
    looks.get("idle")
    assert set(looks.ready) == {("idle", False)}


def test_a_broken_file_is_tried_once(looks, caplog):
    looks.draw = lambda look, size: 1 / 0
    looks.get("error")
    _wait()
    assert looks.get("error") == [] and ("error", False) in looks.busy


def test_the_real_files_draw():
    frames = ud.orb_frames(ud.orb_look("paused"), 24)
    assert len(frames) > 10 and frames[0].size == (24, 24)
    r, g, b, a = frames[0].split()
    assert list(r.getdata()) == list(g.getdata()) == list(b.getdata())


def test_a_drawing_problem_does_not_stop_the_orb(caplog):
    class Root:
        waits: list[int] = []

        def after(self, ms, fn):
            self.waits.append(ms)

    widget = ud.Widget.__new__(ud.Widget)
    widget.app = type("App", (), {"done": False})()
    widget.root = Root()
    widget._show = lambda: 1 / 0
    widget._frame()
    assert widget.root.waits == [5000]
    assert "could not be drawn" in caplog.text
