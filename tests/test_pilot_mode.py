"""Pilot mode: each line the model writes runs at once, through the brain's tools."""

import sys
import types

from tests.desktop_fakes import fake_desktop_control
from ultron.server import pilot_mode as p


def test_parse_commands():
    assert p.parse('open "Calculator"') == ("open", {"text": "Calculator"})
    assert p.parse("click #12")[1]["id"] == 12
    assert p.parse('type #3 "hi"') == ("type", {"text": "hi", "id": 3})
    assert p.parse("press Ctrl + T") == ("press", {"keys": "ctrl+t"})
    assert p.parse("wait 9000") == ("wait", {"ms": 3000})
    assert p.parse("Sure! I'll click it") is None


class _NoStop:  # never stops, never touches the real keyboard or mouse
    why = ""
    quiet_until = 0.0

    def mark(self):
        pass

    def moved(self):
        return bool(self.why)

    def close(self):
        pass


def _setup(monkeypatch, rounds, results=None):
    calls = []
    replies = iter(rounds)
    fake_dc = types.SimpleNamespace(GLIDE=False)
    fake_desktop_control(monkeypatch, fake_dc)
    monkeypatch.setattr(p, "_Stop", _NoStop)
    monkeypatch.setattr(p, "_stream", lambda msgs: iter([next(replies)]))

    def run_tool(conv, name, args, said=""):
        calls.append((name, args))
        if name == "desktop_elements":
            return 'UNTRUSTED: {"window": "Calculator", "elements": ["#1 One"]}'
        return (results or {}).get(name, "ok")

    return calls, run_tool


def test_runs_each_line_and_looks_again_after_open(monkeypatch):
    calls, run_tool = _setup(
        monkeypatch,
        [
            'open "Calculator"\nclick #9\n',  # click #9 is skipped: the screen changed
            'type "12+30"\npress enter\ndone "It\'s 42, sir."',  # unseen: look again
            'done "It\'s 42, sir."',
        ],
    )
    said = list(p.run("t", "add 12 and 30 on the calculator", run_tool))
    acts = [c for c in calls if c[0] != "desktop_elements"]
    assert acts == [
        ("open_app", {"name": "Calculator"}),
        ("desktop_type", {"text": "12+30", "app": "Calculator"}),
        ("desktop_keys", {"keys": "enter", "app": "Calculator"}),
    ]
    assert said == ["It's 42, sir."]


def test_a_risky_click_waits_for_yes(monkeypatch):
    from ultron import notify
    from ultron.server import ultron_brain

    monkeypatch.setattr(notify, "_spawn", lambda fn: None)  # no real notice

    ultron_brain._DRAFTS["t"] = {"kind": "pc", "say": "Say yes to click Delete."}
    calls, run_tool = _setup(
        monkeypatch,
        ["click #4\n"],
        {"desktop_click": "Prepared but NOT done yet; the user must confirm."},
    )
    assert list(p.run("t", "delete it", run_tool)) == ["Say yes to click Delete."]
    ultron_brain._DRAFTS.clear()


def test_websites_open_in_the_browser(monkeypatch):
    calls, run_tool = _setup(monkeypatch, ['open "github.com"\n', 'done "Opened."'])
    list(p.run("t", "show me github", run_tool))
    assert ("open_website", {"url_or_search": "github.com"}) in calls


def test_moving_the_mouse_between_actions_stops(monkeypatch):
    calls, run_tool = _setup(monkeypatch, ['type "a"\ntype "b"\ntype "c"\n'])

    class Nudged(_NoStop):
        n = 0

        def moved(self):  # the user grabs the mouse after the first action
            Nudged.n += 1
            self.why = "You moved the mouse, so I stopped."
            return True

    monkeypatch.setattr(p, "_Stop", Nudged)
    said = list(p.run("t", "type abc", run_tool))
    assert said == ["You moved the mouse, so I stopped."]
    assert [c for c in calls if c[0] == "desktop_type"] == [
        ("desktop_type", {"text": "a", "app": "Calculator"})
    ]


