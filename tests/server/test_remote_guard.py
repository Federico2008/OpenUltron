"""WhatsApp commands: one yes per task, STOP, definitive actions keep their own yes."""

from __future__ import annotations

import time

import pytest

from ultron import remote
from ultron.server import pilot_mode, remote_guard, ultron_brain


@pytest.fixture(autouse=True)
def _clean():
    remote_guard.reset()
    ultron_brain._DRAFTS.clear()
    remote._history.clear()
    yield
    remote_guard.reset()
    ultron_brain._DRAFTS.clear()


@pytest.fixture
def clock():
    t0 = time.time()
    return lambda: t0


def hold(clock):
    remote_guard.gate("whatsapp", "browser_open", {}, now=clock)
    remote_guard.remember_request("whatsapp", "apri gmail")


def held(name="browser_click"):
    return (remote_guard.gate("whatsapp", name, {}) or "").startswith("HELD")


def test_risky_tool_is_held_without_permission():
    assert remote_guard.gate("whatsapp", "close_app", {"name": "chrome"}).startswith(
        "HELD"
    )


def test_local_conversation_not_affected():
    assert remote_guard.gate("voice", "close_app", {}) is None


def test_safe_tool_runs():
    assert remote_guard.gate("whatsapp", "get_weather", {}) is None


def test_yes_approves_and_replays(clock):
    remote_guard.gate("whatsapp", "browser_open", {})
    remote_guard.remember_request("whatsapp", "apri gmail e rispondi a marco")
    direct, msg = remote_guard.before_reply("whatsapp", "sì", now=clock)
    assert direct is None and "apri gmail e rispondi a marco" in msg
    assert "approved the plan" in msg
    assert remote_guard.gate("whatsapp", "browser_click", {}) is None


@pytest.mark.parametrize("yes", ["si", "SÌ", "sí", "Sì!", "sì, vai"])
def test_accent_insensitive_yes(clock, yes):
    hold(clock)
    remote_guard.before_reply("whatsapp", yes, now=clock)
    assert remote_guard.gate("whatsapp", "browser_click", {}) is None


@pytest.mark.parametrize(
    "text", ["sì?", "sì, ma prima dimmi che ore sono", "sì però no"]
)
def test_question_or_but_does_not_approve(clock, text):
    hold(clock)
    direct, msg = remote_guard.before_reply("whatsapp", text, now=clock)
    assert direct is None and msg == text
    assert held()


def test_yes_after_2_minutes_expired(clock):
    hold(clock)
    remote_guard.before_reply("whatsapp", "sì", now=lambda: clock() + 121)
    assert held()


def test_permission_expires_after_10_minutes(clock):
    hold(clock)
    remote_guard.before_reply("whatsapp", "sì", now=clock)
    assert remote_guard.gate(
        "whatsapp", "browser_click", {}, now=lambda: clock() + 601
    ).startswith("HELD")


def test_new_request_revokes_permission(clock):
    hold(clock)
    remote_guard.before_reply("whatsapp", "sì", now=clock)
    remote_guard.before_reply("whatsapp", "che tempo fa?", now=clock)
    assert held()


def test_yes_while_permitted_keeps_permission(clock):
    hold(clock)
    remote_guard.before_reply("whatsapp", "sì", now=clock)
    remote_guard.before_reply("whatsapp", "sì", now=clock)
    assert remote_guard.gate("whatsapp", "browser_click", {}) is None


def test_no_cancels_plan(clock):
    hold(clock)
    direct, _ = remote_guard.before_reply("whatsapp", "no", now=clock)
    assert direct == "Va bene, annullato."
    assert held()


def test_other_text_drops_plan(clock):
    hold(clock)
    direct, msg = remote_guard.before_reply("whatsapp", "che ore sono?", now=clock)
    assert direct is None and msg == "che ore sono?"
    direct, msg = remote_guard.before_reply("whatsapp", "sì", now=clock)
    assert "apri gmail" not in msg and held()


