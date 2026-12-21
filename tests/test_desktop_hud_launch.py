"""Tests that ensure_services launches the HUD via python -m ultron.cli (#46)."""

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
