from __future__ import annotations

import pytest

from ultron import lang

ultron_desktop = pytest.importorskip("ultron.ultron_desktop")


@pytest.fixture(autouse=True)
def _english(monkeypatch):
    monkeypatch.delenv("ULTRON_LANGUAGE", raising=False)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "en"),
        ("", "en"),
        ("   ", "en"),
        ("pt", "pt"),
        (" PT ", "pt"),
        ("es", "es"),
    ],
)
def test_stt_language(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("ULTRON_STT_LANGUAGE", raising=False)
    else:
        monkeypatch.setenv("ULTRON_STT_LANGUAGE", value)
    assert ultron_desktop._stt_language() == expected


def test_system_prompt_without_reply_language(monkeypatch):
    monkeypatch.delenv("ULTRON_REPLY_LANGUAGE", raising=False)
    assert ultron_desktop.Brain.system_prompt() == lang.t("desktop_system")


def test_system_prompt_with_reply_language(monkeypatch):
    monkeypatch.setenv("ULTRON_REPLY_LANGUAGE", "Brazilian Portuguese")
    prompt = ultron_desktop.Brain.system_prompt()
    assert prompt.startswith(lang.t("desktop_system"))
    expected_suffix = (
        "Always reply in Brazilian Portuguese, whatever language the request is in."
    )
    assert prompt.endswith(expected_suffix)


def test_italian_wins_over_the_other_language_settings(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.setenv("ULTRON_STT_LANGUAGE", "pt")
    monkeypatch.setenv("ULTRON_REPLY_LANGUAGE", "Brazilian Portuguese")
    assert ultron_desktop._stt_language() == "it"
    assert ultron_desktop.Brain.system_prompt() == lang.t("desktop_system")