def test_stop_stops_pilot(monkeypatch, clock):
    called = []
    monkeypatch.setattr(pilot_mode, "request_stop", called.append)
    hold(clock)
    remote_guard.before_reply("whatsapp", "sì", now=clock)
    for word in ("STOP", "fermati", "basta"):
        called.clear()
        direct, _ = remote_guard.before_reply("whatsapp", word)
        assert called == ["Fermato da WhatsApp"] and direct == "🤖 Fermato."
    assert held()


def test_stop_flag_stops_running_loop(monkeypatch):
    import types as t

    from tests.desktop_fakes import fake_desktop_control

    fake_desktop_control(monkeypatch, t.SimpleNamespace(GLIDE=False))
    monkeypatch.setattr(pilot_mode, "send_remote_shot", lambda c, cap: None)
    shots = {"n": 0}

    def stream(msgs):
        shots["n"] += 1
        pilot_mode.request_stop("Fermato da WhatsApp")  # STOP arrives mid-run
        return iter(["press enter\n"])

    monkeypatch.setattr(pilot_mode, "_stream", stream)
    monkeypatch.setattr(
        pilot_mode.threading,
        "Thread",
        lambda **k: t.SimpleNamespace(start=lambda: None),
    )
    out = "".join(
        pilot_mode.run("whatsapp", "fai", lambda c, n, a, s="": '{"window": "W"}')
    )
    assert "Fermato da WhatsApp" in out and shots["n"] == 1
    pilot_mode._REQ["why"] = ""


def test_finish_reply_appends_exact_question(clock):
    hold(clock)
    out = remote_guard.finish_reply("whatsapp", "Aprirò Gmail.")
    assert out.endswith("\n\nRispondi SÌ per confermare (scade tra 2 minuti).")
    assert remote_guard.finish_reply("whatsapp", "Ciao") == "Ciao"
    assert remote_guard.finish_reply("voice", "x") == "x"


def test_finish_reply_ends_permission(clock):
    hold(clock)
    remote_guard.before_reply("whatsapp", "sì", now=clock)
    remote_guard.finish_reply("whatsapp", "Fatto.")
    assert held()


def test_definitive_action_still_needs_its_own_yes(monkeypatch, clock):
    ran = []

    class Mod:
        NAMES = {"power"}
        __name__ = "fake_power"

        def run(self, name, args, said):
            return {"confirm": "Spengo il PC?", "action": "off", "args": {}}

        def execute(self, action, args):
            ran.append(action)
            return "ok"

    monkeypatch.setattr(ultron_brain, "_modules", lambda: [Mod()])
    monkeypatch.setattr(ultron_brain, "log_action", lambda *a, **k: None)
    hold(clock)
    remote_guard.before_reply("whatsapp", "sì", now=clock)
    out = ultron_brain._run_tool_raw("whatsapp", "power", {"action": "off"})
    assert out.startswith("Prepared but NOT done")
    assert "whatsapp" in ultron_brain._DRAFTS and not ran


def test_brain_hook_stop_and_note(monkeypatch):
    monkeypatch.setattr(pilot_mode, "request_stop", lambda r: None)
    assert ultron_brain.reply("whatsapp", [{"role": "user", "content": "stop"}]) == (
        "🤖 Fermato.",
        False,
    )
    seen = []
    monkeypatch.setattr(
        ultron_brain, "reply_stream", lambda c, m: seen.append(m) or iter(["ok"])
    )
    ultron_brain.reply("whatsapp", [{"role": "user", "content": "ciao"}])
    assert "WhatsApp" in seen[0][0]["content"]
    seen.clear()
    ultron_brain.reply("voice", [{"role": "user", "content": "ciao"}])
    assert seen[0] == [{"role": "user", "content": "ciao"}]


