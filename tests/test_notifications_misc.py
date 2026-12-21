"""Task 7: batteria, limite del cervello, Pilot in attesa, POST /v1/ultron/notify."""

from __future__ import annotations

import contextlib
import types

import httpx
import pytest

from ultron import notify
from ultron.server import assistant_tools, ultron_safety


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(ultron_safety, "DB_PATH", tmp_path / "ultron.db")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.setattr(notify, "_senders", {})
    monkeypatch.setattr(notify, "_spawn", lambda fn: fn())  # in the same thread


class Rec:
    """Stands in for notify.notify: dedups by key like the real one."""

    def __init__(self):
        self.calls: list[tuple[str, str, str | None]] = []

    def __call__(self, kind, text, key=None, **kw):
        if key is not None:
            if assistant_tools._kv(f"notified:{key}") is not None:
                return False
            assistant_tools._kv(f"notified:{key}", "1")
        self.calls.append((kind, text, key))
        return True


@pytest.fixture
def rec(monkeypatch):
    r = Rec()
    monkeypatch.setattr(notify, "notify", r)
    return r


# -- notify.background -----------------------------------------------------------


def test_background_runs_in_a_daemon_thread(monkeypatch):
    seen = {}

    def fake_spawn(fn):
        seen["fn"] = fn

    monkeypatch.setattr(notify, "_spawn", fake_spawn)
    calls = []
    monkeypatch.setattr(notify, "notify", lambda *a, **k: calls.append((a, k)))
    notify.background("x", "ciao", key="k")
    assert calls == []  # nothing yet: the caller is not delayed
    seen["fn"]()
    assert calls == [(("x", "ciao"), {"key": "k"})]


