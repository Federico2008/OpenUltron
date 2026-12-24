"""Tests for ultron.startup_checks (configuration checks of the startup checklist)."""

from __future__ import annotations

import json as _json
import sys
import types
from pathlib import Path

import httpx
import psutil
import pytest

from ultron import startup_checks as sc
from ultron.startup_checks import (
    BLOCKING,
    PRE_CHECKS,
    CheckResult,
    Context,
    check,
    check_keys,
    check_mic,
    check_ollama,
    check_provider,
    check_python,
    check_stale,
    overall,
    read_keys,
    repair,
    run_checks,
    tail,
    wait_service,
)


@pytest.fixture(autouse=True)
def fake_brain(monkeypatch):
    """ultron_brain needs fastapi & co: use a stand-in so tests run on any install."""
    mod = types.ModuleType("ultron.server.ultron_brain")
    monkeypatch.setitem(sys.modules, "ultron.server.ultron_brain", mod)


class _Resp:
    def __init__(self, code, payload=None):
        self.status_code = code
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class _Stream:
    def __init__(self, lines):
        self._lines = lines

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        pass

    def iter_lines(self):
        return iter(self._lines)


def _raise_or_code(item):
    if isinstance(item, type) and issubclass(item, BaseException):
        raise item("x")
    if isinstance(item, BaseException):
        raise item
    return item


class FakeHttp:
    """seq: url -> list of replies (status code, or exception class/instance)."""

    def __init__(
        self, codes=None, default=200, raise_=None, seq=None, json=None, stream=None
    ):
        self.codes, self.default, self.raise_ = codes or {}, default, raise_
        self.seq = {k: list(v) for k, v in (seq or {}).items()}
        self.json_payload, self.stream_events = json, stream
        self.calls = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append({"url": url, "headers": headers or {}, "timeout": timeout})
        if url in self.seq:
            code = _raise_or_code(self.seq[url].pop(0) if self.seq[url] else 200)
        else:
            if self.raise_:
                raise self.raise_
            code = self.codes.get(url, self.default)
        return _Resp(code, self.json_payload)

    def post(self, url, json=None, timeout=None, headers=None):
        self.calls.append(
            {"url": url, "json": json, "timeout": timeout, "headers": headers or {}}
        )
        if self.raise_:
            raise self.raise_
        return _Resp(self.codes.get(url, self.default), self.json_payload)

    def stream(self, method, url, json=None, timeout=None):
        self.calls.append(
            {"method": method, "url": url, "json": json, "timeout": timeout}
        )
        if self.raise_:
            raise self.raise_
        return _Stream([_json.dumps(e) for e in self.stream_events or []])


class FakeProc:
    """age=N: started N seconds before now() (tests pass now=lambda: ...)."""

    def __init__(self, cmd, age, now=None, raises=None):
        self._cmd, self._age, self._raises = cmd, age, raises
        self._now = now
        self.killed = False

    def name(self):
        return "pythonw.exe"

    def cmdline(self):
        if self._raises:
            raise self._raises
        return self._cmd

    def create_time(self):
        return self._now - self._age

    def kill(self):
        self.killed = True


def test_check_keys_missing_file_button_says_apri_file(tmp_path):
    assert check_keys(tmp_path / "nope.env").fix_label == "Apri file"


def test_blocking_set():
    assert BLOCKING == {"python", "server"}


def test_read_keys_last_nonempty_wins_and_bom(tmp_path):
    p = tmp_path / "k.env"
    p.write_bytes(
        "\ufeffULTRON_PROVIDER=nvidia\n# x\nULTRON_PROVIDER=openrouter\nA= \n".encode()
    )
    assert read_keys(p) == {"ULTRON_PROVIDER": "openrouter"}


def test_read_keys_missing_file(tmp_path):
    assert read_keys(tmp_path / "nope.env") == {}


def test_check_keys_missing_file(tmp_path):
    r = check_keys(tmp_path / "nope.env")
    assert r.status == "fail" and "cloud-keys.env" in r.todo and r.fix == "open_keys"


def test_check_keys_provider_without_key(tmp_path):
    p = tmp_path / "k.env"
    p.write_text("ULTRON_PROVIDER=openrouter\n", encoding="utf-8")
    r = check_keys(p)
    assert r.status == "fail" and "OPENROUTER_API_KEY" in r.todo