def test_remote_handle_uses_brain_and_guard(monkeypatch, clock):
    calls = []

    def fake_reply(conv, messages):
        calls.append((conv, [m["content"] for m in messages]))
        remote_guard.gate(conv, "browser_open", {})
        return "Aprirò Gmail.", False

    monkeypatch.setattr(ultron_brain, "reply", fake_reply)
    out = remote.handle("apri gmail")
    assert calls[0] == ("whatsapp", ["apri gmail"])
    assert out.endswith("Rispondi SÌ per confermare (scade tra 2 minuti).")
    remote.handle("altro")
    assert len(calls[1][1]) == 3  # history kept


def test_remote_handle_returns_empty_on_error(monkeypatch):
    def boom(conv, messages):
        raise RuntimeError("secret text")

    monkeypatch.setattr(ultron_brain, "reply", boom)
    assert remote.handle("x") == ""


# -- Pilot from remote: screenshots ---------------------------------------------


class _Link:
    def __init__(self):
        self.sent = []

    def send_image(self, path, caption):
        self.sent.append((path, caption))
        return True


def test_remote_run_sends_screenshot(monkeypatch):
    from ultron import whatsapp_link

    link = _Link()
    monkeypatch.setattr(whatsapp_link, "link", lambda: link)
    monkeypatch.setattr(pilot_mode, "_password_on_screen", lambda: False)
    monkeypatch.setattr(pilot_mode, "_take_shot", lambda: "/tmp/fake.jpg")
    assert pilot_mode.send_remote_shot("whatsapp", "Fatto") is True
    assert link.sent == [("/tmp/fake.jpg", "Fatto")]


def test_password_field_no_screenshot(monkeypatch):
    from ultron import whatsapp_link

    link = _Link()
    monkeypatch.setattr(whatsapp_link, "link", lambda: link)
    monkeypatch.setattr(pilot_mode, "_password_on_screen", lambda: True)
    monkeypatch.setattr(pilot_mode, "_take_shot", lambda: pytest.fail("must not shoot"))
    assert pilot_mode.send_remote_shot("whatsapp", "Fatto") is False
    assert not link.sent


def test_no_link_or_local_conv_does_nothing(monkeypatch):
    from ultron import whatsapp_link

    monkeypatch.setattr(whatsapp_link, "link", lambda: None)
    monkeypatch.setattr(pilot_mode, "_take_shot", lambda: pytest.fail("must not shoot"))
    monkeypatch.setattr(pilot_mode, "_password_on_screen", lambda: False)
    assert pilot_mode.send_remote_shot("whatsapp", "x") is False
    link = _Link()
    monkeypatch.setattr(whatsapp_link, "link", lambda: link)
    assert pilot_mode.send_remote_shot("voice", "x") is False
    assert not link.sent


def test_pilot_run_remote_sends_at_end(monkeypatch):
    import types as t

    from tests.desktop_fakes import fake_desktop_control

    fake_desktop_control(monkeypatch, t.SimpleNamespace(GLIDE=False))
    sent = []
    monkeypatch.setattr(pilot_mode, "send_remote_shot", lambda c, cap: sent.append(c))

    class NoStop:
        why = ""
        quiet_until = 0.0
        mark = lambda self: None  # noqa: E731
        moved = lambda self: False  # noqa: E731
        close = lambda self: None  # noqa: E731

    monkeypatch.setattr(pilot_mode, "_Stop", NoStop)
    monkeypatch.setattr(pilot_mode, "_stream", lambda m: iter(['done "Fatto."']))

    def run_tool(conv, name, args, said=""):
        return '{"window": "Calc", "elements": []}'

    list(pilot_mode.run("whatsapp", "fai", run_tool))
    assert sent == ["whatsapp"]


@pytest.mark.parametrize(
    "name",
    [
        "bugbounty_scope",
        "bugbounty_recon",
        "open_website",
        "open_app",
        "lock_pc",
        "sentinel_mode",
        "bugbounty_scan",
    ],
)
def test_more_risky_names_held(name):
    assert held(name)


