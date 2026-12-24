from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import pytest

from ultron import notify, stt_fast, whatsapp_link

SELF = "39111@s.whatsapp.net"


class FakeChannel:
    status_value = None

    def status(self):
        return self.status_value

    def __init__(self, **kw):
        self.kw = kw
        self.hook = kw.get("event_hook")
        self.writes: list[dict] = []
        self.connect_calls = 0
        self.disconnected = False

    def connect(self):
        self.connect_calls += 1

    def disconnect(self):
        self.disconnected = True

    def write_command(self, cmd):
        self.writes.append(cmd)


class Env:
    def __init__(self, tmp_path, threaded=False, handler=None):
        self.home = tmp_path
        self.now = 1_000_000.0
        self.handled: list[str] = []
        self.channel: FakeChannel | None = None
        self.n = 0

        def factory(**kw):
            self.channel = FakeChannel(**kw)
            return self.channel

        def default_handler(text):
            self.handled.append(text)
            return "fatto"

        plain = handler or default_handler
        self.calls: list[tuple] = []  # (text, ts, cancelled) as the link passes them

        def handler(text, ts, cancelled):
            self.calls.append((text, ts, cancelled))
            return plain(text)

        self.link = whatsapp_link.Link(
            factory,
            handler,
            lambda path: "<trascritto>",
            now=lambda: self.now,
            home=tmp_path,
            threaded=threaded,
            target="self",
        )
        self.link.start()
        self.connect()

    @property
    def bridge_writes(self):
        return self.channel.writes

    @property
    def sent(self):
        return [w["text"] for w in self.bridge_writes if w["type"] == "send"]

    def bridge_says(self, ev):
        self.link.on_event(ev)

    def connect(self):
        self.bridge_says({"type": "status", "status": "connected", "self_ids": [SELF]})

    def disconnect(self):
        self.bridge_says({"type": "status", "status": "disconnected"})

    def event(self, jid=SELF, text="", kind="text", ts=None, message_id=None, **extra):
        self.n += 1
        self.link.on_event(
            {
                "type": "message",
                "jid": jid,
                "kind": kind,
                "text": text,
                "ts": self.now if ts is None else ts,
                "message_id": message_id or f"id{self.n}",
                **extra,
            }
        )

    def flush_backlog(self):
        self.now += 4
        self.link.flush_backlog()


@pytest.fixture
def link_env(tmp_path):
    return Env(tmp_path)


def test_other_chat_ignored(link_env):
    link_env.event(jid="39999@s.whatsapp.net", text="spegni il pc")
    assert link_env.handled == []


def test_own_message_by_id_ignored(link_env):
    link_env.link.send("ciao")
    link_env.bridge_says({"type": "sent", "message_id": "M1"})
    link_env.event(message_id="M1", text="ciao")
    assert link_env.handled == []


def test_robot_prefix_ignored(link_env):
    link_env.event(text="🤖 Promemoria")
    assert link_env.handled == []


def test_command_answered(link_env):
    link_env.event(text="che ore sono")
    assert link_env.handled == ["che ore sono"]
    assert link_env.sent[-1].startswith("🤖")


def test_backlog_not_executed_single_notice(link_env):
    for m in range(3):
        link_env.event(text="blocca il pc", ts=link_env.now - 3600 + m * 60)
    link_env.flush_backlog()
    link_env.flush_backlog()
    assert link_env.handled == []
    assert sum("Ero spento" in s for s in link_env.sent) == 1
    assert link_env.sent[-1].endswith("Ripeti quello che ti serve ancora.")


def test_voice_note_transcribed_and_file_removed(link_env, tmp_path):
    f = tmp_path / "v.ogg"
    f.write_bytes(b"x")
    link_env.event(kind="audio", path=str(f))
    assert link_env.handled == ["<trascritto>"] and not f.exists()


def test_old_voice_note_file_removed_not_run(link_env, tmp_path):
    f = tmp_path / "v.ogg"
    f.write_bytes(b"x")
    link_env.event(kind="audio", path=str(f), ts=link_env.now - 3600)
    assert link_env.handled == [] and not f.exists()


def test_sent_ids_persisted_and_capped(link_env):
    for i in range(250):
        link_env.link.on_event({"type": "sent", "message_id": f"m{i}"})
    ids = json.loads((link_env.home / "whatsapp" / "sent_ids.json").read_text())
    assert len(ids) == 200 and ids[-1] == "m249"


