"""Tests for ultron.startup_check (entry point of the startup checklist). No windows."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

from ultron import startup_check
from ultron.startup_checks import CheckResult


@pytest.fixture
def log_file(tmp_path, monkeypatch):
    path = tmp_path / "logs" / "startup.log"
    monkeypatch.setattr(startup_check, "LOG", path)
    startup_check._setup_logging(path)
    yield path
    logging.shutdown()
    logging.getLogger().handlers.clear()


def test_import_error_shows_fatal_window(monkeypatch, log_file):
    shown = []
    monkeypatch.setattr(startup_check, "_fatal_window", shown.append)
    monkeypatch.setitem(sys.modules, "ultron.startup_checks", None)
    assert startup_check.main([]) == 1
    assert shown and "ImportError" in shown[0]
    for h in logging.getLogger().handlers:
        h.flush()
    assert log_file.read_text(encoding="utf-8").count("Avvio fallito") >= 1


def test_error_report_has_failures_but_no_secrets():
    rep = startup_check.error_report(
        [
            CheckResult("keys", "File delle chiavi", "ok"),
            CheckResult(
                "provider",
                "Chiave OpenRouter valida",
                "fail",
                why="chiave sbagliata o revocata",
                detail="HTTP 401",
            ),
        ],
        env={},
    )
    assert "Chiave OpenRouter valida" in rep
    assert "chiave sbagliata o revocata" in rep
    assert "HTTP 401" in rep
    assert "File delle chiavi" not in rep
    assert sys.version.split()[0] in rep


def test_error_report_scrubs_secret_values():
    env = {
        "OPENROUTER_API_KEY": "sk-or-abcdef123456",
        "BOT_TOKEN": "tok-987654",
        "X_SECRET": "short",
        "OTHER": "sk-or-abcdef123456xx",
    }
    rep = startup_check.error_report(
        [
            CheckResult(
                "provider",
                "P",
                "fail",
                detail="Bearer sk-or-abcdef123456 tok-987654 short",
            )
        ],
        env=env,
    )
    assert "sk-or-abcdef123456" not in rep
    assert "tok-987654" not in rep
    assert "***" in rep
    assert "short" in rep  # too short to be scrubbed (len < 6)


def test_build_env_merges_keys_and_mic():
    env = startup_check.build_env(
        {"PATH": "p", "A": "old"}, {"A": "new"}, {"mic": "USB Mic"}
    )
    assert env["A"] == "new" and env["PATH"] == "p" and env["ULTRON_MIC"] == "USB Mic"
    assert "ULTRON_MIC" not in startup_check.build_env({}, {}, {})


def test_row_text_symbols():
    assert startup_check.row_text(CheckResult("a", "Titolo", "ok"))[0] == "✔"
    assert startup_check.row_text(CheckResult("a", "Titolo", "fail"))[0] == "✖"
    assert startup_check.row_text(CheckResult("a", "Titolo", "warn"))[0] == "!"
    assert startup_check.row_text(CheckResult("a", "Titolo", "pending"))[0] == "·"
    sym, text, color = startup_check.row_text(CheckResult("a", "Server", "running"), 12)
    assert sym == "…" and text == "Server (12 s)"
    assert startup_check.row_text(CheckResult("a", "T", "ok"))[2] != color


def test_find_pythonw(tmp_path):
    exe = tmp_path / "python.exe"
    exe.write_text("")
    assert startup_check.find_pythonw(str(exe)) == str(exe)
    (tmp_path / "pythonw.exe").write_text("")
    assert startup_check.find_pythonw(str(exe)) == str(tmp_path / "pythonw.exe")


def test_launch_ultron_command(monkeypatch):
    calls = []
    monkeypatch.setattr(startup_check, "find_pythonw", lambda e: "PYW")
    startup_check.launch_ultron(["--open"], popen=lambda *a, **k: calls.append((a, k)))
    assert calls[0][0][0] == ["PYW", "-m", "ultron.ultron_desktop", "--open"]
    import subprocess

    assert calls[0][1]["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _fake_sc(results):
    class FakeSC:
        def run_checks(self, ctx, on_update):
            for r in results:
                on_update(r)
            return list(results)

        def wait_service(self, key, title, probe, timeout_s, on_update, log_tail, **kw):
            ok = probe()
            r = CheckResult(key, title, "ok" if ok else "fail")
            on_update(r)
            return r

        @staticmethod
        def tail(path, lines=15):
            return ""

    return FakeSC()


def test_sequence_stops_on_python_failure():
    launched = []
    results = startup_check.run_sequence(
        _fake_sc([CheckResult("python", "Python e dipendenze", "fail")]),
        None,
        lambda r: None,
        launch=lambda: launched.append(1),
        server_up=lambda: False,
        hud_up=lambda: False,
        log_tail=lambda: "",
    )
    assert not launched
    assert [r.key for r in results] == ["python"]


def test_sequence_launches_only_if_server_down():
    launched = []
    ok = [CheckResult("python", "Python e dipendenze", "ok")]
    # first run: always launch (ultron_desktop opens the HUD of a running copy)
    # retry ("Riprova"): launch only when no server answers
    for first_run, up, expected in (
        (True, False, True),
        (True, True, True),
        (False, False, True),
        (False, True, False),
    ):
        launched.clear()
        results = startup_check.run_sequence(
            _fake_sc(ok),
            None,
            lambda r: None,
            launch=lambda: launched.append(1),
            server_up=lambda up=up: up,
            hud_up=lambda: True,
            log_tail=lambda: "",
            first_run=first_run,
        )
        assert bool(launched) is expected
        assert [r.key for r in results] == ["python", "server", "hud"]


def test_sequence_skips_hud_when_server_fails():
    updates = []
    results = startup_check.run_sequence(
        _fake_sc([CheckResult("python", "P", "ok")]),
        None,
        updates.append,
        launch=lambda: None,
        server_up=lambda: False,
        hud_up=lambda: True,
        log_tail=lambda: "",
    )
    assert results[-1].key == "hud" and results[-1].status == "pending"


def test_probes_use_port_ranges():
    seen = []

    class D:
        @staticmethod
        def _is_ultron(p):
            seen.append(p)
            return p == 8003

        @staticmethod
        def _is_hud(p):
            seen.append(p)
            return False

    hosts = []

    def tcp(host, port):
        hosts.append(host)
        return True

    assert startup_check.server_probe(D, tcp)() is True
    assert seen == [8000, 8001, 8002, 8003] and set(hosts) == {"127.0.0.1"}
    seen.clear()
    hosts.clear()
    assert startup_check.hud_probe(D, tcp)() is False
    assert seen == list(range(5173, 5183)) and set(hosts) == {"localhost"}


def test_probes_skip_http_on_closed_ports():
    class D:
        @staticmethod
        def _is_ultron(p):
            raise AssertionError("http probe on a closed port")

        _is_hud = _is_ultron

    closed = lambda h, p: False  # noqa: E731
    assert startup_check.server_probe(D, closed)() is False
    assert startup_check.hud_probe(D, closed)() is False


def test_finish_action():
    f = startup_check.finish_action
    assert f("fail", True) == "show"
    assert f("warn", True) == "destroy" and f("ok", True) == "destroy"
    assert f("ok", False) == "close_later"
    assert f("warn", False) == "keep" and f("fail", False) == "keep"


def test_post_repair_row_open_keys_never_green():
    orig = CheckResult("keys", "K", "fail", fix="open_keys")
    res = CheckResult("keys", "K", "ok", why="x")
    assert startup_check.post_repair_row(orig, res).status == "fail"
    orig_w = CheckResult("provider", "P", "warn", fix="open_keys")
    assert startup_check.post_repair_row(orig_w, res).status == "warn"
    pull = CheckResult("ollama", "O", "warn", fix="pull_model")
    assert startup_check.post_repair_row(pull, res).status == "ok"


def test_importing_startup_check_does_not_configure_logging():
    # logging is set up lazily in main(), so importing never writes the real log
    import inspect

    src = inspect.getsource(startup_check)
    assert "\n_setup_logging(LOG)\n" not in src.split("def main")[0]


def test_cmd_file_checks_venv_and_launches_checklist():
    text = (Path(__file__).parents[1] / "Start Ultron.cmd").read_text(encoding="ascii")
    assert "ultron.startup_check --open" in text
    assert "Avvio di Ultron" in text
    assert (
        "uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser"
        in text
    )
    assert "pythonw.exe" in text and "if not exist" in text


def test_error_report_scrubs_values_from_keys_file(tmp_path):
    keys = tmp_path / "cloud-keys.env"
    keys.write_text("OPENROUTER_API_KEY=sk-or-fromfile-99\n", encoding="utf-8")
    from ultron.startup_checks import read_keys

    env = startup_check.build_env({}, read_keys(keys), {})
    rep = startup_check.error_report(
        [CheckResult("provider", "P", "fail", detail="url?key=sk-or-fromfile-99")],
        env=env,
    )
    assert "sk-or-fromfile-99" not in rep and "***" in rep
    plain = startup_check.read_keys_plain(keys)
    assert plain["OPENROUTER_API_KEY"] == "sk-or-fromfile-99"
    assert startup_check.read_keys_plain(tmp_path / "missing.env") == {}


def test_pick_service_log(tmp_path):
    assert startup_check.pick_service_log(tmp_path) == tmp_path / "server.log"
    (tmp_path / "desktop-services.log").write_text("x")
    assert startup_check.pick_service_log(tmp_path) == tmp_path / "desktop-services.log"


def test_should_withdraw():
    assert startup_check.should_withdraw(True, False) is True
    assert startup_check.should_withdraw(True, True) is False
    assert startup_check.should_withdraw(False, False) is False


def test_cmd_checks_importability():
    text = (Path(__file__).parents[1] / "Start Ultron.cmd").read_text(encoding="ascii")
    assert "import ultron.startup_check" in text
    assert "startup-import-error.log" in text
    assert "%USERPROFILE%" not in text.split("MessageBox]::Show('Ultron non puo")[1]
    assert "if errorlevel 1" in text