@pytest.mark.parametrize(
    "name", ["remember", "forget", "set_reminder", "cancel_reminder"]
)
def test_reminders_not_held(name):
    assert remote_guard.gate("whatsapp", name, {}) is None


def test_stop_does_not_wait_for_running_task(monkeypatch):
    import threading

    inside, release = threading.Event(), threading.Event()
    stops = []
    monkeypatch.setattr(pilot_mode, "request_stop", stops.append)

    def slow(conv, messages):
        inside.set()
        release.wait(5)
        return "fatto", False

    monkeypatch.setattr(ultron_brain, "reply", slow)
    t = threading.Thread(target=remote.handle, args=("apri qualcosa",))
    t.start()
    assert inside.wait(2)
    done = []
    s = threading.Thread(target=lambda: done.append(remote.handle("STOP")))
    s.start()
    s.join(1)
    assert done == ["🤖 Fermato."] and stops
    release.set()
    t.join(2)


def test_error_revokes_permission(monkeypatch, clock):
    hold(clock)
    remote_guard.before_reply("whatsapp", "sì", now=clock)
    monkeypatch.setattr(ultron_brain, "reply", lambda c, m: 1 / 0)
    assert remote.handle("x") == ""
    assert held()


def test_instant_command_held_is_italian_with_ask(monkeypatch):
    monkeypatch.setattr(ultron_brain, "_instant_raw", ultron_brain._instant_raw)
    monkeypatch.setattr(
        ultron_brain,
        "_INSTANT",
        [
            (
                __import__("re").compile("scorri giù"),
                lambda m: ("desktop_keys", {"keys": "pagedown"}),
            )
        ],
    )
    monkeypatch.setattr(ultron_brain.lang, "current", lambda: "en")
    monkeypatch.setattr(ultron_brain, "_prefetch", lambda *a, **k: None)
    out = remote.handle("scorri giù")
    assert "HELD" not in out and out.endswith(remote_guard.ASK)
    assert out.startswith("Farò questo: scorri giù")


def test_leftover_held_text_is_replaced():
    remote_guard.remember_request("whatsapp", "apri gmail")
    out = remote_guard.finish_reply("whatsapp", remote_guard.HELD_TEXT)
    assert "HELD" not in out and out.endswith(remote_guard.ASK)


def test_approved_note_stripped_for_instant(clock):
    hold(clock)
    _, msg = remote_guard.before_reply("whatsapp", "sì", now=clock)
    assert remote_guard.strip_note(msg) == "apri gmail"


def test_no_with_request_is_new_request(clock):
    remote_guard.gate("whatsapp", "browser_open", {}, now=clock)
    remote_guard.remember_request("whatsapp", "apri gmail")
    remote_guard.before_reply("whatsapp", "sì", now=clock)
    remote_guard.before_reply("whatsapp", "no, apri gmail", now=clock)
    assert held()


def test_pilot_rounds_continue_question_replays(clock):
    remote_guard.hold_plan("whatsapp", "compila il modulo", now=clock)
    out = remote_guard.finish_reply("whatsapp", "Continuo?")
    assert out.endswith(remote_guard.ASK)
    _, msg = remote_guard.before_reply("whatsapp", "sì", now=clock)
    assert remote_guard.strip_note(msg) == "compila il modulo"
    assert remote_guard.gate("whatsapp", "pilot", {}) is None


def test_screenshot_file_deleted_after_delay(monkeypatch, tmp_path):
    from ultron import whatsapp_link

    f = tmp_path / "w.jpg"
    f.write_bytes(b"x")
    monkeypatch.setattr(whatsapp_link, "link", lambda: _Link())
    monkeypatch.setattr(pilot_mode, "_password_on_screen", lambda: False)
    monkeypatch.setattr(pilot_mode, "_take_shot", lambda: f)
    monkeypatch.setattr(pilot_mode, "SHOT_KEEP_S", 0.05)
    pilot_mode.send_remote_shot("whatsapp", "x")
    time.sleep(0.3)
    assert not f.exists()