def test_check_keys_ok(tmp_path):
    p = tmp_path / "k.env"
    p.write_text(
        "ULTRON_PROVIDER=openrouter\nOPENROUTER_API_KEY=abc\n", encoding="utf-8"
    )
    assert check_keys(p).status == "ok"


@pytest.mark.parametrize(
    "code,status,text",
    [
        (200, "ok", ""),
        (401, "fail", "chiave sbagliata o revocata"),
        (403, "fail", "chiave sbagliata o revocata"),
        (402, "warn", "credito o limite esaurito"),
        (429, "warn", "credito o limite esaurito"),
    ],
)
def test_check_provider_openrouter(code, status, text):
    http = FakeHttp({"https://openrouter.ai/api/v1/key": code})
    r = check_provider(
        {"ULTRON_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "sk-or-SECRET"}, http
    )
    assert r.status == status and text in r.why
    assert "SECRET" not in r.detail + r.why + r.todo
    assert http.calls[0]["timeout"] == 5
    assert http.calls[0]["headers"]["Authorization"] == "Bearer sk-or-SECRET"


def test_check_provider_offline_is_warning():
    r = check_provider(
        {"ULTRON_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "x"},
        FakeHttp(raise_=httpx.ConnectError("x")),
    )
    assert r.status == "warn" and "internet" in r.why


def test_check_provider_title_names_provider():
    http = FakeHttp(default=200)
    r = check_provider({"ULTRON_PROVIDER": "gemini", "GEMINI_API_KEY": "x"}, http)
    assert r.title == "Chiave Gemini valida"
    assert http.calls[0]["url"] == (
        "https://generativelanguage.googleapis.com/v1beta/openai/models"
    )


def test_check_provider_none_configured():
    http = FakeHttp()
    r = check_provider({}, http)
    assert r.status == "warn" and "Nessun cervello cloud configurato" in r.why
    assert http.calls == []


def test_check_provider_a_key_is_enough():
    http = FakeHttp(default=422)
    r = check_provider({"NVIDIA_API_KEY": "SECRET"}, http)
    assert r.status == "ok" and r.title == "Chiave NVIDIA valida"


def test_check_provider_a_wrong_nvidia_key_is_found_out():
    """Its list of models answers 200 to any key: the question must be a real one."""
    chat = "https://integrate.api.nvidia.com/v1/chat/completions"
    http = FakeHttp({chat: 403}, default=200)
    r = check_provider({"NVIDIA_API_KEY": "SECRET"}, http)
    assert r.status == "fail" and "chiave sbagliata o revocata" in r.why
    asked = http.calls[0]
    assert asked["headers"]["Authorization"] == "Bearer SECRET"
    assert asked["json"]["model"] and "messages" not in asked["json"]  # free
    gone = check_provider({"NVIDIA_API_KEY": "SECRET"}, FakeHttp({chat: 410}))
    assert gone.status == "warn" and "410" in gone.why


def test_check_provider_says_who_answers_instead():
    http = FakeHttp({"https://openrouter.ai/api/v1/key": 429})
    env = {"ULTRON_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "x"}
    assert "Ultron non potrà rispondere" in check_provider(env, http).why
    more = {**env, "NVIDIA_API_KEY": "y"}
    assert "risponderà NVIDIA" in check_provider(more, http).why
    local = {**env, "ULTRON_LOCAL": "on"}
    assert "userò il modello locale" in check_provider(local, http).why


def test_check_provider_a_server_of_ones_own():
    http = FakeHttp(default=200)
    env = {"ULTRON_PROVIDER": "custom"}
    r = check_provider(env, http)
    assert r.status == "warn" and "ULTRON_API_BASE" in r.why and http.calls == []
    env["ULTRON_API_BASE"] = "http://10.0.0.2:9000/v1/"
    assert check_provider(env, http).status == "ok"
    assert http.calls[0]["url"] == "http://10.0.0.2:9000/v1/models"


def test_check_provider_missing_key_warns():
    r = check_provider({"ULTRON_PROVIDER": "gemini"}, FakeHttp())
    assert r.status == "warn"


def test_check_python_reports_import_failure(monkeypatch):
    monkeypatch.setitem(sys.modules, "ultron.ultron_desktop", None)  # import raises
    r = check_python()
    assert r.status == "fail" and "uv sync" in r.todo and r.detail


def test_check_python_ok(monkeypatch):
    monkeypatch.setitem(sys.modules, "ultron.ultron_desktop", types.ModuleType("x"))
    assert check_python().status == "ok"


# -- Ollama, stale copies, microphone, repairs ---------------------------------------

TAGS = "http://127.0.0.1:11434/api/tags"
CE = httpx.ConnectError


def _down():
    return FakeHttp(raise_=CE("x"))


def test_ollama_down_is_started_automatically():
    http = FakeHttp(seq={TAGS: [CE, 200]}, json={"models": [{"name": "qwen3.5:2b"}]})
    started = []
    r = check_ollama(
        {"ULTRON_LOCAL_MODEL": "qwen3.5:2b"},
        http,
        which=lambda _: "C:/ollama.exe",
        popen=lambda *a, **k: started.append((a, k)),
        sleep=lambda _: None,
    )
    assert started and r.status == "ok" and r.title == "Ollama e modello locale"
    assert started[0][0][0] == ["ollama", "serve"]


def test_ollama_not_installed_warns_without_starting():
    r = check_ollama({}, _down(), which=lambda _: None, popen=pytest.fail)
    assert r.status == "warn"
    assert "Ollama non è installato" in r.why and "chiave cloud" in r.todo


def test_ollama_is_left_alone_when_the_cloud_is_enough():
    http = FakeHttp()
    r = check_ollama(
        {"NVIDIA_API_KEY": "k"}, http, which=pytest.fail, popen=pytest.fail
    )
    assert r.status == "ok" and "spento" in r.title and http.calls == []
    r = check_ollama(
        {"NVIDIA_API_KEY": "k", "ULTRON_LOCAL": "on"},
        FakeHttp(default=200, json={"models": [{"name": "qwen3.5:2b"}]}),
    )
    assert r.status == "ok" and r.title == "Ollama e modello locale"


def test_ollama_installed_but_never_answers_warns():
    started = []
    r = check_ollama(
        {},
        _down(),
        which=lambda _: "x",
        popen=lambda *a, **k: started.append(a),
        sleep=lambda _: None,
    )
    assert started and r.status == "warn"


def test_model_missing_offers_download():
    r = check_ollama(
        {"ULTRON_LOCAL_MODEL": "qwen3.5:2b"},
        FakeHttp(default=200, json={"models": []}),
        which=lambda _: "x",
    )
    assert r.status == "warn" and r.fix == "pull_model"
    assert r.fix_label == "Scarica (2,7 GB)"
    r = check_ollama(
        {"ULTRON_LOCAL_MODEL": "llama3:8b"},
        FakeHttp(default=200, json={"models": []}),
        which=lambda _: "x",
    )
    assert r.fix_label == "Scarica llama3:8b"


@pytest.fixture(autouse=True)
def a_copy_is_open(monkeypatch):
    monkeypatch.setattr(sc.win, "ultron_running", lambda: True)


def _clock():
    t = [1000.0]
    return (lambda: t[0]), (lambda dt: t.__setitem__(0, t[0] + dt))


UP = lambda h, p: True  # noqa: E731
DOWN = lambda h, p: False  # noqa: E731


def test_stale_copy_older_than_120s_is_killed_after_10s_window():
    p = FakeProc(["pythonw", "-m", "ultron.ultron_desktop", "--child"], 300, 1000)
    sleeps = []
    r = check_stale(
        _down(), procs=lambda: [p], now=lambda: 1000, sleep=sleeps.append, tcp=UP
    )
    assert p.killed and r.status == "ok" and r.title == "Copia di Ultron in esecuzione"
    assert len(sleeps) >= 9  # waited the ~10 s retry window before killing


def test_young_copy_is_not_killed():
    p = FakeProc(["pythonw", "-m", "ultron.ultron_desktop"], 30, 1000)
    r = check_stale(_down(), procs=lambda: [p], now=lambda: 1000, tcp=UP)
    assert not p.killed and r.status == "ok"


def test_young_copy_among_old_ones_protects_all():
    old = FakeProc(["pythonw", "-m", "ultron.ultron_desktop"], 999, 1000)
    young = FakeProc(["pythonw", "-m", "ultron.ultron_desktop", "--child"], 5, 1000)
    check_stale(
        _down(), procs=lambda: [old, young], now=lambda: 1000, sleep=lambda s: None
    )
    assert not old.killed and not young.killed


def test_healthy_copy_is_left_alone():
    p = FakeProc(["pythonw", "-m", "ultron.ultron_desktop"], 999, 2000)
    r = check_stale(
        FakeHttp(default=200, json={"available": True}),
        procs=lambda: [p],
        now=lambda: 2000,
        tcp=UP,
    )
    assert not p.killed and "Già aperto: mostro la finestra" in r.why


def test_slow_copy_answering_within_window_is_not_killed():
    p = FakeProc(["pythonw", "-m", "ultron.ultron_desktop"], 999, 2000)
    answers = iter([False, False, False, True])

    class Http:
        def get(self, url, timeout=None):
            if not next(answers, True):
                raise CE("x")
            return _Resp(200, {"available": True})

    ports = []

    def tcp(host, port):
        ports.append(port)
        return port == 8000

    r = check_stale(
        Http(), procs=lambda: [p], now=lambda: 2000, sleep=lambda s: None, tcp=tcp
    )
    assert not p.killed and "Già aperto" in r.why
    assert set(ports) == set(range(8000, 8010))


def test_closed_ports_are_not_http_probed():
    p = FakeProc(["pythonw", "-m", "ultron.ultron_desktop"], 999, 2000)
    http = _down()
    check_stale(
        http, procs=lambda: [p], now=lambda: 2000, sleep=lambda s: None, tcp=DOWN
    )
    assert http.calls == [] and p.killed


def test_no_matching_process_makes_no_calls():
    http = FakeHttp(default=200, json={"available": True})
    other = FakeProc(["python", "-m", "http.server"], 999, 2000)
    r = check_stale(
        http,
        procs=lambda: [other],
        now=lambda: 2000,
        sleep=pytest.fail,
        tcp=lambda h, p: pytest.fail("tcp"),
    )
    assert r.status == "ok" and r.why == "" and http.calls == [] and not other.killed


def test_programs_are_only_read_when_a_copy_is_open():
    r = check_stale(_down(), procs=lambda: pytest.fail("slow"), running=lambda: False)
    assert r.status == "ok" and r.why == ""

    class Browser(FakeProc):
        def name(self):
            return "msedge.exe"

        def cmdline(self):
            pytest.fail("slow")

    assert check_stale(_down(), procs=lambda: [Browser([], 1, 2)]).status == "ok"


def test_the_blocked_copy_is_looked_at_before_the_launch_the_rest_after():
    assert sc.BEFORE_LAUNCH == [sc._check_stale]
    assert [*sc.WHILE_STARTING, sc._check_stale] == sorted(
        PRE_CHECKS, key=lambda c: c is sc._check_stale
    )
    assert sc.WHILE_STARTING[0] is sc._check_python  # run_sequence looks at it first


def test_other_python_processes_are_never_killed():
    p = FakeProc(["python", "-m", "http.server"], 999, 2000)
    check_stale(_down(), procs=lambda: [p], now=lambda: 2000, tcp=UP)
    assert not p.killed


def test_stale_skips_vanished_or_denied_processes():
    gone = FakeProc([], 999, 2000, raises=psutil.NoSuchProcess(1))
    denied = FakeProc([], 999, 2000, raises=psutil.AccessDenied(2))
    r = check_stale(_down(), procs=lambda: [gone, denied], now=lambda: 2000, tcp=UP)
    assert r.status == "ok"


def test_no_stale_copy_is_ok_and_silent():
    r = check_stale(_down(), procs=lambda: [], now=lambda: 2000)
    assert r.status == "ok" and r.why == ""


def test_no_microphone_is_warning():
    r = check_mic(lambda _: None)
    assert r.status == "warn" and "microfono" in r.todo.lower()
    assert r.title == "Microfono"


def test_microphone_error_is_warning():
    def boom(_):
        raise OSError("no portaudio")

    assert check_mic(boom).status == "warn"


def test_microphone_found_is_ok():
    assert check_mic(lambda _: 3).status == "ok"


def test_repair_pull_model_reports_progress():
    msgs = []
    http = FakeHttp(
        stream=[
            {"status": "pulling", "completed": 1, "total": 2},
            {"status": "success"},
        ]
    )
    r = repair("pull_model", {"ULTRON_LOCAL_MODEL": "qwen3.5:2b"}, msgs.append, http)
    assert r.status == "ok" and "Scarico qwen3.5:2b… 50%" in msgs
    call = http.calls[0]
    assert call["url"] == "http://127.0.0.1:11434/api/pull"
    assert call["json"]["model"] == "qwen3.5:2b"
    assert call["timeout"] == httpx.Timeout(10, read=120)


def test_repair_pull_model_failure_is_fail_result():
    r = repair("pull_model", {}, lambda _: None, _down())
    assert r.status == "fail"


def test_repair_pull_model_stall_is_fail_result():
    http = FakeHttp(raise_=httpx.ReadTimeout("stalled"))
    r = repair("pull_model", {}, lambda _: None, http)
    assert r.status == "fail" and "ReadTimeout" in r.detail


def test_repair_open_keys_creates_file_with_only_comment(tmp_path):
    keys = tmp_path / "sub" / "cloud-keys.env"
    launched = []
    r = repair(
        "open_keys",
        {},
        lambda _: None,
        popen=lambda *a, **k: launched.append(a),
        keys_path=keys,
    )
    assert r.status != "ok"  # opening the file fixes nothing
    assert keys.read_text(encoding="utf-8") == "# Ultron - file delle chiavi\n"
    assert launched[0][0] == ["notepad.exe", str(keys)]


def test_repair_open_keys_keeps_original_status(tmp_path):
    keys = tmp_path / "cloud-keys.env"
    for status in ("fail", "warn"):
        cur = CheckResult(
            "keys", "File delle chiavi", status, todo="T", fix="open_keys"
        )
        r = repair(
            "open_keys",
            {},
            lambda _: None,
            popen=lambda *a, **k: None,
            keys_path=keys,
            current=cur,
        )
        assert r.status == status and r.todo == "T"
        assert r.why == "File aperto: correggi, salva e premi Riprova"


def test_repair_open_keys_never_touches_existing_file(tmp_path):
    keys = tmp_path / "cloud-keys.env"
    keys.write_text("A=1\n", encoding="utf-8")
    repair("open_keys", {}, lambda _: None, popen=lambda *a, **k: None, keys_path=keys)
    assert keys.read_text(encoding="utf-8") == "A=1\n"


def test_repair_unknown_fix_is_fail_result():
    assert repair("nope", {}, lambda _: None).status == "fail"


# -- run_checks / wait_service / tail / overall ------------------------------------


def ctx_with_fakes(tmp_path, monkeypatch):
    keys = tmp_path / "cloud-keys.env"
    keys.write_text("ULTRON_PROVIDER=gemini\nGEMINI_API_KEY=k\n", encoding="utf-8")

    def _check_python(ctx):
        return CheckResult("python", "Python e dipendenze", "ok")

    def _check_ollama(ctx):
        return CheckResult("ollama", "Ollama e modello locale", "ok")

    def _check_stale(ctx):
        return CheckResult("stale", "Copia di Ultron in esecuzione", "ok")

    monkeypatch.setattr(
        sc,
        "PRE_CHECKS",
        [
            _check_python,
            sc._check_keys,
            sc._check_provider,
            _check_ollama,
            _check_stale,
            sc._check_mic,
        ],
    )
    return Context(keys, read_keys(keys), FakeHttp(), pick=lambda wanted: 3)


def test_pre_checks_order():
    assert [f.__name__ for f in PRE_CHECKS] == [
        "_check_python",
        "_check_keys",
        "_check_provider",
        "_check_ollama",
        "_check_stale",
        "_check_mic",
    ]


def test_run_checks_reports_running_then_final_for_each(tmp_path, monkeypatch):
    seen = []
    ctx = ctx_with_fakes(tmp_path, monkeypatch)
    out = run_checks(ctx, seen.append)
    assert seen[0].key == "python" and seen[0].status == "running"
    assert {r.key for r in seen if r.status != "running"} >= {
        "python",
        "keys",
        "provider",
        "ollama",
        "stale",
        "mic",
    }
    assert [r.key for r in out] == [
        "python",
        "keys",
        "provider",
        "ollama",
        "stale",
        "mic",
    ]
    assert all(r.status == "ok" for r in out)


def test_crashing_check_becomes_fail_not_exception(tmp_path, monkeypatch):
    def boom(ctx):
        raise RuntimeError("kaputt")

    seen = []
    out = run_checks(ctx_with_fakes(tmp_path, monkeypatch), seen.append, extra=[boom])
    assert out[-1].status == "fail" and "kaputt" in out[-1].detail
    assert out[-1].key == "boom" and out[-1].title == "Controllo"
    assert seen[-2].status == "running" and seen[-2].key == "boom"
    assert seen[-2].title == out[-1].title


def test_decorated_extra_keeps_key_and_title(tmp_path, monkeypatch):
    @check("whatsapp", "WhatsApp")
    def check_whatsapp(ctx):
        return CheckResult("wa", "altro", "ok")

    seen = []
    out = run_checks(
        ctx_with_fakes(tmp_path, monkeypatch), seen.append, extra=[check_whatsapp]
    )
    assert [(r.key, r.status) for r in seen[-2:]] == [
        ("whatsapp", "running"),
        ("whatsapp", "ok"),
    ]
    assert out[-1].key == "whatsapp"


def test_undecorated_extras_get_distinct_keys(tmp_path, monkeypatch):
    def check_foo(ctx):
        return CheckResult("foo", "Foo", "ok")

    seen = []
    run_checks(
        ctx_with_fakes(tmp_path, monkeypatch),
        seen.append,
        extra=[check_foo, lambda ctx: CheckResult("x", "X", "ok")],
    )
    keys = [r.key for r in seen[-4:]]
    assert keys == ["foo", "foo", "extra7", "extra7"]


def test_every_pre_check_running_and_final_share_key(tmp_path, monkeypatch):
    ctx = ctx_with_fakes(tmp_path, monkeypatch)
    seen = []
    run_checks(ctx, seen.append)
    pairs = list(zip(seen[::2], seen[1::2]))
    assert len(pairs) == 6
    assert all(a.status == "running" and a.key == b.key for a, b in pairs)


def test_provider_running_title_matches_final(tmp_path, monkeypatch):
    keys = tmp_path / "k.env"
    keys.write_text("x=1", encoding="utf-8")
    env = {"ULTRON_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "k"}
    ctx = Context(keys, env, FakeHttp())
    monkeypatch.setattr(sc, "PRE_CHECKS", [sc._check_provider])
    seen = []
    run_checks(ctx, seen.append)
    assert seen[0].title == seen[1].title == "Chiave OpenRouter valida"


def test_wait_service_log_tail_error_is_guarded():
    def bad():
        raise OSError("no")

    r = wait_service(
        "server",
        "S",
        lambda: False,
        1,
        lambda r: None,
        bad,
        sleep=lambda _: None,
        now=iter([0, 5, 6]).__next__,
    )
    assert r.status == "fail" and "OSError" in r.detail


def test_wait_service_sleep_clamped_to_remaining():
    slept = []
    clock = iter([0, 0.2, 0.4, 0.6, 5])
    wait_service(
        "server",
        "S",
        lambda: False,
        0.5,
        lambda r: None,
        lambda: "",
        sleep=slept.append,
        now=lambda: next(clock),
    )
    assert slept and max(slept) <= 0.5


def test_mic_import_error_is_warning_not_exception(monkeypatch):
    monkeypatch.setitem(sys.modules, "ultron.ultron_desktop", None)
    r = sc._check_mic(Context(None, {}, FakeHttp()))
    assert r.key == "mic" and r.title == "Microfono" and r.status == "warn"
    assert r.detail


def test_mic_uses_wanted_name_from_env():
    got = []
    ctx = Context(
        None, {"ULTRON_MIC": "Yeti"}, FakeHttp(), pick=lambda w: got.append(w) or 1
    )
    assert sc._check_mic(ctx).status == "ok" and got == ["Yeti"]


def test_wait_service_timeout_shows_log_tail():
    t = iter(range(0, 1000, 10))
    seen = []
    r = wait_service(
        "server",
        "Server di Ultron",
        lambda: False,
        90,
        seen.append,
        lambda: "ERR line",
        sleep=lambda _: None,
        now=lambda: next(t),
    )
    assert r.status == "fail" and "ERR line" in r.detail and "90" in r.why
    assert seen[0].status == "running"


def test_wait_service_ok_when_probe_succeeds():
    answers = iter([False, False, True])
    seen = []
    r = wait_service(
        "hud",
        "Interfaccia (HUD)",
        lambda: next(answers),
        90,
        seen.append,
        lambda: "",
        sleep=lambda _: None,
        now=lambda: 0,
    )
    assert r.status == "ok" and r.key == "hud"
    assert [x.status for x in seen] == ["running", "ok"]


def test_tail(tmp_path):
    f = tmp_path / "a.log"
    f.write_bytes(b"\n".join(b"l%d" % i for i in range(30)) + b"\xff")
    out = tail(f, 3)
    lines = out.splitlines()
    assert lines[:2] == ["l27", "l28"] and lines[2].startswith("l29")
    assert tail(tmp_path / "missing.log") == ""
    big = tmp_path / "big.log"
    big.write_bytes(b"x" * 300_000 + b"\nlast1\nlast2")
    assert tail(big, 2) == "last1\nlast2"


def test_overall():
    assert overall([CheckResult("mic", "Microfono", "warn")]) == "warn"
    assert overall([CheckResult("server", "Server di Ultron", "fail")]) == "fail"
    assert overall([CheckResult("provider", "x", "fail")]) == "warn"
    assert overall([CheckResult("python", "x", "ok")]) == "ok"
    assert overall([]) == "ok"


# -- WhatsApp row (Task 7) -------------------------------------------------------------


class WaHttp:
    """Local server on 8001: /v1/speech/health, then /v1/whatsapp/status answers."""

    def __init__(self, states, port=8001):
        self.states = list(states)  # dicts, or exceptions to raise
        self.port = port
        self.calls: list[str] = []

    def get(self, url, headers=None, timeout=None):
        self.calls.append(url)
        if url.endswith("/v1/speech/health"):
            return _Resp(200, {"available": True})
        assert url == f"http://127.0.0.1:{self.port}/v1/whatsapp/status"
        item = self.states.pop(0) if len(self.states) > 1 else self.states[0]
        if isinstance(item, BaseException):
            raise item
        return _Resp(200, item)


class Clock:
    def __init__(self):
        self.t = 0.0
        self.slept = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def wa_ctx(env, http):
    return Context(Path("keys.env"), env, http)


def run_wa(env, http, tcp=lambda h, p: p == 8001):
    clock = Clock()
    r = sc.check_whatsapp(wa_ctx(env, http), tcp=tcp, sleep=clock.sleep, now=clock.now)
    return r, clock


ON = {"ULTRON_WHATSAPP": "on"}


@pytest.mark.parametrize(
    "env", [{}, {"ULTRON_WHATSAPP": "off"}, {"ULTRON_WHATSAPP": ""}]
)
def test_whatsapp_off_is_ok_without_any_http_call(env):
    http = WaHttp([{"state": "connected"}])
    r, _ = run_wa(env, http, tcp=lambda h, p: pytest.fail("no tcp"))
    assert (r.key, r.title, r.status) == ("whatsapp", "WhatsApp (spento)", "ok")
    assert http.calls == []


def test_whatsapp_connected_is_ok():
    r, _ = run_wa(ON, WaHttp([{"state": "connected", "has_qr": False}]))
    assert r.status == "ok" and r.fix is None


def test_whatsapp_value_is_case_insensitive():
    r, _ = run_wa({"ULTRON_WHATSAPP": " ON "}, WaHttp([{"state": "connected"}]))
    assert r.status == "ok" and "spento" not in r.title


@pytest.mark.parametrize("state", ["qr", "error"])
def test_whatsapp_qr_or_error_offers_relink(state):
    r, _ = run_wa(ON, WaHttp([{"state": state, "has_qr": state == "qr"}]))
    assert r.status == "warn"
    assert (r.fix, r.fix_label) == ("relink_whatsapp", "Ricollega (QR)")
    assert r.why and r.todo
    assert "Ricollega (QR)" in r.todo


def test_whatsapp_waits_while_connecting_then_ok():
    http = WaHttp([{"state": "connecting"}] * 3 + [{"state": "connected"}])
    r, clock = run_wa(ON, http)
    assert r.status == "ok" and clock.t > 0


def test_whatsapp_connecting_forever_warns_without_fix_after_20s():
    r, clock = run_wa(ON, WaHttp([{"state": "connecting"}]))
    assert r.status == "warn" and r.fix is None and r.why and r.todo
    assert 20 <= clock.t < 25


def test_whatsapp_qr_after_connecting_stops_polling_early():
    http = WaHttp([{"state": "connecting"}, {"state": "qr"}])
    r, clock = run_wa(ON, http)
    assert r.fix == "relink_whatsapp" and clock.t < 5


def test_whatsapp_installing_says_wait_without_a_button():
    r, clock = run_wa(ON, WaHttp([{"state": "connecting"}, {"state": "installing"}]))
    assert (r.status, r.fix) == ("warn", None) and clock.t < 5
    assert r.why == "Preparo WhatsApp: la prima volta serve un minuto o due"
    assert r.todo == "Il pulsante per collegarlo compare qui da solo"


def test_whatsapp_server_says_off_while_env_says_on():
    r, _ = run_wa(ON, WaHttp([{"state": "off"}]))
    assert r.status == "warn" and r.fix is None
    assert "riavvia" in (r.why + r.todo).lower()


def test_whatsapp_http_trouble_is_a_warning_never_a_raise():
    r, _ = run_wa(ON, WaHttp([httpx.ConnectError("x")]))
    assert r.status == "warn" and r.why and r.detail == "ConnectError"
    # no server found at all
    r, _ = run_wa(ON, WaHttp([{"state": "connected"}]), tcp=lambda h, p: False)
    assert r.status == "warn"
    # garbage answer
    r, _ = run_wa(ON, WaHttp([{"nonsense": 1}]))
    assert r.status == "warn"


def test_whatsapp_is_never_blocking():
    assert "whatsapp" not in sc.BLOCKING
    r = CheckResult("whatsapp", "WhatsApp", "warn")
    assert sc.overall([r]) == "warn"


def test_run_checks_can_run_only_the_extras(tmp_path, monkeypatch):
    ctx = ctx_with_fakes(tmp_path, monkeypatch)
    seen = []
    out = run_checks(ctx, seen.append, extra=[sc.check_whatsapp], pre=())
    assert [r.key for r in out] == ["whatsapp"]
    assert out[0].title == "WhatsApp (spento)"
    assert [(r.key, r.status) for r in seen][0] == ("whatsapp", "running")


# -- repair: relink --------------------------------------------------------------------


class QrProc:
    def __init__(self, code=0, hang=False):
        self.code, self.hang = code, hang
        self.killed = False
        self.waits = []

    def wait(self, timeout=None):
        self.waits.append(timeout)
        if self.hang:
            raise subprocess_timeout()
        return self.code

    def kill(self):
        self.killed = True


def subprocess_timeout():
    import subprocess

    return subprocess.TimeoutExpired("x", 1)


def repair_wa(proc, states, env=ON, port_ok=True):
    cmds = []

    def popen(cmd, **kw):
        cmds.append((cmd, kw))
        return proc

    clock = Clock()
    msgs = []
    r = sc.repair(
        "relink_whatsapp",
        env,
        msgs.append,
        http=WaHttp(states),
        popen=popen,
        tcp=lambda h, p: p == 8001 and port_ok,
        sleep=clock.sleep,
        now=clock.now,
    )
    return r, cmds, proc, msgs


def test_repair_relink_launches_qr_window_and_rechecks():
    r, cmds, proc, msgs = repair_wa(QrProc(0), [{"state": "connected"}])
    cmd, kw = cmds[0]
    assert "-m" in cmd and "ultron.whatsapp_qr" in cmd
    assert "--port" in cmd and "8001" in cmd
    assert kw.get("creationflags", 0) == getattr(
        __import__("subprocess"), "CREATE_NO_WINDOW", 0
    )
    assert proc.waits and proc.waits[0] is not None  # bounded
    assert (r.key, r.status) == ("whatsapp", "ok") and msgs


def test_repair_relink_still_unlinked_after_window_closed():
    r, *_ = repair_wa(QrProc(1), [{"state": "qr"}])
    assert r.status == "warn" and r.fix == "relink_whatsapp"


def test_repair_relink_hung_window_is_killed():
    r, _, proc, _ = repair_wa(QrProc(hang=True), [{"state": "error"}])
    assert proc.killed and r.status == "warn"


def test_repair_relink_without_server_does_not_launch():
    r, cmds, _, _ = repair_wa(QrProc(0), [{"state": "qr"}], port_ok=False)
    assert cmds == [] and r.status == "warn" and r.key == "whatsapp"


def test_repair_relink_popen_failure_is_a_fail_row():
    def popen(cmd, **kw):
        raise OSError("no pythonw")

    clock = Clock()
    r = sc.repair(
        "relink_whatsapp",
        ON,
        lambda m: None,
        http=WaHttp([{"state": "qr"}]),
        popen=popen,
        tcp=lambda h, p: p == 8001,
        sleep=clock.sleep,
        now=clock.now,
    )
    assert r.status == "fail" and r.key == "whatsapp" and r.detail == "OSError"