def test_background_never_raises(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no")

    monkeypatch.setattr(notify, "notify", boom)
    notify.background("x", "ciao")

    def bad_spawn(fn):
        raise RuntimeError("no threads")

    monkeypatch.setattr(notify, "_spawn", bad_spawn)
    notify.background("x", "ciao")


def test_default_spawn_starts_a_daemon_thread():
    import threading

    done = threading.Event()
    created = []
    real = threading.Thread

    class T(real):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            created.append(self)

    try:
        threading.Thread = T  # type: ignore[misc]
        notify._DEFAULT_SPAWN(done.set)
    finally:
        threading.Thread = real  # type: ignore[misc]
    assert done.wait(2) and created[0].daemon


# -- battery ------------------------------------------------------------------------


def bat(percent, plugged):
    return lambda: types.SimpleNamespace(percent=percent, power_plugged=plugged)


def test_battery_low_and_unplugged_notifies_once(rec):
    assistant_tools.battery_tick(bat(14, False), rec)
    assistant_tools.battery_tick(bat(13, False), rec)
    assert [c[1] for c in rec.calls] == ["🔋 Batteria al 14%: collega il caricatore."]
    assert rec.calls[0][0] == "battery"


def test_battery_new_notification_after_charging(rec):
    assistant_tools.battery_tick(bat(14, False), rec)
    assistant_tools.battery_tick(bat(30, True), rec)
    assistant_tools.battery_tick(bat(14, False), rec)
    assert len(rec.calls) == 2 and rec.calls[0][2] != rec.calls[1][2]


def test_battery_restart_in_same_discharge_does_not_repeat(rec):
    assistant_tools.battery_tick(bat(14, False), rec)
    # "restart": nothing in memory, only the kv survives
    assistant_tools.battery_tick(bat(12, False), rec)
    assert len(rec.calls) == 1


def test_battery_charged_while_pc_was_off(rec):
    assistant_tools.battery_tick(bat(14, False), rec)
    assistant_tools.battery_tick(bat(80, False), rec)  # seen at >= 20%, unplugged
    assistant_tools.battery_tick(bat(14, False), rec)
    assert len(rec.calls) == 2


def test_battery_between_15_and_20_does_not_advance(rec):
    assistant_tools.battery_tick(bat(14, False), rec)
    assistant_tools.battery_tick(bat(17, False), rec)
    assistant_tools.battery_tick(bat(14, False), rec)
    assert len(rec.calls) == 1


def test_battery_no_notification_cases(rec):
    assistant_tools.battery_tick(bat(14, True), rec)  # charging
    assistant_tools.battery_tick(bat(15, False), rec)  # not below 15
    assistant_tools.battery_tick(bat(5, None), rec)  # unknown power state
    assistant_tools.battery_tick(lambda: None, rec)  # desktop PC
    assert rec.calls == []


def test_battery_sensor_error_is_swallowed(rec):
    def boom():
        raise OSError("x")

    assistant_tools.battery_tick(boom, rec)
    assert rec.calls == []


def test_battery_counter_does_not_grow_while_idle(rec):
    for _ in range(5):
        assistant_tools.battery_tick(bat(90, True), rec)
    assert assistant_tools._kv("battery:cycle") in (None, "0")


def test_scheduler_runs_battery_in_its_own_try(monkeypatch):
    calls = []
    monkeypatch.setattr(assistant_tools, "_scheduler_once", lambda b: 1 / 0)
    monkeypatch.setattr(
        assistant_tools, "battery_tick", lambda *a, **k: calls.append("bat")
    )
    from ultron import calendar_alerts

    monkeypatch.setattr(calendar_alerts, "maybe_tick", lambda: calls.append("cal"))

    class Stop(Exception):
        pass

    def stop(_):
        raise Stop

    monkeypatch.setattr(assistant_tools.time, "sleep", stop)
    with pytest.raises(Stop):
        assistant_tools._scheduler()
    assert calls == ["cal", "bat"] or calls == ["bat", "cal"]


# -- brain: cloud limit -------------------------------------------------------------


def _status_error(code):
    req = httpx.Request("POST", "https://x.example/v1/chat/completions")
    return httpx.HTTPStatusError(
        "x", request=req, response=httpx.Response(code, request=req)
    )


@pytest.fixture
def brain(monkeypatch):
    from ultron.server import ultron_brain as b

    monkeypatch.delenv("ULTRON_PROVIDER", raising=False)
    monkeypatch.setattr(
        b, "_local", lambda messages: {"role": "assistant", "content": "ok"}
    )

    def local_stream(messages):
        yield "ok"
        return {"role": "assistant", "content": "ok"}

    monkeypatch.setattr(b, "_local_stream", local_stream)
    return b


def _post_raising(exc):
    def post(*a, **k):
        raise exc

    return post


@pytest.mark.parametrize("code", [402, 429])
def test_chat_limit_notifies_with_provider_name(brain, rec, monkeypatch, code):
    monkeypatch.setattr(brain.httpx, "post", _post_raising(_status_error(code)))
    msg = brain._chat([{"role": "user", "content": "ciao"}], tools=False)
    assert msg["content"] == "ok"
    assert len(rec.calls) == 1
    kind, text, key = rec.calls[0]
    assert kind == "brain"
    assert text == "☁️ Limite di OmniRoute raggiunto: uso il modello locale."
    assert key.startswith("brain:")


def test_chat_limit_names_the_provider(brain, rec, monkeypatch):
    monkeypatch.setenv("ULTRON_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "k-test-123")
    monkeypatch.setattr(brain.httpx, "post", _post_raising(_status_error(429)))
    brain._chat([{"role": "user", "content": "ciao"}], tools=False)
    assert "Limite di Gemini raggiunto" in rec.calls[0][1]


def test_chat_limit_once_per_day(brain, rec, monkeypatch):
    monkeypatch.setattr(brain.httpx, "post", _post_raising(_status_error(429)))
    for _ in range(3):
        brain._chat([{"role": "user", "content": "ciao"}], tools=False)
    assert len(rec.calls) == 1


@pytest.mark.parametrize(
    "exc", [_status_error(500), httpx.ConnectError("down"), ValueError("x")]
)
def test_chat_other_failures_do_not_notify(brain, rec, monkeypatch, exc):
    monkeypatch.setattr(brain.httpx, "post", _post_raising(exc))
    brain._chat([{"role": "user", "content": "ciao"}], tools=False)
    assert rec.calls == []


def test_chat_limit_notify_failure_never_breaks_the_answer(brain, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("telegram down")

    monkeypatch.setattr(notify, "notify", boom)
    monkeypatch.setattr(brain.httpx, "post", _post_raising(_status_error(429)))
    msg = brain._chat([{"role": "user", "content": "ciao"}], tools=False)
    assert msg["content"] == "ok"


def test_chat_limit_does_not_wait_for_a_slow_channel(brain, monkeypatch):
    pending = []
    monkeypatch.setattr(notify, "_spawn", pending.append)
    calls = []
    monkeypatch.setattr(notify, "notify", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(brain.httpx, "post", _post_raising(_status_error(429)))
    msg = brain._chat([{"role": "user", "content": "ciao"}], tools=False)
    assert msg["content"] == "ok" and calls == [] and len(pending) == 1


def _stream_raising(by_model):
    @contextlib.contextmanager
    def fake_stream(method, url, json, timeout, headers=None):
        exc = by_model.get(json["model"])
        if exc is not None:
            raise exc

        class R:
            def raise_for_status(self):
                pass

            def iter_lines(self):
                yield 'data: {"choices":[{"delta":{"content":"Hi."}}]}'
                yield "data: [DONE]"

        yield R()

    return fake_stream


def test_stream_limit_on_cloud_model_notifies_once(brain, rec, monkeypatch):
    monkeypatch.setattr(brain, "_tools", lambda own=True: [])
    monkeypatch.setattr(
        brain.httpx,
        "stream",
        _stream_raising(
            {"some/other": _status_error(429), brain.CLOUD_MODEL: _status_error(429)}
        ),
    )
    gen = brain._chat_stream([{"role": "user", "content": "hi"}], model="some/other")
    assert list(gen) == ["ok"]
    assert len(rec.calls) == 1


def test_stream_retry_to_another_cloud_model_is_not_a_fallback(brain, rec, monkeypatch):
    monkeypatch.setattr(brain, "_tools", lambda own=True: [])
    monkeypatch.setattr(
        brain.httpx, "stream", _stream_raising({"some/other": _status_error(429)})
    )
    gen = brain._chat_stream([{"role": "user", "content": "hi"}], model="some/other")
    assert next(gen) == "Hi."
    assert rec.calls == []


def test_stream_non_limit_error_does_not_notify(brain, rec, monkeypatch):
    monkeypatch.setattr(brain, "_tools", lambda own=True: [])
    monkeypatch.setattr(
        brain.httpx,
        "stream",
        _stream_raising({brain.CLOUD_MODEL: httpx.ConnectError("down")}),
    )
    assert list(brain._chat_stream([{"role": "user", "content": "hi"}])) == ["ok"]
    assert rec.calls == []


# -- Pilot waiting ------------------------------------------------------------------


def _pilot_waits(monkeypatch, conv):
    from tests.test_pilot_mode import _setup
    from ultron.server import pilot_mode as p
    from ultron.server import ultron_brain

    ultron_brain._DRAFTS[conv] = {"kind": "pc", "say": "Say yes to click Delete."}
    _calls, run_tool = _setup(
        monkeypatch,
        ["click #4\n"],
        {"desktop_click": "Prepared but NOT done yet; the user must confirm."},
    )
    try:
        return list(p.run(conv, "delete it", run_tool))
    finally:
        ultron_brain._DRAFTS.clear()


def test_pilot_waiting_notifies_for_a_pc_conversation(monkeypatch, rec):
    said = _pilot_waits(monkeypatch, "t")
    assert said == ["Say yes to click Delete."]
    assert [c[:2] for c in rec.calls] == [
        ("pilot", "🖱️ Pilot aspetta: Say yes to click Delete. Rispondi dal PC.")
    ]


def test_pilot_waiting_sends_nothing_for_whatsapp(monkeypatch, rec):
    _pilot_waits(monkeypatch, "whatsapp")
    assert rec.calls == []


def test_pilot_waiting_after_open_first(monkeypatch, rec):
    from tests.test_pilot_mode import _setup
    from ultron.server import pilot_mode as p
    from ultron.server import ultron_brain

    ultron_brain._DRAFTS["t"] = {"kind": "pc", "say": "Dimmi sì per aprire."}
    _calls, run_tool = _setup(
        monkeypatch,
        [],
        {"open_app": "Prepared but NOT done yet; the user must confirm."},
    )
    try:
        list(p.run("t", "open Calculator", run_tool))
    finally:
        ultron_brain._DRAFTS.clear()
    assert len(rec.calls) == 1 and rec.calls[0][1].endswith("Rispondi dal PC.")


def test_pilot_out_of_steps_notifies_only_from_the_pc(monkeypatch, rec):
    from tests.test_pilot_mode import _setup
    from ultron.server import pilot_mode as p
    from ultron.server import remote_guard

    monkeypatch.setattr(p, "send_remote_shot", lambda *a: False)
    for conv in ("t", "whatsapp"):
        _calls, run_tool = _setup(monkeypatch, ["press tab\n"] * p.ROUNDS)
        try:
            list(p.run(conv, "do a long thing", run_tool))
        finally:
            remote_guard.reset()
    assert [c[:2] for c in rec.calls] == [
        (
            "pilot",
            "🖱️ Pilot aspetta: ho fatto molti passaggi e non ho ancora finito. "
            "Rispondi dal PC.",
        )
    ]


def test_pilot_waiting_notify_failure_is_harmless(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(notify, "notify", boom)
    assert _pilot_waits(monkeypatch, "t") == ["Say yes to click Delete."]


# -- POST /v1/ultron/notify -----------------------------------------------------------


@pytest.fixture
def client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from ultron.server import ultron_brain

    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    return TestClient(app)


LOCAL = {"host": "localhost"}


def test_route_sends_through_notify(client, rec):
    r = client.post(
        "/v1/ultron/notify", json={"text": "  ciao  ", "key": "k1"}, headers=LOCAL
    )
    assert r.status_code == 200 and r.json() == {"sent": True}
    assert rec.calls == [("ultron", "ciao", "k1")]


def test_route_key_is_optional(client, rec):
    client.post("/v1/ultron/notify", json={"text": "ciao"}, headers=LOCAL)
    assert rec.calls == [("ultron", "ciao", None)]


@pytest.mark.parametrize(
    "body",
    [
        {"text": ""},
        {"text": "   "},
        {"text": "x" * 1001},
        {},
        {"text": 5},
        {"text": "a", "key": "k" * 300},
    ],
)
def test_route_rejects_bad_bodies(client, rec, body):
    r = client.post("/v1/ultron/notify", json=body, headers=LOCAL)
    assert r.status_code in (400, 422) and rec.calls == []


def test_route_accepts_1000_chars(client, rec):
    r = client.post("/v1/ultron/notify", json={"text": "x" * 1000}, headers=LOCAL)
    assert r.status_code == 200


def test_route_local_only_and_json_only(client, rec):
    r = client.post(
        "/v1/ultron/notify", json={"text": "a"}, headers={"host": "evil.example"}
    )
    assert r.status_code == 403
    r = client.post(
        "/v1/ultron/notify",
        json={"text": "a"},
        headers={**LOCAL, "x-forwarded-for": "100.64.0.7"},
    )
    assert r.status_code == 403
    r = client.post(
        "/v1/ultron/notify",
        content=b'{"text":"a"}',
        headers={**LOCAL, "content-type": "text/plain"},
    )
    assert r.status_code == 415
    assert rec.calls == []
