"""The Node.js process that talks to WhatsApp: start, install, pipe and events."""

from __future__ import annotations

import queue
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from ultron.channels import whatsapp_baileys
from ultron.channels.whatsapp_baileys import WhatsAppBaileysChannel


def _connect(channel: WhatsAppBaileysChannel) -> dict:
    fake = MagicMock()
    fake.stdout = iter(())
    fake.stderr = iter(())
    with (
        patch.object(
            WhatsAppBaileysChannel, "_ensure_bridge", return_value=Path("bridge.js")
        ),
        patch(
            "ultron.channels.whatsapp_baileys.subprocess.Popen", return_value=fake
        ) as popen,
        patch("ultron.channels.whatsapp_baileys.threading.Thread"),
    ):
        channel.connect()
    return popen.call_args.kwargs


def test_extra_env_is_merged_into_popen_env():
    kwargs = _connect(
        WhatsAppBaileysChannel(print, extra_env={"ULTRON_SELF_CHAT": "1"})
    )
    assert kwargs["env"]["ULTRON_SELF_CHAT"] == "1"
    assert "PATH" in kwargs["env"]


def test_node_runs_the_bridge_with_its_auth_dir():
    fake = MagicMock(stdout=iter(()))
    ch = WhatsAppBaileysChannel(print, auth_dir="/tmp/auth")
    with (
        patch.object(ch, "_ensure_bridge", return_value=Path("bridge.js")),
        patch("subprocess.Popen", return_value=fake) as popen,
    ):
        ch.connect()
    cmd = popen.call_args.args[0]
    assert cmd[0] == "node" and cmd[-3:] == ["bridge.js", "--auth-dir", "/tmp/auth"]


def test_without_node_the_state_is_error():
    ch = WhatsAppBaileysChannel(print)
    with patch("shutil.which", return_value=None):
        with pytest.raises(RuntimeError, match="Node.js is required"):
            ch._ensure_bridge()
        ch.connect()
    assert ch.status() == "error"


def test_disconnect_ends_the_process():
    ch = WhatsAppBaileysChannel(print)
    proc = ch._process = MagicMock()
    ch._status = "connected"
    ch.disconnect()
    assert proc.stdin.write.call_args.args[0] == '{"type":"disconnect"}\n'
    proc.terminate.assert_called_once()
    assert ch.status() == "disconnected" and ch._process is None
    ch.disconnect()  # twice does nothing


def test_events_reach_the_hook_and_set_the_state():
    seen: list[dict] = []
    ch = WhatsAppBaileysChannel(seen.append)
    for event in (
        {"type": "status", "status": "connected"},
        {"type": "message", "text": "ciao"},
        {"type": "made-up"},
    ):
        ch._handle_bridge_event(event)
    assert ch.status() == "connected" and len(seen) == 3
    ch._handle_bridge_event({"type": "status", "status": "disconnected"})
    assert ch.status() == "disconnected"


def test_a_failing_hook_never_stops_the_reader():
    def hook(event):
        raise ValueError

    ch = WhatsAppBaileysChannel(hook)
    ch._process = MagicMock(stdout=iter(["", "not json", '{"type":"qr"}']))
    ch._reader_loop()
    assert ch.status() == "error"  # the bridge ended on its own


def test_npm_is_npm_cmd_on_windows(tmp_path):
    with (
        patch("shutil.which", side_effect=lambda name: f"C:/node/{name}"),
        patch("ultron.channels.whatsapp_baileys.os") as fake_os,
        patch("subprocess.run") as run,
    ):
        fake_os.name = "nt"
        WhatsAppBaileysChannel._npm_install(tmp_path)
    assert run.call_args.args[0][0] == "C:/node/npm.cmd"


# -- UTF-8 on the pipe (on Windows the default is cp1252) ------------------------


BRIDGE = r"""
import json, sys
out, inp = sys.stdout.buffer, sys.stdin.buffer
def say(obj):
    out.write(json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n")
    out.flush()
for text in ("SÌ", "🤖 ciao", "⏰ bere", "👍 ☁️ ⏳ ⚠️"):
    say({"type": "message", "text": text})
out.write(b'{"type": "message", "text": "rotto \xff"}\n')
out.flush()
for line in inp:
    cmd = json.loads(line.decode("utf-8"))
    if cmd["type"] == "disconnect":
        break
    say({"type": "message", "text": cmd["text"]})
"""


def test_utf8_survives_a_non_utf8_default_encoding(tmp_path, monkeypatch):
    script = tmp_path / "bridge.py"
    script.write_text(BRIDGE, encoding="utf-8")
    real = subprocess.Popen

    def popen(cmd, **kw):  # like Windows: without an encoding, text is cp1252
        kw.setdefault("encoding", "cp1252")
        args = cmd[cmd.index(str(script)) :]  # without Node's own flags
        return real([sys.executable, *args], **kw)

    monkeypatch.setattr("ultron.channels.whatsapp_baileys.subprocess.Popen", popen)
    got: queue.Queue[dict] = queue.Queue()
    ch = WhatsAppBaileysChannel(event_hook=got.put)
    monkeypatch.setattr(ch, "_ensure_bridge", lambda: script)
    ch.connect()
    try:
        texts = [got.get(timeout=20).get("text") for _ in range(5)]
        assert texts == [
            "SÌ",
            "🤖 ciao",
            "⏰ bere",
            "👍 ☁️ ⏳ ⚠️",
            "rotto \ufffd",
        ]
        ch.write_command({"type": "send", "text": "🤖 perché? ☁️"})
        assert got.get(timeout=20) == {"type": "message", "text": "🤖 perché? ☁️"}
    finally:
        ch.disconnect()


