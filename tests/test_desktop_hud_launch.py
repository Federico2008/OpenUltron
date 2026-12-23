"""How ensure_services brings up the HUD: built and served, or through Vite (#46)."""

from __future__ import annotations

from pathlib import Path

import pytest

ultron_desktop = pytest.importorskip("ultron.ultron_desktop")


def test_ensure_services_starts_hud_with_python_module_not_ultron_exe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    class _FakeProc:
        pass

    def fake_popen(cmd, **_kwargs):
        calls.append(list(cmd))
        return _FakeProc()

    monkeypatch.setattr(ultron_desktop, "HOME_DIR", tmp_path)
    monkeypatch.setattr(ultron_desktop, "ROOT", tmp_path)
    monkeypatch.setattr(ultron_desktop, "_CHILDREN", [])
    monkeypatch.setattr(ultron_desktop, "_uses_local_omniroute", lambda: False)
    monkeypatch.setattr(ultron_desktop, "_api_port", lambda: 8123)
    monkeypatch.setattr(ultron_desktop, "_pick_port", lambda *_a, **_k: 5273)
    monkeypatch.setattr(ultron_desktop, "_is_hud", lambda _port: False)
    monkeypatch.setattr(ultron_desktop, "_port_open", lambda _port: True)
    monkeypatch.setattr(ultron_desktop.subprocess, "Popen", fake_popen)

    monkeypatch.setenv("ULTRON_HUD_DEV", "1")
    ultron_desktop.ensure_services()

    assert len(calls) == 1
    cmd = calls[0]
    expected_py = str(tmp_path / ".venv" / "Scripts" / "python.exe")
    assert cmd[:4] == [expected_py, "-m", "ultron.cli", "gui"]
    assert cmd[4:] == [
        "--no-browser",
        "--no-server",
        "--api-port",
        "8123",
        "--frontend-port",
        "5273",
    ]
    assert not any("ultron.exe" in part.lower() for part in cmd)


class _Reply:
    def __init__(self, status: int) -> None:
        self.status_code, self.is_success = status, status < 400


@pytest.fixture
def start(monkeypatch: pytest.MonkeyPatch):
    """Runs _start_hud; returns (requests sent, development servers started)."""

    def run(built: bool, replies: list, up: bool = False) -> tuple[list, list]:
        posts, dev = [], []

        def post(url, params=None, timeout=None):
            posts.append((url, params))
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        monkeypatch.setattr(ultron_desktop, "HUD_PORT", 5173)
        monkeypatch.setattr(ultron_desktop.desktop_hud, "build", lambda out: built)
        monkeypatch.setattr(ultron_desktop, "_is_hud", lambda port: up)
        monkeypatch.setattr(ultron_desktop.httpx, "post", post)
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