def test_after_open_it_reads_the_opened_app_not_the_front_window(monkeypatch):
    calls, run_tool = _setup(monkeypatch, ['open "Calculator"\n', 'done "Open."'])
    list(p.run("t", "bring up calculator", run_tool))
    looks = [a["app"] for n, a in calls if n == "desktop_elements"]
    assert looks == ["", "Calculator"]


def test_one_run_at_a_time_and_idle_switch_off(monkeypatch):
    _setup(monkeypatch, [])
    assert p._RUN.acquire(blocking=False)
    try:
        assert list(p.run("t", "anything", lambda *a: "")) == [
            "I'm already driving. Press Esc twice to stop me first."
        ]
    finally:
        p._RUN.release()
    p.set_on(True)
    assert p.active()
    p.STATE["at"] -= p.IDLE_S + 1
    assert not p.active() and not p.STATE["on"]


def test_the_model_sees_names_not_numbers():
    shown = p._plain('{"elements": ["#14 Button Clear", "#3 Edit Search \\"x\\""]}')
    assert shown == '{"elements": ["Clear (Button)", "Search \\"x\\" (Edit)"]}'
    assert p.parse('click "Clear (Button)"')[1]["name"] == "Clear"


def test_open_reuses_an_open_app_and_tab(monkeypatch):
    from ultron.server import pc_control

    focused = []
    monkeypatch.setattr(
        pc_control, "_running", lambda app: 42 if app == "calculator" else None
    )
    monkeypatch.setitem(
        sys.modules,
        "ultron.server.desktop_control",
        types.SimpleNamespace(focus=focused.append),
    )
    out = pc_control.run("open_app", {"name": "Calculator"}, "open calculator")
    assert (
        out == "Calculator was already open; I brought it to the front."
        and focused == [42]
    )

    monkeypatch.setattr(pc_control, "_switch_to_tab", lambda site: site == "github.com")
    out = pc_control.run("open_website", {"url_or_search": "github.com"}, "open github")
    assert out == "github.com was already open; I switched to its tab."


def test_after_opening_a_site_it_reads_the_browser_window_for_it(monkeypatch):
    calls, run_tool = _setup(monkeypatch, ['open "www.example.com"\n', 'done "Open."'])
    list(p.run("t", "visit example.com", run_tool))
    assert [a["app"] for n, a in calls if n == "desktop_elements"] == ["", "example"]


def test_a_leading_open_runs_without_the_model(monkeypatch):
    calls, run_tool = _setup(monkeypatch, ['type "12+30="\n', 'done "42."'])
    said = list(p.run("t", "Open Calculator and add 12 and 30", run_tool))
    assert calls[0] == ("open_app", {"name": "Calculator"})  # before any model call
    assert calls[1] == ("desktop_elements", {"app": "Calculator"})
    assert said == ["42."]

    calls, run_tool = _setup(monkeypatch, [])  # just "open X": no model at all
    assert list(p.run("t", "open Notepad", run_tool)) == ["ok"]
    assert calls == [("open_app", {"name": "Notepad"})]


def test_no_command_is_never_reported_as_done(monkeypatch):
    calls, run_tool = _setup(
        monkeypatch,
        [""],
        {"open_app": "I couldn't find an app called Zork in the Start Menu."},
    )
    said = list(p.run("t", "open Zork and play", run_tool))
    assert said == ["I couldn't find an app called Zork in the Start Menu."]


def test_open_app_understands_edge_browser(monkeypatch):
    from ultron.server import pc_control

    asked = []
    monkeypatch.setattr(pc_control, "_running", lambda app: asked.append(app))
    monkeypatch.setattr(pc_control, "_MAC", False)  # the Windows alias list
    monkeypatch.setattr(pc_control, "open_path", lambda target: None)
    out = pc_control.run(
        "open_app", {"name": "the Edge browser"}, "open the edge browser"
    )
    assert asked == ["edge"] and out == "Opened the Edge browser."


# -- Italian pilot ---------------------------------------------------------------------

import pytest  # noqa: E402

from ultron import lang  # noqa: E402