def test_popen_asks_for_utf8():
    kwargs = _connect(WhatsAppBaileysChannel(print))
    assert (kwargs["encoding"], kwargs["errors"]) == ("utf-8", "replace")


def test_bridge_error_does_not_mark_a_linked_channel_as_broken():
    """With a hook, only the Link decides what an error means (it reconnects alone)."""
    seen: list[dict] = []
    ch = WhatsAppBaileysChannel(event_hook=seen.append)
    ch._handle_bridge_event({"type": "error", "message": "Connection Closed"})
    assert ch.status() != "error" and len(seen) == 1


# -- npm install -------------------------------------------------------------------


@pytest.fixture
def bridge(tmp_path, monkeypatch):
    """A bundled bridge with a lock file, an empty runtime dir and a fake npm."""
    src, runtime = tmp_path / "src", tmp_path / "run"
    (src / "dist").mkdir(parents=True)
    (src / "dist" / "bridge.js").write_text("//")
    (src / "package.json").write_text('{"name": "b"}')
    (src / "package-lock.json").write_text('{"lockfileVersion": 3}')
    monkeypatch.setattr(whatsapp_baileys, "_BRIDGE_SRC", src)
    monkeypatch.setattr("shutil.which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)

    class B:
        calls: list = []
        events: list = []
        fail = False

        def ensure(self):
            ch = WhatsAppBaileysChannel(event_hook=self.events.append)
            ch._runtime_dir = runtime
            return ch._ensure_bridge()

    b = B()
    b.calls, b.events, b.src, b.runtime = [], [], src, runtime

    def run(cmd, **kw):
        b.calls.append((cmd, kw))
        (runtime / "node_modules").mkdir(exist_ok=True)
        if b.fail:  # interrupted: a half-made node_modules stays behind
            raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(subprocess, "run", run)
    return b


def test_npm_ci_with_the_bundled_lock_file_once(bridge):
    assert bridge.ensure() == bridge.runtime / "dist" / "bridge.js"
    cmd, kw = bridge.calls[0]
    assert cmd[1:] == ["ci", "--omit=dev"] and kw["cwd"] == str(bridge.runtime)
    assert kw["creationflags"] == 0x08000000  # no console window on Windows
    assert (bridge.runtime / "package-lock.json").read_bytes() == (
        bridge.src / "package-lock.json"
    ).read_bytes()
    bridge.ensure()
    assert len(bridge.calls) == 1


def test_interrupted_install_is_done_again(bridge):
    bridge.fail = True
    with pytest.raises(RuntimeError):
        bridge.ensure()
    assert (bridge.runtime / "node_modules").exists()
    bridge.fail = False
    bridge.ensure()
    bridge.ensure()
    assert len(bridge.calls) == 2


def test_node_modules_without_marker_is_installed_once(bridge):
    (bridge.runtime / "node_modules").mkdir(parents=True)
    bridge.ensure()
    bridge.ensure()
    assert len(bridge.calls) == 1


@pytest.mark.parametrize("name", ["package.json", "package-lock.json"])
def test_changed_package_files_install_again(bridge, name):
    bridge.ensure()
    (bridge.src / name).write_text('{"changed": 1}')
    bridge.ensure()
    assert len(bridge.calls) == 2
    assert (bridge.runtime / name).read_text() == '{"changed": 1}'


def test_deleted_node_modules_is_installed_again(bridge):
    bridge.ensure()
    (bridge.runtime / "node_modules").rmdir()
    bridge.ensure()
    assert len(bridge.calls) == 2


def test_npm_install_without_a_lock_file(bridge):
    (bridge.src / "package-lock.json").unlink()
    bridge.runtime.mkdir()
    (bridge.runtime / "package-lock.json").write_text("{}")  # made by an old install
    bridge.ensure()
    bridge.ensure()
    assert [c[0][1:] for c in bridge.calls] == [["install", "--omit=dev"]]


def test_installing_state_around_npm_only(bridge):
    bridge.ensure()
    assert bridge.events == [
        {"type": "status", "status": "installing"},
        {"type": "status", "status": "connecting"},
    ]
    bridge.ensure()
    assert len(bridge.events) == 2


def test_the_program_is_copied_only_when_it_changed(bridge):
    bridge.ensure()
    copy = bridge.runtime / "dist" / "bridge.js"
    first = copy.stat().st_mtime_ns, copy.stat().st_ino
    bridge.ensure()
    assert (copy.stat().st_mtime_ns, copy.stat().st_ino) == first
    (bridge.src / "dist" / "bridge.js").write_text("// new")
    (bridge.runtime / "dist" / "old.js").write_text("//")
    bridge.ensure()
    assert copy.read_text() == "// new"
    assert not (bridge.runtime / "dist" / "old.js").exists()
