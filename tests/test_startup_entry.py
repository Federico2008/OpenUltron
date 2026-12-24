"""Tests for ultron.startup_check (entry point of the startup checklist). No windows."""

from __future__ import annotations

import datetime
import logging
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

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
    shown, launched = [], []
    monkeypatch.setattr(startup_check, "_fatal_window", shown.append)
    monkeypatch.setitem(sys.modules, "ultron.startup_checks", None)
    # On Windows with Ultron closed, main() would start the real app.
    monkeypatch.setattr(startup_check, "launch_ultron", launched.append)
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


def _fake_sc(results, wa_status="ok"):
    """Its checks are their own results: those of `results`, plus the stale copy."""

    class FakeSC:
        BEFORE_LAUNCH = [CheckResult("stale", "Copia", "ok")]
        WHILE_STARTING = list(results)
        PRE_CHECKS = [*results, *BEFORE_LAUNCH]
        check_whatsapp = CheckResult("whatsapp", "WhatsApp", wa_status)

        def run_checks(self, ctx, on_update, extra=(), pre=()):
            for r in (out := [*pre, *extra]):
                on_update(r)
            return out

        @staticmethod
        def overall(results):
            if any(r.status == "fail" for r in results):
                return "fail"
            return "warn" if any(r.status == "warn" for r in results) else "ok"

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
    closed = []
    results = startup_check.run_sequence(
        _fake_sc([CheckResult("python", "Python e dipendenze", "fail")]),
        None,
        lambda r: None,
        launch=lambda: "the app",
        server_up=lambda: False,
        hud_up=lambda: False,
        log_tail=lambda: "",
        stop=closed.append,
    )
    assert closed == ["the app"]  # it cannot work: not left there half alive
    assert [r.key for r in results] == ["stale", "python"]


def test_sequence_checks_beside_an_app_that_main_started():
    order = []
    sc = _fake_sc([CheckResult("python", "P", "ok"), CheckResult("mic", "M", "ok")])
    results = startup_check.run_sequence(
        sc,
        None,
        lambda r: order.append(r.key),
        launch=lambda: order.append("launch"),
        server_up=lambda: True,
        hud_up=lambda: True,
        log_tail=lambda: "",
        app="the app",
    )
    assert "launch" not in order
    assert [r.key for r in results] == [
        "python",
        "mic",
        "stale",
        "server",
        "hud",
        "whatsapp",
    ]


def test_a_slow_check_does_not_hold_the_server_row():
    server_seen = threading.Event()
    sc = _fake_sc([CheckResult("python", "P", "ok"), CheckResult("provider", "K")])
    run = sc.run_checks

    def run_checks(ctx, on_update, extra=(), pre=()):
        if pre and pre[0].key == "provider":  # the internet is slow today
            assert server_seen.wait(5)
        return run(ctx, on_update, extra, pre)

    sc.run_checks = run_checks
    results = startup_check.run_sequence(
        sc,
        None,
        lambda r: server_seen.set() if r.key == "server" else None,
        launch=lambda: None,
        server_up=lambda: True,
        hud_up=lambda: True,
        log_tail=lambda: "",
    )
    assert [r.key for r in results][:3] == ["stale", "python", "provider"]


def test_main_starts_ultron_at_once_when_no_copy_is_open(monkeypatch, log_file):
    from ultron import win

    order = []

    class Window:
        def __init__(self, sc, desktop, args, keys, app):
            order.append(app)

        def run(self):
            pass

    monkeypatch.setattr(startup_check, "ChecklistWindow", Window)
    monkeypatch.setattr(startup_check, "launch_ultron", lambda args: args)
    monkeypatch.setattr(win, "ultron_running", lambda: False)
    assert startup_check.main(["--open"]) == 0
    monkeypatch.setattr(win, "ultron_running", lambda: True)
    assert startup_check.main(["--open"]) == 0
    assert order == [["--open"], None]


def test_stop_launched_closes_the_whole_family():
    import subprocess

    import psutil

    child = "import subprocess, sys; subprocess.call([sys.executable, '-c', 'input()'])"
    app = subprocess.Popen([sys.executable, "-c", child], stdin=subprocess.PIPE)
    top = psutil.Process(app.pid)
    end = time.time() + 10
    while not (family := top.children()) and time.time() < end:
        time.sleep(0.02)
    startup_check.stop_launched(app)
    app.wait(5)
    assert family and not psutil.wait_procs(family, 5)[1]
    startup_check.stop_launched(app)  # already gone: nothing happens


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
        assert [r.key for r in results] == [
            "stale",
            "python",
            "server",
            "hud",
            "whatsapp",
        ]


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
    assert [(r.key, r.status) for r in results[-2:]] == [
        ("hud", "pending"),
        ("whatsapp", "pending"),
    ]
    assert updates[-1].key == "whatsapp" and updates[-1].status == "pending"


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

    assert startup_check.server_probe(D, lambda p: True)() is True
    assert seen == [8000, 8001, 8002, 8003]
    seen.clear()
    assert startup_check.hud_probe(D, lambda p: True)() is False
    assert seen == list(range(5173, 5183))