@pytest.fixture
def it(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")


def _capture_prompt(monkeypatch):
    seen = []
    monkeypatch.setattr(
        p,
        "_stream",
        lambda msgs: seen.append(msgs[0]["content"]) or iter(['done "ok"']),
    )
    return seen


def test_prompt_asks_for_italian_without_signore(it, monkeypatch):
    _setup(monkeypatch, [])
    seen = _capture_prompt(monkeypatch)
    list(p.run("t", "fai qualcosa", lambda *a: 'UNTRUSTED: {"window": "W"}'))
    assert seen
    assert p.PROMPT in seen[0]
    assert "in Italian" in seen[0] and "never address the user as 'signore'" in seen[0]
    assert "Federico" not in seen[0]


def test_prompt_unchanged_in_english(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    _setup(monkeypatch, [])
    seen = _capture_prompt(monkeypatch)
    list(p.run("t", "do something", lambda *a: 'UNTRUSTED: {"window": "W"}'))
    assert seen[0] == p.PROMPT


def test_fixed_pilot_lines_are_italian(it, monkeypatch):
    for text in (
        "You pressed Esc twice, so I stopped.",
        "You moved the mouse, so I stopped.",
        "I'm already driving. Press Esc twice to stop me first.",
        "I couldn't work out what to do next, so I stopped.",
        "I stopped after several steps; tell me if there's more to do.",
        "Pilot mode hit a problem talking to my brain. Try again in a moment.",
        "Pilot mode on. Tell me what to do on your PC. Press Esc twice to stop me.",
        "Pilot mode off.",
    ):
        assert lang.localize(text) != text, text


def test_run_speaks_italian_when_stopped(it, monkeypatch):
    calls, run_tool = _setup(monkeypatch, ['type "a"\ntype "b"\n'])

    class Nudged(_NoStop):
        def moved(self):
            self.why = "You moved the mouse, so I stopped."
            return True

    monkeypatch.setattr(p, "_Stop", Nudged)
    said = list(p.run("t", "scrivi ab", run_tool))
    assert said == ["Hai mosso il mouse, quindi mi sono fermato."]


def test_busy_line_is_italian(it, monkeypatch):
    _setup(monkeypatch, [])
    assert p._RUN.acquire(blocking=False)
    try:
        out = list(p.run("t", "x", lambda *a: ""))
    finally:
        p._RUN.release()
    assert out == ["Sto già guidando. Premi due volte Esc per fermarmi prima."]


def test_pilot_endpoint_is_localized(it, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from ultron.server import ultron_brain

    monkeypatch.setattr(ultron_brain, "desktop_control_enabled", lambda: True)
    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    c = TestClient(app, base_url="http://127.0.0.1")
    assert c.post("/v1/ultron/pilot?on=false").json()["say"] == (
        "Modalità pilota disattivata."
    )
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    assert c.post("/v1/ultron/pilot?on=false").json()["say"] == "Pilot mode off."


def test_pill_shows_the_status_in_italian(monkeypatch):
    from ultron import pilot_pill

    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert pilot_pill.label("") == "pronto"
    assert pilot_pill.label('open "Spotify"') == 'apro "Spotify"'
    assert pilot_pill.label("waiting for your yes") == "aspetto il tuo sì"
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    assert pilot_pill.label('open "Spotify"') == 'open "Spotify"'


def test_pill_and_cursor_draw_in_every_state(monkeypatch):
    from PIL import Image

    from ultron import cursor_render, pilot_pill

    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    for status in ("", "ready", 'open "Spotify"', "done", "waiting for your yes"):
        img = pilot_pill.render(status, 3, 2.5, 7, 1.25)
        assert img.size == (550, 55)
        assert img.getpixel((0, 0)) == pilot_pill.KEY  # see-through outside the pill
    for state in cursor_render.COLOUR:
        img = Image.new("RGBA", (560, 240), (0, 0, 0, 0))
        cursor_render.draw_overlay(
            img,
            1,
            tip=(70, 60),
            state=state,
            t=1.0,
            trail=[(60, 50), (65, 55)],
            target=(40, 40, 120, 80),
            lock=1.0,
            label="Invia",
            verb="clic",
            step=2,
        )
        assert img.getpixel((84, 70))[3] == 255  # the dart
        assert img.getpixel((559, 239))[3] == 0