def test_queue_when_disconnected(link_env):
    link_env.disconnect()
    n = len(link_env.bridge_writes)
    assert link_env.link.send("🤖 x") is True and len(link_env.bridge_writes) == n
    link_env.connect()
    assert link_env.bridge_writes[-1]["text"] == "🤖 x"
    assert link_env.bridge_writes[-1]["jid"] == SELF


def test_queue_capped_at_50(link_env):
    link_env.disconnect()
    for i in range(60):
        link_env.link.send(f"🤖 {i}")
    link_env.connect()
    assert len(link_env.sent) == 50 and link_env.sent[0] == "🤖 10"


def test_queue_drops_after_10_minutes(link_env):
    link_env.disconnect()
    link_env.link.send("🤖 old")
    link_env.now += 601
    link_env.link.send("🤖 new")
    link_env.connect()
    assert link_env.sent == ["🤖 new"]


def test_status_qr_and_connected(link_env):
    link_env.disconnect()
    link_env.bridge_says({"type": "qr", "data": "QRDATA"})
    assert link_env.link.status() == {"state": "qr", "qr": "QRDATA"}
    link_env.connect()
    assert link_env.link.status() == {"state": "connected", "qr": None}


def test_bridge_error_sets_error_state(link_env):
    link_env.bridge_says({"type": "error", "message": "Logged out from WhatsApp"})
    assert link_env.link.status()["state"] == "error"


def test_target_number_owner_chat(tmp_path):
    e = Env(tmp_path)
    e.link._target = "+39 333 1234567"
    e.event(jid="393331234567@s.whatsapp.net", text="ciao")
    e.event(jid=SELF, text="no")
    assert e.handled == ["ciao"]
    e.link.send("x")
    assert e.bridge_writes[-1]["jid"] == "393331234567@s.whatsapp.net"


def test_env_passed_to_bridge(link_env):
    assert link_env.channel.kw["extra_env"]["ULTRON_SELF_CHAT"] == "1"


def test_start_registers_notify_and_stops_on_off(monkeypatch, tmp_path):
    monkeypatch.setattr(notify, "_senders", {})
    monkeypatch.setattr(whatsapp_link, "_link", None)
    monkeypatch.setenv("ULTRON_WHATSAPP", "off")
    whatsapp_link.start()
    assert whatsapp_link.link() is None and "whatsapp" not in notify._senders


def test_handler_error_does_not_raise(tmp_path):
    e = Env(tmp_path)

    def boom(*a):
        raise RuntimeError("x")

    e.link._handler = boom
    e.event(text="ciao")
    assert e.link.status()["state"] == "connected"


def test_routes_status_and_qr(tmp_path, monkeypatch, link_env):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from ultron.server import ultron_brain

    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    c = TestClient(app)
    hdr = {"host": "localhost"}
    monkeypatch.setattr(whatsapp_link, "_link", None)
    assert c.get("/v1/whatsapp/status", headers=hdr).json()["state"] == "off"
    assert c.get("/v1/whatsapp/qr", headers=hdr).status_code == 404
    monkeypatch.setattr(whatsapp_link, "_link", link_env.link)
    link_env.disconnect()
    link_env.bridge_says({"type": "qr", "data": "QRDATA"})
    assert c.get("/v1/whatsapp/status", headers=hdr).json() == {
        "state": "qr",
        "has_qr": True,
    }
    r = c.get("/v1/whatsapp/qr", headers=hdr)
    assert r.status_code == 200 and r.content.startswith(b"\x89PNG")
    # off this PC: refused
    assert c.get("/v1/whatsapp/qr", headers={"host": "evil.example"}).status_code == 403


