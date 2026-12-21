from __future__ import annotations

import json
import threading
import time

import pytest

from ultron import notify, whatsapp_link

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

    def connect(self):
        self.connect_calls += 1

    def disconnect(self):
        pass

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

        handler = handler or default_handler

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

    def boom(text):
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


def test_channel_event_hook_consumes_messages():
    from ultron.channels.whatsapp_baileys import WhatsAppBaileysChannel

    seen, handled = [], []
    ch = WhatsAppBaileysChannel(event_hook=seen.append)
    ch.on_message(handled.append)
    ch._handle_bridge_event({"type": "message", "jid": "a", "kind": "text"})
    assert len(seen) == 1 and handled == []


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
        boom, lambda t: "", lambda p: "", home=tmp_path, threaded=False
    )
    lk.start()
    assert lk.status()["state"] == "error"


def test_connect_sets_error_status(tmp_path):
    from ultron.channels._stubs import ChannelStatus

    class Bad(FakeChannel):
        def status(self):
            return ChannelStatus.ERROR

    lk = whatsapp_link.Link(
        Bad, lambda t: "", lambda p: "", home=tmp_path, threaded=False
    )
    lk.start()
    assert lk.status()["state"] == "error"


def test_start_does_not_block(tmp_path):
    gate = threading.Event()

    class Slow(FakeChannel):
        def connect(self):
            gate.wait(5)

    lk = whatsapp_link.Link(Slow, lambda t: "", lambda p: "", home=tmp_path)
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
            return [_Seg(" ciao "), _Seg("mondo")], None

    monkeypatch.setattr(whatsapp_link, "_get_model", lambda: M())
    assert whatsapp_link._transcribe(str(f)) == "ciao mondo"
    assert not f.exists()


def test_transcribe_failure_returns_empty(tmp_path, monkeypatch):
    f = tmp_path / "v.ogg"
    f.write_bytes(b"x")

    def boom():
        raise RuntimeError("no model")

    monkeypatch.setattr(whatsapp_link, "_get_model", boom)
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
