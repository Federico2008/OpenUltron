"""How ensure_services brings up the HUD: built and served, or through Vite (#46)."""

from __future__ import annotations

import pytest

ultron_desktop = pytest.importorskip("ultron.ultron_desktop")


def _services(tmp_path, monkeypatch, up: bool) -> list[tuple[list[str], dict]]:
    """What ensure_services starts; *up*: is the server already running?"""
    calls: list[tuple[list[str], dict]] = []
    monkeypatch.setattr(ultron_desktop, "HOME_DIR", tmp_path)
    monkeypatch.setattr(ultron_desktop, "ROOT", tmp_path)
    monkeypatch.setattr(ultron_desktop, "_CHILDREN", [])
    monkeypatch.setattr(ultron_desktop, "_api_port", lambda: 8123)
    monkeypatch.setattr(ultron_desktop, "_pick_port", lambda *_a, **_k: 5273)
    monkeypatch.setattr(ultron_desktop, "_is_hud", lambda _port: False)
    answers = iter([up])
    monkeypatch.setattr(ultron_desktop, "_port_open", lambda _p: next(answers, True))
    monkeypatch.setattr(
        ultron_desktop.subprocess,
        "Popen",
        lambda cmd, **kw: calls.append((list(cmd), kw)),
    )
    for name in ("API", "HUD", "HUD_PORT"):  # put back after the test
        monkeypatch.setattr(ultron_desktop, name, getattr(ultron_desktop, name))
    ultron_desktop.ensure_services()
    return calls


def test_the_server_is_all_that_starts(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("ULTRON_HUD_DEV", raising=False)
    monkeypatch.setattr(ultron_desktop, "_start_hud", lambda port, out: None)
    ((cmd, _),) = _services(tmp_path, monkeypatch, up=False)
    python = str(tmp_path / ".venv" / "Scripts" / "python.exe")
    assert cmd == [python, "-m", "ultron.cli", "serve", "--port", "8123"]


def test_live_reload_goes_through_vite(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ULTRON_HUD_DEV", "1")
    ((cmd, kw),) = _services(tmp_path, monkeypatch, up=True)
    assert cmd[1].endswith("vite.js") and cmd[cmd.index("--port") + 1] == "5273"
    assert kw["env"]["ULTRON_API"] == "http://127.0.0.1:8123"
    assert kw["env"]["VITE_API_URL"] == ""


class _Reply:
    def __init__(self, status: int) -> None:
        self.status_code, self.is_success = status, status < 400


@pytest.fixture
def start(monkeypatch: pytest.MonkeyPatch):
    """Runs _start_hud; returns (requests sent, development servers started)."""

    def run(built: bool, replies: list, up: bool = False) -> tuple[list, list]:
        posts, dev = [], []

        def post(url, params=None):
            posts.append((url, params))
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        monkeypatch.setattr(ultron_desktop, "HUD_PORT", 5173)
        monkeypatch.setattr(ultron_desktop.desktop_hud, "build", lambda out: built)
        monkeypatch.setattr(ultron_desktop, "_is_hud", lambda port: up)
        monkeypatch.setattr(ultron_desktop._http, "post", post)
        monkeypatch.setattr(ultron_desktop, "_port_open", lambda port: True)
        monkeypatch.setattr(ultron_desktop.time, "sleep", lambda s: None)
        monkeypatch.setattr(
            ultron_desktop, "_start_dev_hud", lambda port, out: dev.append(port)
        )
        ultron_desktop._start_hud(8123, None)
        return posts, dev

    return run


def test_built_hud_is_served_by_the_server(start) -> None:
    down = ultron_desktop.httpx.ConnectError("still starting")
    posts, dev = start(True, [down, down, _Reply(200)])
    assert posts == [("http://127.0.0.1:8123/v1/ultron/hud", {"port": 5173})] * 3
    assert dev == []


def test_hud_already_open_is_left_alone(start) -> None:
    assert start(True, [], up=True) == ([], [])


def test_vite_is_the_fallback(start) -> None:
    assert start(False, []) == ([], [8123])  # it could not be built
    assert start(True, [_Reply(404)])[1] == [8123]  # a server from before the update
