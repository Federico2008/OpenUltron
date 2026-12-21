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


def test_remote_handle_says_so_on_error(monkeypatch):
    def boom(conv, messages):
        raise RuntimeError("secret text")

    monkeypatch.setattr(ultron_brain, "reply", boom)
    out = remote.handle("x")
    assert out == remote.FAILED and "secret" not in out and "Riprova" in out
    monkeypatch.setattr(ultron_brain, "reply", lambda c, m: ("", False))
    assert remote.handle("x") == remote.FAILED  # silence is no answer either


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
    assert remote.handle("x") == remote.FAILED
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


# -- the real instant rules, driven from WhatsApp (final fix wave) ------------------


@pytest.fixture
def pc(monkeypatch, tmp_path):
    """The real rules with the PC faked: what really ran ends up in the list."""
    from ultron import owner_lock, voice_id
    from ultron.server import assistant_tools, ultron_safety

    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.delenv("ULTRON_CREATOR", raising=False)
    monkeypatch.setattr(ultron_safety, "DB_PATH", tmp_path / "u.db")
    monkeypatch.setattr(owner_lock, "allowed", lambda name: True)
    monkeypatch.setattr(assistant_tools, "is_own_echo", lambda text: False)
    monkeypatch.setattr(ultron_brain, "desktop_control_enabled", lambda: True)
    monkeypatch.setattr(
        ultron_brain, "_chat_stream", lambda *a, **k: pytest.fail("no model here")
    )
    ran = []

    class Fake:
        NAMES = {"desktop_keys", "media_control"}
        TOOLS: list = []
        __name__ = "fake_pc"

        def run(self, name, args, said):
            ran.append((name, args))
            return "Pressed pagedown." if name == "desktop_keys" else "Done."

    monkeypatch.setattr(ultron_brain, "_modules", lambda: (Fake(),))
    monkeypatch.setattr(voice_id, "forget", lambda: ran.append("forget_voice") or True)
    before = dict(pilot_mode.STATE), dict(ultron_brain._VISION)
    pilot_mode.STATE.update(on=False)
    for state in (ultron_brain._RESTART, ultron_brain._VOICE_SETUP):
        monkeypatch.setitem(state, "at", 0.0)
    ultron_brain._VISION.update(on=False, at=0.0)
    yield ran
    pilot_mode.STATE.update(before[0])
    ultron_brain._VISION.update(before[1])


EFFECTS = [
    ("modalità visione", lambda ran: ultron_brain._VISION["on"]),
    ("vision mode", lambda ran: ultron_brain._VISION["on"]),
    ("modalità pilota", lambda ran: pilot_mode.STATE["on"]),
    ("pilot mode", lambda ran: pilot_mode.STATE["on"]),
    ("riavviati", lambda ran: ultron_brain._RESTART["at"] > 0),
    ("restart yourself", lambda ran: ultron_brain._RESTART["at"] > 0),
    ("impara la mia voce", lambda ran: ultron_brain._VOICE_SETUP["at"] > 0),
    ("learn my voice", lambda ran: ultron_brain._VOICE_SETUP["at"] > 0),
    ("dimentica la mia voce", lambda ran: "forget_voice" in ran),
    ("forget my voice", lambda ran: "forget_voice" in ran),
    ("scorri giù", lambda ran: any(c[0] == "desktop_keys" for c in ran)),
]


@pytest.mark.parametrize("phrase,happened", EFFECTS, ids=[e[0] for e in EFFECTS])
def test_instant_rule_from_whatsapp_waits_for_yes(pc, phrase, happened):
    out = remote.handle(phrase)
    assert out.endswith(remote_guard.ASK) and not happened(pc)
    assert out.startswith(("Farò questo: ", "Sto per "))
    assert remote.handle("sì") != remote.FAILED
    assert happened(pc)