def test_probes_skip_http_on_closed_ports():
    class D:
        @staticmethod
        def _is_ultron(p):
            raise AssertionError("http probe on a closed port")

        _is_hud = _is_ultron

    closed = lambda p: False  # noqa: E731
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
    assert "uv sync" in text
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


# -- WhatsApp row and startup summary (Task 7) ----------------------------------------


def _seq(wa_status="ok", first=None, **kw):
    sc = _fake_sc(first or [CheckResult("python", "P", "ok")], wa_status)
    order = []
    results = startup_check.run_sequence(
        sc,
        None,
        lambda r: order.append(("update", r.key, r.status)),
        launch=lambda: order.append("launch"),
        server_up=lambda: True,
        hud_up=lambda: order.append("hud_wait") or True,
        log_tail=lambda: "",
        **kw,
    )
    return sc, results, order


def test_whatsapp_runs_after_server_and_hud_waits():
    _sc, results, order = _seq()
    assert [r.key for r in results][1:] == ["python", "server", "hud", "whatsapp"]
    assert order.index(("update", "stale", "ok")) < order.index("launch")
    assert order.index(("update", "whatsapp", "ok")) > order.index("hud_wait")


def test_whatsapp_row_stays_pending_when_server_failed():
    sc = _fake_sc([CheckResult("python", "P", "ok")], "ok")
    updates = []
    results = startup_check.run_sequence(
        sc,
        None,
        updates.append,
        launch=lambda: None,
        server_up=lambda: False,
        hud_up=lambda: True,
        log_tail=lambda: "",
        server_timeout=0,
    )
    assert results[-1].key == "whatsapp" and results[-1].status == "pending"
    assert results[-1].title == "WhatsApp"


def test_row_order_ends_with_whatsapp():
    assert startup_check.ROW_ORDER[-1] == "whatsapp"
    assert startup_check._INITIAL_TITLES["whatsapp"] == "WhatsApp"
    assert set(startup_check.ROW_ORDER) == set(startup_check._INITIAL_TITLES)


R_OK = CheckResult("python", "Python e dipendenze", "ok")
R_PROV = CheckResult(
    "provider", "Chiave Gemini valida", "warn", why="Manca la chiave: userò il locale"
)
R_MIC = CheckResult("mic", "Microfono", "warn", why="Non trovo un microfono")
R_WA = CheckResult("whatsapp", "WhatsApp", "warn", why="Non collegato")
DAY = datetime.date(2026, 12, 21)


def test_summary_lists_each_problem_and_skips_whatsapp():
    text, key = startup_check.build_summary([R_OK, R_PROV, R_MIC, R_WA], {}, DAY)
    lines = text.splitlines()
    assert "Chiave Gemini valida: Manca la chiave: userò il locale" in text
    assert "Microfono: Non trovo un microfono" in text
    assert "WhatsApp" not in text and "Python" not in text
    assert len([ln for ln in lines if ln.startswith("•")]) == 2
    assert key.startswith("startup:2026-12-21:")


def test_summary_is_none_when_only_whatsapp_or_nothing_is_wrong():
    assert startup_check.build_summary([R_OK, R_WA], {}, DAY) is None
    assert startup_check.build_summary([R_OK], {}, DAY) is None


def test_summary_key_follows_content_and_day():
    k1 = startup_check.build_summary([R_PROV], {}, DAY)[1]
    assert k1 == startup_check.build_summary([R_PROV], {}, DAY)[1]
    assert k1 != startup_check.build_summary([R_PROV, R_MIC], {}, DAY)[1]
    assert (
        k1 != startup_check.build_summary([R_PROV], {}, datetime.date(2026, 12, 22))[1]
    )


def test_summary_never_leaks_secret_values_and_is_short():
    bad = CheckResult(
        "provider", "Chiave", "fail", why="usata sk-ABCDEF123456 qui " + "x" * 3000
    )
    text, key = startup_check.build_summary(
        [bad], {"OPENAI_API_KEY": "sk-ABCDEF123456"}, DAY
    )
    assert "sk-ABCDEF123456" not in text and "***" in text
    assert len(text) <= 1000 and "sk-ABCDEF123456" not in key


class _SummaryHttp:
    def __init__(self, fail=None):
        self.posts = []
        self.fail = fail

    def get(self, url, headers=None, timeout=None):
        class R:
            status_code = 200

            @staticmethod
            def json():
                return {"available": True}

        return R()

    def post(self, url, json=None, timeout=None):
        if self.fail:
            raise self.fail
        self.posts.append((url, json))