def _wait(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_stop_handled_while_slow_task_runs(tmp_path):
    running, release, seen = threading.Event(), threading.Event(), []

    def handler(text):
        seen.append(text)
        if text == "lento":
            running.set()
            release.wait(5)
        return ""

    e = Env(tmp_path, threaded=True, handler=handler)
    e.event(text="lento")
    assert running.wait(3)
    e.event(text="STOP!")
    assert _wait(lambda: "STOP!" in seen)  # handled although "lento" still runs
    release.set()


def test_yes_never_overtakes_request(tmp_path):
    release, seen = threading.Event(), []

    def handler(text):
        seen.append(text)
        if text == "apri chrome":
            release.wait(5)
        return ""

    e = Env(tmp_path, threaded=True, handler=handler)
    e.event(text="apri chrome")
    e.event(text="sì")
    time.sleep(0.2)
    assert seen == ["apri chrome"]
    release.set()
    assert _wait(lambda: seen == ["apri chrome", "sì"])


def test_voice_keeps_order_in_threaded_mode(tmp_path):
    seen = []
    f = tmp_path / "v.ogg"
    f.write_bytes(b"x")
    e = Env(tmp_path, threaded=True, handler=lambda t: seen.append(t) or "")
    e.event(kind="audio", path=str(f))
    e.event(text="dopo")
    assert _wait(lambda: seen == ["<trascritto>", "dopo"]) and not f.exists()


def test_factory_raises_state_error(tmp_path):
    def boom(**kw):
        raise RuntimeError("no node")

    lk = whatsapp_link.Link(
        boom, lambda *a: "", lambda p: "", home=tmp_path, threaded=False
    )
    lk.start()
    assert lk.status()["state"] == "error"


def test_connect_sets_error_status(tmp_path):
    class Bad(FakeChannel):
        def status(self):
            return "error"

    lk = whatsapp_link.Link(
        Bad, lambda *a: "", lambda p: "", home=tmp_path, threaded=False
    )
    lk.start()
    assert lk.status()["state"] == "error"


def test_start_does_not_block(tmp_path):
    gate = threading.Event()

    class Slow(FakeChannel):
        def connect(self):
            gate.wait(5)

    lk = whatsapp_link.Link(Slow, lambda *a: "", lambda p: "", home=tmp_path)
    t0 = time.time()
    lk.start()
    assert time.time() - t0 < 1 and lk.status()["state"] == "connecting"
    gate.set()


def test_audio_removed_on_non_owner_path(link_env, tmp_path):
    f = tmp_path / "v.ogg"
    f.write_bytes(b"x")
    link_env.event(jid="39999@s.whatsapp.net", kind="audio", path=str(f))
    assert link_env.handled == [] and not f.exists()


def test_audio_removed_when_echo(link_env, tmp_path):
    f = tmp_path / "v.ogg"
    f.write_bytes(b"x")
    link_env.bridge_says({"type": "sent", "message_id": "A1"})
    link_env.event(kind="audio", path=str(f), message_id="A1")
    assert link_env.handled == [] and not f.exists()


def test_benign_bridge_error_not_fatal(link_env):
    link_env.bridge_says({"type": "error", "message": "Vocale troppo grande, ignorato"})
    assert link_env.link.status()["state"] == "connected"


def test_bridge_exit_queues_notifications(link_env):
    link_env.bridge_says({"type": "bridge_exit"})
    assert link_env.link.status()["state"] == "error"
    n = len(link_env.bridge_writes)
    link_env.link.send("🤖 x")
    assert len(link_env.bridge_writes) == n


def test_one_notice_per_reconnect(link_env):
    for _ in range(2):
        link_env.event(text="a", ts=link_env.now - 3600)
        link_env.flush_backlog()
        link_env.event(text="b", ts=link_env.now - 3500)
        link_env.flush_backlog()
    assert sum("Ero spento" in s for s in link_env.sent) == 1
    link_env.connect()  # reconnect
    link_env.event(text="c", ts=link_env.now - 3600)
    link_env.flush_backlog()
    assert sum("Ero spento" in s for s in link_env.sent) == 2


def test_write_not_under_lock(link_env):
    held = []
    orig = link_env.channel.write_command

    def spy(cmd):
        got = link_env.link._lock.acquire(blocking=False)
        held.append(got)
        if got:
            link_env.link._lock.release()
        orig(cmd)

    link_env.channel.write_command = spy
    link_env.link.send("x")
    assert held == [True]


def test_echo_before_sent_event_ignored_by_prefix(link_env):
    link_env.link.send("ciao")
    link_env.event(message_id="UNKNOWN", text=link_env.sent[-1])  # echo first
    link_env.bridge_says({"type": "sent", "message_id": "UNKNOWN"})
    assert link_env.handled == []


@pytest.mark.parametrize(
    "h", [{"x-forwarded-for": "100.64.0.7"}, {"tailscale-user-login": "a@b.c"}]
)
def test_routes_refused_when_relayed(link_env, monkeypatch, h):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from ultron.server import ultron_brain

    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    c = TestClient(app)
    monkeypatch.setattr(whatsapp_link, "_link", link_env.link)
    for path in ("/v1/whatsapp/status", "/v1/whatsapp/qr"):
        assert c.get(path, headers={"host": "localhost", **h}).status_code == 403


class _Seg:
    def __init__(self, t):
        self.text = t


def test_transcribe_with_fake_model(tmp_path, monkeypatch):
    f = tmp_path / "v.ogg"
    f.write_bytes(b"x")

    class M:
        def transcribe(self, path, **kw):
            asked.update(kw, path=path)
            return [_Seg(" ciao "), _Seg(""), _Seg("mondo")], None

    asked: dict = {}
    monkeypatch.setattr(stt_fast, "clip", lambda path: b"\0" * 32000)  # 2 seconds
    monkeypatch.setattr(stt_fast, "shared_model", lambda: M())
    assert whatsapp_link._transcribe(str(f)) == "ciao mondo"
    assert asked["temperature"] == 0.0 and asked["vad_filter"]  # as from the microphone
    assert not f.exists()


def test_transcribe_failure_returns_empty(tmp_path, monkeypatch):
    f = tmp_path / "v.ogg"
    f.write_bytes(b"x")

    def boom():
        raise RuntimeError("no model")

    monkeypatch.setattr(stt_fast, "shared_model", boom)
    assert whatsapp_link._transcribe(str(f)) == "" and not f.exists()


def test_reader_exit_emits_bridge_exit():
    import io

    from ultron.channels.whatsapp_baileys import WhatsAppBaileysChannel

    seen = []
    ch = WhatsAppBaileysChannel(event_hook=seen.append)

    class P:
        stdout = io.StringIO("")

    ch._process = P()
    ch._reader_loop()
    assert {"type": "bridge_exit"} in seen


# -- relink (Task 7) ------------------------------------------------------------------


def _auth(tmp_path):
    auth = tmp_path / "whatsapp" / "auth"
    auth.mkdir(parents=True, exist_ok=True)
    (auth / "creds.json").write_text("{}")
    return auth


class _Counting:
    """Channel factory that keeps every channel it made."""

    def __init__(self):
        self.made: list[FakeChannel] = []

    def __call__(self, **kw):
        ch = FakeChannel(**kw)
        self.made.append(ch)
        return ch


def _relink_env(tmp_path, threaded=False):
    f = _Counting()
    lk = whatsapp_link.Link(
        f, lambda *a: "", lambda p: "", home=tmp_path, threaded=threaded, target="self"
    )
    lk.start()
    assert _wait(lambda: len(f.made) == 1 and f.made[0].connect_calls == 1)
    f.made[0].hook({"type": "status", "status": "connected", "self_ids": [SELF]})
    return lk, f


@pytest.mark.parametrize(
    "ev", [{"type": "qr", "data": "Q"}, {"type": "status", "status": "disconnected"}]
)
def test_relink_does_nothing_when_not_in_error(tmp_path, ev):
    lk, f = _relink_env(tmp_path)
    assert lk.relink() == "connected" and len(f.made) == 1
    f.made[0].hook(ev)
    state = lk.status()["state"]
    assert lk.relink() == state and len(f.made) == 1
    assert not f.made[0].disconnected


def test_relink_after_passing_error_keeps_the_session(tmp_path):
    lk, f = _relink_env(tmp_path)
    auth = _auth(tmp_path)
    f.made[0].hook({"type": "bridge_exit"})
    assert lk.status()["state"] == "error"
    assert lk.relink() == "started"
    assert len(f.made) == 2 and f.made[0].disconnected
    assert (auth / "creds.json").exists()
    assert lk.status()["state"] == "connecting"
    assert f.made[1].connect_calls == 1 and f.made[1].kw["auth_dir"] == str(auth)


def test_relink_after_logout_deletes_only_the_session(tmp_path):
    lk, f = _relink_env(tmp_path)
    auth = _auth(tmp_path)
    (tmp_path / "whatsapp" / "sent_ids.json").write_text("[]")
    f.made[0].hook({"type": "error", "message": "Logged out from WhatsApp"})
    f.made[0].hook({"type": "bridge_exit"})  # follows the logout: reason must stay
    assert lk.relink() == "started"
    assert not auth.exists()
    assert (tmp_path / "whatsapp" / "sent_ids.json").exists()
    # the next error is a passing one: the new session is kept
    auth2 = _auth(tmp_path)
    f.made[1].hook({"type": "bridge_exit"})
    assert lk.relink() == "started" and auth2.exists()


def test_logout_reason_clears_when_connected_again(tmp_path):
    lk, f = _relink_env(tmp_path)
    f.made[0].hook({"type": "error", "message": "Logged out from WhatsApp"})
    f.made[0].hook({"type": "status", "status": "connected", "self_ids": [SELF]})
    auth = _auth(tmp_path)
    f.made[0].hook({"type": "bridge_exit"})
    lk.relink()
    assert auth.exists()


def test_late_events_of_the_old_channel_are_ignored(tmp_path):
    lk, f = _relink_env(tmp_path)
    old = f.made[0]
    old.hook({"type": "bridge_exit"})
    lk.relink()
    old.hook({"type": "bridge_exit"})
    old.hook({"type": "qr", "data": "OLD"})
    old.hook({"type": "status", "status": "connected", "self_ids": [SELF]})
    assert lk.status() == {"state": "connecting", "qr": None}
    f.made[1].hook({"type": "qr", "data": "NEW"})
    assert lk.status() == {"state": "qr", "qr": "NEW"}


def test_two_quick_relinks_start_one_bridge(tmp_path):
    lk, f = _relink_env(tmp_path)
    f.made[0].hook({"type": "bridge_exit"})
    assert lk.relink() == "started"
    assert lk.relink() == "connecting"
    assert len(f.made) == 2


def test_relink_does_not_block_the_request(tmp_path):
    gate = threading.Event()
    lk, f = _relink_env(tmp_path, threaded=True)

    def slow_disconnect():
        gate.wait(5)

    f.made[0].disconnect = slow_disconnect
    f.made[0].hook({"type": "bridge_exit"})
    t0 = time.time()
    assert lk.relink() == "started"
    assert time.time() - t0 < 1
    assert lk.status()["state"] == "connecting" and len(f.made) == 1
    gate.set()
    assert _wait(lambda: len(f.made) == 2)


def test_relink_old_disconnect_failure_still_starts_new(tmp_path):
    lk, f = _relink_env(tmp_path)

    def boom():
        raise RuntimeError("x")

    f.made[0].disconnect = boom
    f.made[0].hook({"type": "bridge_exit"})
    assert lk.relink() == "started" and len(f.made) == 2


def test_relink_new_bridge_failure_ends_in_error(tmp_path):
    lk, f = _relink_env(tmp_path)
    f.made[0].hook({"type": "bridge_exit"})

    def boom(**kw):
        raise RuntimeError("no node")

    lk._factory = boom
    lk.relink()
    assert lk.status()["state"] == "error"


def test_relink_when_never_started_is_off(tmp_path):
    lk = whatsapp_link.Link(
        _Counting(), lambda *a: "", lambda p: "", home=tmp_path, threaded=False
    )
    assert lk.relink() == "off"


def _client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from ultron.server import ultron_brain

    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    return TestClient(app)


def test_relink_route(tmp_path, monkeypatch):
    c = _client()
    hdr = {"host": "localhost"}
    monkeypatch.setattr(whatsapp_link, "_link", None)
    r = c.post("/v1/whatsapp/relink", json={}, headers=hdr)
    assert r.status_code == 409 and "WhatsApp" in r.json()["detail"]
    lk, f = _relink_env(tmp_path)
    monkeypatch.setattr(whatsapp_link, "_link", lk)
    assert c.post("/v1/whatsapp/relink", json={}, headers=hdr).json() == {
        "state": "connected"
    }
    f.made[0].hook({"type": "bridge_exit"})
    assert c.post("/v1/whatsapp/relink", json={}, headers=hdr).json() == {
        "state": "connecting"
    }
    assert len(f.made) == 2
    # off this PC, relayed, or not JSON-less POST from elsewhere
    assert (
        c.post(
            "/v1/whatsapp/relink", json={}, headers={"host": "evil.example"}
        ).status_code
        == 403
    )
    r = c.post(
        "/v1/whatsapp/relink", json={}, headers={**hdr, "x-forwarded-for": "100.64.0.7"}
    )
    assert r.status_code == 403
    assert c.post("/v1/whatsapp/relink", headers=hdr).status_code == 415


# -- QR window: what to show (pure, no tkinter) ------------------------------


def _png(width):
    import struct

    return (
        b"\x89PNG\r\n\x1a\n"
        + struct.pack(">I", 13)
        + b"IHDR"
        + struct.pack(">II", width, width)
    )


def test_png_width_and_zoom():
    from ultron import whatsapp_qr as q

    assert q.png_width(_png(290)) == 290
    assert q.png_width(b"junk") == 0
    assert q.zoom_for(150) == 2 and q.zoom_for(290) == 1
    assert q.zoom_for(700) == 1 and q.zoom_for(0) == 1
    assert q.zoom_for(60) <= 4


def test_decide_connected_closes_with_exit_zero():
    from ultron import whatsapp_qr as q

    v = q.decide({"state": "connected", "has_qr": False}, 5, True)
    assert v.kind == "connected" and "collegato" in v.text.lower()


def test_decide_qr_shows_the_instruction():
    from ultron import whatsapp_qr as q

    v = q.decide({"state": "qr", "has_qr": True}, 5, False)
    assert v.kind == "qr" and v.fetch_qr
    assert "Apri WhatsApp > Dispositivi collegati > Collega un dispositivo" in v.text


def test_decide_error_state_is_a_clear_italian_error():
    from ultron import whatsapp_qr as q

    v = q.decide({"state": "error", "has_qr": False}, 5, False)
    assert v.kind == "error" and v.text and "signore" not in v.text.lower()


def test_decide_waits_then_errors_if_no_qr_in_60s():
    from ultron import whatsapp_qr as q

    assert q.decide({"state": "connecting"}, 10, False).kind == "wait"
    assert q.decide(None, 10, False).kind == "wait"  # server not answering yet
    assert q.decide({"state": "connecting"}, 61, False).kind == "error"
    assert q.decide(None, 61, False).kind == "error"
    # a QR was shown and scanned: connecting is normal for longer
    assert q.decide({"state": "connecting"}, 100, True).kind == "wait"


def test_decide_gives_up_after_5_minutes():
    from ultron import whatsapp_qr as q

    assert q.decide({"state": "qr", "has_qr": True}, 299, True).kind == "qr"
    assert q.decide({"state": "qr", "has_qr": True}, 301, True).kind == "giveup"
    assert q.decide({"state": "connected"}, 301, True).kind == "connected"


class _QrHttp:
    def __init__(self, statuses, post_code=200, detail=""):
        self.statuses = list(statuses)
        self.post_code, self.detail = post_code, detail
        self.calls = []

    def post(self, url, json=None, timeout=None):
        self.calls.append(("POST", url))
        return _R(
            self.post_code,
            {"state": "connecting", "detail": self.detail}
            if self.post_code == 200
            else {"detail": self.detail},
        )

    def get(self, url, timeout=None):
        self.calls.append(("GET", url))
        if url.endswith("/qr"):
            return _R(200, None, _png(290))
        item = self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
        if isinstance(item, BaseException):
            raise item
        return _R(200, item)


class _R:
    def __init__(self, code, data=None, content=b""):
        self.status_code, self._d, self.content = code, data, content

    def json(self):
        return self._d


def test_session_prepares_then_polls_and_fetches_the_png():
    from ultron import whatsapp_qr as q

    t = [0.0]
    http = _QrHttp(
        [
            {"state": "connecting"},
            {"state": "qr", "has_qr": True},
            {"state": "connected"},
        ]
    )
    s = q.Session("http://127.0.0.1:8001", http, now=lambda: t[0])
    assert s.prepare() is None
    assert http.calls[0] == ("POST", "http://127.0.0.1:8001/v1/whatsapp/relink")
    v, png = s.step()
    assert v.kind == "wait" and png is None
    t[0] = 2
    v, png = s.step()
    assert v.kind == "qr" and png == _png(290)
    t[0] = 4
    v, png = s.step()
    assert v.kind == "connected"


def test_session_prepare_refused_shows_the_server_detail():
    from ultron import whatsapp_qr as q

    s = q.Session(
        "http://x",
        _QrHttp([{}], post_code=409, detail="WhatsApp è spento."),
        now=lambda: 0,
    )
    v = s.prepare()
    assert v.kind == "error" and "spento" in v.text


def test_session_server_unreachable_is_wait_then_error():
    import httpx

    from ultron import whatsapp_qr as q

    t = [0.0]
    s = q.Session("http://x", _QrHttp([httpx.ConnectError("x")]), now=lambda: t[0])
    assert s.step()[0].kind == "wait"
    t[0] = 70
    assert s.step()[0].kind == "error"


def test_qr_main_exit_code_only_zero_when_connected(monkeypatch):
    from ultron import whatsapp_qr as q

    monkeypatch.setattr(q, "_run_window", lambda session: "connected")
    assert q.main(["--port", "8001"]) == 0
    monkeypatch.setattr(q, "_run_window", lambda session: "error")
    assert q.main(["--port", "8001"]) == 1
    assert q.main(["--port", "abc"]) == 1


# -- final fix wave --------------------------------------------------------------------


@pytest.mark.parametrize(
    "message", ["Send failed: Connection Closed", "Unhandled: Connection Failure"]
)
def test_connection_error_is_not_fatal(link_env, message):
    """The bridge reconnects by itself: only a logout or its end is an error."""
    link_env.bridge_says({"type": "error", "message": message})
    assert link_env.link.status()["state"] == "connected"
    link_env.disconnect()
    link_env.bridge_says({"type": "error", "message": message})
    assert (
        link_env.link.status()["state"] == "connecting"
    )  # true for as long as it takes
    link_env.link.send("🤖 dopo")
    link_env.connect()
    assert link_env.sent[-1] == "🤖 dopo"


def test_a_closed_connection_forgets_its_qr(link_env):
    link_env.disconnect()
    link_env.bridge_says({"type": "qr", "data": "OLD"})
    link_env.disconnect()
    assert link_env.link.status() == {"state": "connecting", "qr": None}


def test_installing_state(link_env):
    link_env.disconnect()
    link_env.bridge_says({"type": "status", "status": "installing"})
    assert link_env.link.status()["state"] == "installing"
    assert link_env.link.relink() == "installing"  # nothing to restart
    link_env.bridge_says({"type": "status", "status": "connecting"})
    assert link_env.link.status()["state"] == "connecting"


def test_failed_install_ends_in_error(tmp_path):
    class Bad(FakeChannel):
        def connect(self):
            self.hook({"type": "status", "status": "installing"})
            self.status_value = "error"

    lk = whatsapp_link.Link(
        Bad, lambda *a: "", lambda p: "", home=tmp_path, threaded=False
    )
    lk.start()
    assert lk.status()["state"] == "error"


def test_stop_drops_what_was_queued_before_it(tmp_path):
    running, release, seen = threading.Event(), threading.Event(), []

    def handler(text):
        seen.append(text)
        if text == "lento":
            running.set()
            release.wait(5)
        return ""

    e = Env(tmp_path, threaded=True, handler=handler)
    e.event(text="lento")
    assert running.wait(3)
    e.event(text="apri chrome")
    e.event(text="sì")
    e.event(text="STOP")
    assert _wait(lambda: "STOP" in seen)
    assert e.calls[0][2]() is True  # the running task can see it was stopped
    e.event(text="che ore sono")
    release.set()
    assert _wait(lambda: "che ore sono" in seen)
    assert seen == ["lento", "STOP", "che ore sono"]
    assert e.calls[-1][2]() is False


def test_spoken_stop_drops_only_what_came_before(tmp_path):
    release, listen, seen = threading.Event(), threading.Event(), []
    f = tmp_path / "v.ogg"
    f.write_bytes(b"x")

    def handler(text):
        seen.append(text)
        if text == "lento":
            release.wait(5)
        return ""

    e = Env(tmp_path, threaded=True, handler=handler)
    e.link._transcribe = lambda path: listen.wait(5) and "Fermati."
    e.event(text="lento")
    assert _wait(lambda: seen == ["lento"])
    e.event(text="prima")
    e.event(kind="audio", path=str(f))
    e.event(text="dopo")  # written before the voice note was understood
    listen.set()
    assert _wait(lambda: "Fermati." in seen)
    release.set()
    assert _wait(lambda: "dopo" in seen)
    assert "prima" not in seen


def test_handler_gets_the_time_the_message_was_written(link_env, tmp_path):
    f = tmp_path / "v.ogg"
    f.write_bytes(b"x")
    link_env.event(text="ciao", ts=link_env.now - 40)
    link_env.event(kind="audio", path=str(f), ts=link_env.now - 90)
    assert [c[1] for c in link_env.calls] == [link_env.now - 40, link_env.now - 90]


@pytest.mark.parametrize("jid", [SELF, "39999@s.whatsapp.net"])
def test_voice_note_folder_is_removed(link_env, tmp_path, jid):
    folder = tmp_path / "ultron-wa-abc"
    folder.mkdir()
    (folder / "v.ogg").write_bytes(b"x")
    link_env.event(jid=jid, kind="audio", path=str(folder / "v.ogg"))
    assert not folder.exists() and tmp_path.exists()


def test_the_whole_qr_fits_on_a_laptop(monkeypatch, link_env):
    """A real code has 239 characters. On a 1080 px screen at 125% a window of 730 px
    ended under the taskbar, with a piece of the code."""
    from ultron import whatsapp_qr as q

    link = SimpleNamespace(status=lambda: {"state": "qr", "qr": "2@" + "Ab3/+=,x" * 30})
    monkeypatch.setattr(whatsapp_link, "link", lambda: link)
    png = _client().get("/v1/whatsapp/qr", headers={"host": "localhost"}).content
    width = q.png_width(png)
    assert 250 <= width * q.zoom_for(width) <= 420


def test_qr_route_without_qrcode_names_the_command(monkeypatch, link_env):
    import sys

    monkeypatch.setitem(sys.modules, "qrcode", None)  # import raises ImportError
    monkeypatch.setattr(whatsapp_link, "_link", link_env.link)
    link_env.disconnect()
    link_env.bridge_says({"type": "qr", "data": "QRDATA"})
    r = _client().get("/v1/whatsapp/qr", headers={"host": "localhost"})
    assert r.status_code == 503
    assert "uv sync" in r.json()["detail"]
    assert "Internal" not in r.json()["detail"]


def test_decide_installing_waits_without_the_60s_error():
    from ultron import whatsapp_qr as q

    v = q.decide({"state": "installing", "has_qr": False}, 100, False)
    assert v.kind == "wait" and "un minuto o due" in v.text
    assert q.decide({"state": "installing"}, 301, False).kind == "wait"


def test_session_counts_time_only_after_the_install():
    from ultron import whatsapp_qr as q

    t = [0.0]
    http = _QrHttp([{"state": "installing"}, {"state": "connecting"}])
    s = q.Session("http://x", http, now=lambda: t[0])
    t[0] = 200
    assert s.step()[0].kind == "wait"
    t[0] = 230  # connecting for 30 s
    assert s.step()[0].kind == "wait"
    t[0] = 262
    assert s.step()[0].kind == "error"


def test_session_install_that_never_ends_gives_up():
    from ultron import whatsapp_qr as q

    t = [0.0]
    s = q.Session("http://x", _QrHttp([{"state": "installing"}]), now=lambda: t[0])
    t[0] = q.INSTALL_MAX_S - 1
    assert s.step()[0].kind == "wait"
    t[0] = q.INSTALL_MAX_S
    assert s.step()[0].kind == "giveup"


def test_session_without_an_image_names_the_command():
    from ultron import whatsapp_qr as q

    class NoImage(_QrHttp):
        def get(self, url, timeout=None):
            if url.endswith("/qr"):
                return _R(503, {"detail": "x"})
            return super().get(url, timeout)

    s = q.Session("http://x", NoImage([{"state": "qr", "has_qr": True}]), now=lambda: 0)
    for _ in range(q.QR_TRIES - 1):
        view, png = s.step()
        assert view.kind == "wait" and png is None and "Scansiona" not in view.text
    view, _ = s.step()
    assert view.kind == "error" and q.SYNC_COMMAND in view.text


def test_session_one_missed_image_is_no_error():
    from ultron import whatsapp_qr as q

    class Flaky(_QrHttp):
        n = 0

        def get(self, url, timeout=None):
            if url.endswith("/qr"):
                self.n += 1
                if self.n % 2 == 0:
                    raise RuntimeError("timeout")
            return super().get(url, timeout)

    s = q.Session("http://x", Flaky([{"state": "qr", "has_qr": True}]), now=lambda: 0)
    for _ in range(12):
        assert s.step()[0].kind == "qr"  # the last code stays on screen


def test_sync_command_matches_the_guide():
    from pathlib import Path

    from ultron import whatsapp_qr as q

    guide = Path(__file__).parents[1] / "docs" / "user-guide" / "whatsapp-it.md"
    assert q.SYNC_COMMAND in guide.read_text(encoding="utf-8")