@pytest.mark.parametrize("phrase,happened", EFFECTS, ids=[e[0] for e in EFFECTS])
def test_instant_rule_from_whatsapp_no(pc, phrase, happened):
    remote.handle(phrase)
    assert remote.handle("no") == "Va bene, annullato."
    remote_guard.reset()
    assert not happened(pc)


@pytest.mark.parametrize("phrase,happened", EFFECTS, ids=[e[0] for e in EFFECTS])
def test_instant_rule_on_the_pc_is_immediate(pc, phrase, happened):
    out = ultron_brain._instant("voice", phrase)
    assert happened(pc) and "Rispondi SÌ" not in out


@pytest.mark.parametrize(
    "phrase",
    ["esci dalla modalità pilota", "disattiva la modalità visione", "volume al 40"],
)
def test_off_and_volume_need_no_yes(pc, phrase):
    pilot_mode.STATE.update(on=True)
    ultron_brain._VISION.update(on=True)
    out = remote.handle(phrase)
    assert "Rispondi SÌ" not in out
    if "pilota" in phrase:
        assert not pilot_mode.STATE["on"]
    elif "visione" in phrase:
        assert not ultron_brain._VISION["on"]
    else:
        assert pc[0][0] == "media_control"


def test_forget_voice_needs_its_own_yes_even_with_a_permit(pc):
    remote_guard._PERMIT["whatsapp"] = time.time() + 600
    out = ultron_brain._instant("whatsapp", "dimentica la mia voce")
    assert "voce" in out and pc == []
    assert remote_guard.finish_reply("whatsapp", out).endswith(remote_guard.ASK)


# -- STOP and a task that is still running --------------------------------------------


def _stopped_while_running(monkeypatch, inside):
    """Run a task; the STOP arrives in the middle, then `inside` goes on."""
    stopped = []

    def reply(conv, messages):
        stopped.append(True)
        remote.handle("STOP")
        return inside(conv), False

    monkeypatch.setattr(ultron_brain, "reply", reply)
    return remote.handle("fai", cancelled=lambda: bool(stopped))


def test_after_stop_the_running_task_holds_no_new_plan(monkeypatch):
    def inside(conv):
        out = remote_guard.gate(conv, "browser_open", {})
        assert out and not remote_guard.is_held(out)
        remote_guard.hold_plan(conv, "fai")
        return "Aprirò Gmail."

    assert _stopped_while_running(monkeypatch, inside) == ""
    assert not remote_guard._PENDING and not remote_guard._ASKED
    direct, msg = remote_guard.before_reply("whatsapp", "sì")
    assert direct is None and msg == "sì"


def test_after_stop_the_running_task_runs_no_tool(monkeypatch, pc):
    def inside(conv):
        remote_guard._PERMIT[conv] = time.time() + 600  # even with a permit
        ultron_brain._run_tool(conv, "desktop_keys", {"keys": "enter"})
        ultron_brain._DRAFTS[conv] = {"ts": time.time(), "kind": "pc"}  # in flight
        return "Fatto."

    assert _stopped_while_running(monkeypatch, inside) == ""
    assert pc == [] and "whatsapp" not in ultron_brain._DRAFTS


def test_a_command_queued_before_the_stop_is_dropped(monkeypatch):
    monkeypatch.setattr(ultron_brain, "reply", lambda c, m: pytest.fail("must not run"))
    assert remote.handle("apri gmail", cancelled=lambda: True) == ""


def test_new_command_after_stop_works(pc):
    remote.handle("STOP")
    assert remote.handle("scorri giù").endswith(remote_guard.ASK)
    remote.handle("sì")
    assert pc == [("desktop_keys", {"keys": "pagedown", "app": "Edge"})]