class _Ctx:
    def __init__(self, http, env=None):
        self.http, self.env = http, env or {}


class _RealSC:
    """The real helpers, with the server on port 8002."""

    from ultron import startup_checks as _m

    overall = staticmethod(_m.overall)
    _tcp_open = staticmethod(lambda h, p: p == 8002)

    @staticmethod
    def _ultron_port(http, tcp=None):
        return _RealSC._m._ultron_port(http, lambda h, p: p == 8002)


def test_post_summary_posts_to_the_local_server():
    http = _SummaryHttp()
    sent = startup_check.post_summary(_RealSC, _Ctx(http), [R_OK, R_PROV], today=DAY)
    assert sent is True
    ((url, body),) = http.posts
    assert url == "http://127.0.0.1:8002/v1/ultron/notify"
    assert set(body) == {"text", "key"} and "Chiave Gemini valida" in body["text"]


def test_post_summary_skips_when_all_ok_or_only_whatsapp():
    http = _SummaryHttp()
    assert startup_check.post_summary(_RealSC, _Ctx(http), [R_OK], today=DAY) is False
    assert (
        startup_check.post_summary(_RealSC, _Ctx(http), [R_OK, R_WA], today=DAY)
        is False
    )
    assert http.posts == []


def test_post_summary_failure_is_logged_by_type_only(caplog):
    http = _SummaryHttp(fail=RuntimeError("secret-token-123"))
    with caplog.at_level(logging.INFO):
        assert (
            startup_check.post_summary(_RealSC, _Ctx(http), [R_PROV], today=DAY)
            is False
        )
    assert "RuntimeError" in caplog.text and "secret-token-123" not in caplog.text


def test_post_summary_never_raises_without_server():
    class NoPort(_RealSC):
        @staticmethod
        def _ultron_port(http, tcp=None):
            return None

    assert (
        startup_check.post_summary(NoPort, _Ctx(_SummaryHttp()), [R_PROV], today=DAY)
        is False
    )


def test_run_sequence_posts_summary_after_second_phase():
    sc, results, order = _seq(wa_status="warn")
    # the fake has no real server: the point is that it was called with the final list
    calls = []
    real = startup_check.post_summary
    try:
        startup_check.post_summary = lambda sc, ctx, res, **k: calls.append(
            [r.key for r in res]
        )
        _seq(first=[CheckResult("mic", "Microfono", "warn")], wa_status="ok")
    finally:
        startup_check.post_summary = real
    assert calls == [["stale", "mic", "server", "hud", "whatsapp"]]


def test_run_sequence_survives_a_failing_summary(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(startup_check, "post_summary", boom)
    _, results, _ = _seq(first=[CheckResult("mic", "Microfono", "warn")])
    assert results[-1].key == "whatsapp"


# -- what needs the user stays in sight ----------------------------------------------


def _window(monkeypatch):
    """A checklist window without Tk: what it asks of the real one is written down."""
    asked = []
    w = startup_check.ChecklistWindow.__new__(startup_check.ChecklistWindow)
    w.root = SimpleNamespace(
        attributes=lambda *a: asked.append(a),
        after=lambda *a: asked.append("close"),
        destroy=None,
    )
    w.tk = SimpleNamespace(TclError=RuntimeError)
    w.results, w.hidden = {}, False
    monkeypatch.setattr(w, "_render_all", lambda: None, raising=False)
    monkeypatch.setattr(
        startup_check, "follow_install", lambda *a: asked.append("wait")
    )
    return w, asked


def test_a_window_that_asks_something_stays_on_top(monkeypatch):
    """The button for WhatsApp's QR was there, behind Ultron's big window."""
    w, asked = _window(monkeypatch)
    w._finished("warn")
    assert asked == []
    w._finished("ok")
    assert asked == [("-topmost", False), "close"]


def test_whatsapp_being_prepared_is_looked_at_until_the_button_can_come(monkeypatch):
    from ultron import startup_checks

    monkeypatch.setattr(startup_checks, "_ultron_port", lambda *a: 8000)
    states = iter(["installing", "installing", "qr"])
    http = SimpleNamespace(
        get=lambda url, timeout: SimpleNamespace(
            status_code=200, json=lambda: {"state": next(states)}
        )
    )
    ctx = SimpleNamespace(env={"ULTRON_WHATSAPP": "on"}, http=http)
    shown, waits = [], []

    def check():
        return startup_checks.check_whatsapp(ctx)

    first = check()
    assert startup_check.being_prepared(first) and "da solo" in first.todo
    startup_check.follow_install(check, shown.append, sleep=waits.append)
    assert [r.fix_label for r in shown] == ["Ricollega (QR)"] and len(waits) == 2
