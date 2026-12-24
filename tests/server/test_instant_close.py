""" "Chiudi la calcolatrice" needs no model: Ultron asks for the yes by itself. The free
requests are 50 a day, and the model took half a second to do the same."""

from types import SimpleNamespace as NS

import pytest

from ultron.server import assistant_tools, pc_control, ultron_brain


@pytest.fixture(autouse=True)
def calculator(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.setattr(ultron_brain, "_DRAFTS", {})
    running = NS(info={"name": "CalculatorApp.exe"}, terminate=lambda: closed.append(1))
    closed: list[int] = []
    monkeypatch.setattr(
        pc_control,
        "_match_processes",
        lambda name: [running] if name == "calculator" else [],
    )
    monkeypatch.setattr(pc_control.psutil, "wait_procs", lambda p, timeout: (p, []))
    return closed


def say(text):
    return ultron_brain.reply("c", [{"role": "user", "content": text}])[0]


def test_closing_an_app_asks_and_then_closes(calculator, monkeypatch):
    monkeypatch.setattr(ultron_brain.llm, "stream", lambda *a, **k: 1 / 0)
    asked = say("Chiudi la calcolatrice")
    assert asked.startswith("Sto per chiudere CalculatorApp") and not calculator
    assert say("sì") == "Ho chiuso la calcolatrice."
    assert calculator == [1]


def test_what_is_not_an_open_app_goes_to_the_model():
    for said in ("chiudi la finestra", "chiudi la calcolatrice e apri paint"):
        assert ultron_brain._instant("c", said) is None


def test_mute_is_not_a_switch(monkeypatch):
    """The key is one: "muto" with the sound already off turned it on."""
    from ultron import win

    out = []
    monkeypatch.setattr(win, "set_mute", out.append)
    monkeypatch.setattr(assistant_tools, "_tap", lambda *a: 1 / 0)
    assert ultron_brain._instant("c", "muto") == "Fatto: audio disattivato."
    assert ultron_brain._instant("c", "togli il muto") == "Fatto: audio riattivato."
    assert ultron_brain._instant("c", "unmute") == "Fatto: audio riattivato."
    assert out == [True, False, False]


def test_the_window_shows_the_actions_in_italian(monkeypatch):
    done = [{"ts": 1.0, "tool": "open_app", "args": "{}", "result": "Opened paint."}]
    monkeypatch.setattr(ultron_brain, "recent_actions", lambda limit: done)
    assert ultron_brain._shown_actions(5)[0]["result"] == "Ho aperto Paint."