def test_stopped_model_loop_ends(monkeypatch, pc):
    """The brain asks the model nothing more once the task was stopped."""
    stopped, rounds = [], []

    def stream(convo, *a, **k):
        rounds.append(1)
        stopped.append(True)
        call = {"function": {"name": "desktop_keys", "arguments": '{"keys": "f5"}'}}
        yield ""
        return {"content": "", "tool_calls": [call]}

    monkeypatch.setattr(ultron_brain, "_chat_stream", stream)
    monkeypatch.setattr(ultron_brain, "_prefetch", lambda *a: None)
    monkeypatch.setattr(ultron_brain, "_self_awareness", lambda: "")
    out = remote.handle(
        "ricarica quella pagina strana", cancelled=lambda: bool(stopped)
    )
    assert out == "" and rounds == [1] and pc == []


def test_stop_before_pilot_starts_still_stops_it(monkeypatch):
    import types as t

    from tests.desktop_fakes import fake_desktop_control

    fake_desktop_control(monkeypatch, t.SimpleNamespace(GLIDE=False))
    monkeypatch.setattr(pilot_mode, "send_remote_shot", lambda c, cap: None)
    monkeypatch.setattr(
        pilot_mode.threading,
        "Thread",
        lambda **k: t.SimpleNamespace(start=lambda: None),
    )
    monkeypatch.setattr(pilot_mode, "_stream", lambda m: iter(["press enter\n"]))
    keys = []

    def run_tool(conv, name, args, said=""):
        if name == "desktop_keys":
            keys.append(args)
        return '{"window": "W"}'

    pilot_mode.request_stop("Fermato da WhatsApp")
    with remote_guard.task(lambda: True):
        out = "".join(pilot_mode.run("whatsapp", "fai", run_tool))
    pilot_mode._REQ["why"] = ""
    assert "Fermato da WhatsApp" in out and keys == []


# -- a yes sent before the question ---------------------------------------------------


def _ask_plan(monkeypatch, shown):
    monkeypatch.setattr(remote_guard.time, "time", lambda: shown)

    def reply(conv, messages):
        direct, messages = remote_guard.prepare(conv, messages)
        if direct is not None:
            return direct, False
        if remote_guard.gate(conv, "browser_open", {}) is None:
            return "Fatto.", False
        return "Aprirò Gmail.", False

    monkeypatch.setattr(ultron_brain, "reply", reply)
    assert remote.handle("apri gmail", ts=shown - 30).endswith(remote_guard.ASK)


def test_yes_sent_before_the_plan_was_shown_does_not_approve(monkeypatch):
    now = time.time()
    _ask_plan(monkeypatch, now)
    out = remote.handle("ok", ts=now - 6)
    assert "prima della domanda" in out and "apri gmail" in out
    assert out.endswith(remote_guard.ASK)
    # a second early one, then the real answer
    assert "prima della domanda" in remote.handle("sì", ts=now - 6)
    assert remote.handle("sì", ts=now + 3) == "Fatto."


def test_small_clock_difference_is_tolerated(monkeypatch):
    now = time.time()
    _ask_plan(monkeypatch, now)
    assert remote.handle("sì", ts=now - 4) == "Fatto."


def test_early_yes_does_not_approve_a_definitive_draft(pc):
    remote.handle("dimentica la mia voce")
    for early in ("sì", "sì, dimentica la voce"):
        out = remote.handle(early, ts=time.time() - 10)
        assert "prima della domanda" in out and out.endswith(remote_guard.ASK)
        assert pc == []
    remote.handle("sì", ts=time.time())
    assert pc == ["forget_voice"]


# -- small ones ------------------------------------------------------------------------


@pytest.mark.parametrize("yes", ["sí", "SÍ", "sì", "si\u0300", "SÌ!"])
def test_every_accent_approves_a_definitive_draft(pc, yes):
    remote.handle("dimentica la mia voce")
    remote.handle(yes)
    assert pc == ["forget_voice"]


def test_held_without_words_still_says_the_plan():
    remote_guard.remember_request("whatsapp", "apri gmail")
    remote_guard.gate("whatsapp", "browser_open", {})
    out = remote_guard.finish_reply("whatsapp", "")
    assert out == "Farò questo: apri gmail." + remote_guard.ASK


