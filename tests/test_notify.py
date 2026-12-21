from __future__ import annotations

import time
from datetime import datetime

import pytest

from ultron import notify
from ultron.server import assistant_tools, ultron_safety


@pytest.fixture
def kv(tmp_path, monkeypatch):
    monkeypatch.setattr(ultron_safety, "DB_PATH", tmp_path / "ultron.db")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.setattr(notify, "_senders", {})
    monkeypatch.setattr(assistant_tools, "push_event", lambda *a, **k: None)


def add_reminder_due_at(due: float, text: str) -> None:
    with ultron_safety._lock, ultron_safety.db() as con:
        con.execute("INSERT INTO reminders (due, text) VALUES (?,?)", (due, text))


def test_prefix_redact_and_name(monkeypatch, kv):
    sent = []
    notify.register("t", lambda s: sent.append(s) or True)
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    notify.notify("reminder", "Ciao NOMEUTENTE, chiave sk-or-abcdefabcdefabcdef")
    assert sent[0].startswith("🤖 Ciao Federico") and "sk-or-abc" not in sent[0]


def test_dedup_key(kv):
    sent = []
    notify.register("t", lambda s: sent.append(s) or True)
    assert notify.notify("event", "x", key="event:1:100:15min")
    assert not notify.notify("event", "x", key="event:1:100:15min")
    assert len(sent) == 1
    assert assistant_tools._kv("notified:event:1:100:15min")


def test_expired_not_sent(kv):
    sent = []
    notify.register("t", lambda s: sent.append(s) or True)
    assert not notify.notify("event", "x", due=1000, now=lambda: 1001) and sent == []
    assert notify.notify("event", "y", due=1000, now=lambda: 999)


def test_sender_failure_does_not_raise(kv):
    def boom(_s):
        raise RuntimeError("down")

    notify.register("w", boom)
    assert notify.notify("event", "x") is False


def test_telegram_registered_only_with_token(monkeypatch, kv):
    notify.notify("event", "x")
    assert "telegram" not in notify._senders
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    notify.notify("event", "x")
    assert "telegram" in notify._senders


def test_reminder_goes_through_notify(monkeypatch, kv):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    calls = []
    monkeypatch.setattr(
        notify, "notify", lambda kind, text, **k: calls.append((kind, text)) or True
    )
    add_reminder_due_at(time.time() - 5, "bere")
    assistant_tools._scheduler_once(brief_at="")
    assert calls == [("reminder", "⏰ Promemoria: bere")]


def test_late_reminder_says_when(monkeypatch, kv):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    calls = []
    monkeypatch.setattr(
        notify, "notify", lambda kind, text, **k: calls.append((kind, text)) or True
    )
    due = time.time() - 2 * 3600
    add_reminder_due_at(due, "bere")
    assistant_tools._scheduler_once(brief_at="")
    assert (
        calls[0][1]
        == f"⏰ Promemoria: bere (era per le {datetime.fromtimestamp(due):%H:%M})"
    )


def test_no_double_prefix(kv):
    sent = []
    notify.register("t", lambda s: sent.append(s) or True)
    notify.notify("event", "🤖 gia' pronto")
    assert sent == ["🤖 gia' pronto"]


def test_key_stays_consumed_after_failed_send(kv):
    notify.register("t", lambda s: False)
    assert not notify.notify("event", "x", key="k1")
    sent = []
    notify.register("t", lambda s: sent.append(s) or True)
    assert not notify.notify("event", "x", key="k1")
    assert sent == []


def test_never_raises_on_kv_or_redact_failure(monkeypatch, kv):
    notify.register("t", lambda s: True)

    def boom(*a, **k):
        raise RuntimeError("secret text")

    monkeypatch.setattr(assistant_tools, "_kv", boom)
    assert notify.notify("event", "x", key="k") is False
    monkeypatch.undo()
    monkeypatch.setattr(ultron_safety, "redact", boom)
    assert notify.notify("event", "x") is False


def test_without_a_sender_the_key_is_not_consumed(kv):
    assert notify.notify("event", "x", key="k2") is False
    assert assistant_tools._kv("notified:k2") is None
    sent = []
    notify.register("t", lambda s: sent.append(s) or True)
    assert notify.notify("event", "x", key="k2") and len(sent) == 1


def test_overdue_reminder_at_startup_reaches_whatsapp(monkeypatch, kv):
    """The scheduler's first pass must find WhatsApp already registered."""
    from unittest.mock import MagicMock

    from ultron import whatsapp_link
    from ultron.server import app_tracker
    from ultron.server.app import create_app

    order = []
    monkeypatch.setattr(whatsapp_link, "start", lambda: order.append("whatsapp"))
    monkeypatch.setattr(assistant_tools, "start", lambda: order.append("scheduler"))
    monkeypatch.setattr(app_tracker, "start", lambda: None)
    monkeypatch.setattr("ultron.ultron_voice.warm", lambda: None)
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.health.return_value = True
    engine.list_models.return_value = ["m"]
    create_app(engine, "m")
    assert order == ["whatsapp", "scheduler"]


def test_whatsapp_failure_does_not_stop_the_scheduler(monkeypatch, kv):
    from unittest.mock import MagicMock

    from ultron import whatsapp_link
    from ultron.server import app_tracker
    from ultron.server.app import create_app

    order = []
    monkeypatch.setattr(whatsapp_link, "start", lambda: 1 / 0)
    monkeypatch.setattr(assistant_tools, "start", lambda: order.append("scheduler"))
    monkeypatch.setattr(app_tracker, "start", lambda: None)
    monkeypatch.setattr("ultron.ultron_voice.warm", lambda: None)
    engine = MagicMock()
    engine.engine_id = "mock"
    engine.list_models.return_value = ["m"]
    create_app(engine, "m")
    assert order == ["scheduler"]