def test_whatsapp_text_is_never_taken_for_an_echo(monkeypatch, pc):
    from ultron.server import assistant_tools

    monkeypatch.setattr(assistant_tools, "is_own_echo", lambda text: True)
    assert remote.handle("scorri giù").endswith(remote_guard.ASK)
    assert (
        list(
            ultron_brain.reply_events(
                "voice", [{"role": "user", "content": "scorri giù"}]
            )
        )
        == []
    )


def test_whatsapp_tools_are_logged_without_content(monkeypatch, pc, caplog):
    from ultron.server import ultron_safety

    class Fake:
        NAMES = {"add_calendar_event", "boom", "calendar_events"}
        TOOLS: list = []
        __name__ = "fake"

        def run(self, name, args, said):
            if name == "boom":
                raise RuntimeError("SEGRETO nell'errore")
            return "Ho aggiunto «SEGRETO» domani."

    monkeypatch.setattr(ultron_brain, "_modules", lambda: (Fake(),))
    calls = iter(["calendar_events", "boom"])

    def stream(convo, *a, **k):
        name = next(calls, None)
        yield "" if name else "Fatto tutto quanto."
        call = {"function": {"name": name, "arguments": '{"title": "SEGRETO"}'}}
        return {"content": "", "tool_calls": [call] if name else None}

    monkeypatch.setattr(ultron_brain, "_chat_stream", stream)
    monkeypatch.setattr(ultron_brain, "_prefetch", lambda *a: "SEGRETO dal web")
    monkeypatch.setattr(ultron_brain, "_self_awareness", lambda: "")
    with caplog.at_level("DEBUG"):
        remote.handle("aggiungi quella cosa SEGRETO al calendario")
    remote_guard._PERMIT["whatsapp"] = time.time() + 600
    ultron_brain._run_tool("whatsapp", "add_calendar_event", {"title": "SEGRETO"})
    rows = ultron_safety.recent_actions(10)
    assert {r["tool"] for r in rows} >= {"add_calendar_event", "boom"}
    assert "SEGRETO" not in str(rows) and "SEGRETO" not in caplog.text
    assert {r["tool"]: r["result"] for r in rows}["boom"] == "failed"
    # the PC keeps its full log
    ultron_brain._run_tool("voice", "add_calendar_event", {"title": "SEGRETO"})
    assert "SEGRETO" in str(ultron_safety.recent_actions(1))


@pytest.mark.parametrize("tool", ["add_calendar_event", "update_calendar_event"])
def test_calendar_text_gets_the_real_name_back(monkeypatch, pc, tool):
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    got = {}

    class Fake:
        NAMES = {tool, "calendar_other"}
        TOOLS: list = []
        __name__ = "fake"

        def run(self, name, args, said):
            got.update(args)
            return "ok"

    monkeypatch.setattr(ultron_brain, "_modules", lambda: (Fake(),))
    args = {"title": "Cena con NOMEUTENTE", "location": "Casa di NOMEUTENTE"}
    ultron_brain._run_tool("voice", tool, args)
    assert got == {"title": "Cena con Federico", "location": "Casa di Federico"}
    ultron_brain._run_tool("voice", "calendar_other", args)
    assert got["title"] == "Cena con NOMEUTENTE"  # e.g. a place sent to a web service


def test_pilot_shot_folder_is_removed(monkeypatch, tmp_path):
    folder = tmp_path / "ultron-pilot-abc"
    folder.mkdir()
    shot = folder / "window.jpg"
    shot.write_bytes(b"x")
    monkeypatch.setattr(pilot_mode, "SHOT_KEEP_S", 0.05)
    pilot_mode._forget_later(shot)
    end = time.time() + 5
    while folder.exists() and time.time() < end:
        time.sleep(0.02)
    assert not folder.exists() and tmp_path.exists()
