from datetime import datetime

import pytest

from ultron import lang


def test_default_is_english(monkeypatch):
    monkeypatch.delenv("ULTRON_LANGUAGE", raising=False)
    assert lang.current() == "en" and lang.t("yes_name") == "Yes, sir?"


@pytest.mark.parametrize(
    "val,exp", [("it", "it"), (" IT ", "it"), ("fr", "en"), ("", "en"), ("En", "en")]
)
def test_current_parsing(monkeypatch, val, exp):
    monkeypatch.setenv("ULTRON_LANGUAGE", val)
    assert lang.current() == exp


def test_italian_yes_with_name(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    assert lang.fill_name(lang.t("yes_name")) == "Sì, Federico?"


def test_italian_yes_without_name(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.setenv("ULTRON_CREATOR", "")
    assert lang.fill_name(lang.t("yes_name")) == "Sì?"
    assert lang.fill_name("Certo NOMEUTENTE, fatto.") == "Certo, fatto."


def test_fill_name_edge_cases(monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "")
    assert lang.fill_name("NOMEUTENTE, dimmi.") == "Dimmi."
    assert lang.fill_name("Ok NOMEUTENTE e NOMEUTENTE.") == "Ok e."
    assert lang.fill_name("Nessun segnaposto.") == "Nessun segnaposto."
    monkeypatch.setenv("ULTRON_CREATOR", " Anna ")
    assert lang.fill_name("NOMEUTENTE, ciao NOMEUTENTE") == "Anna, ciao Anna"


def test_all_keys_both_languages(monkeypatch):
    for key in (
        "yes_name",
        "online",
        "cancelled",
        "draft_discarded",
        "done",
        "action_disabled",
    ):
        monkeypatch.setenv("ULTRON_LANGUAGE", "it")
        it = lang.t(key)
        monkeypatch.setenv("ULTRON_LANGUAGE", "en")
        assert it != lang.t(key)
    assert lang.t("action_disabled") == "That action is disabled."


def test_now_text_italian(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert (
        lang.now_text(datetime(2026, 12, 21, 14, 5)) == "lunedì 21 dicembre 2026, 14:05"
    )


def test_now_text_english_matches_brain_format(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    dt = datetime(2026, 12, 21, 14, 5)
    assert lang.now_text(dt) == f"{dt:%A %d %B %Y, %I:%M %p}"


@pytest.mark.parametrize(
    "en,it",
    [
        ("Okay, cancelled.", "Va bene, annullato."),
        ("Done.", "Fatto."),
        (
            "I'm about to close chrome.exe (3 processes). "
            "Say yes to close it, or cancel.",
            "Sto per chiudere chrome.exe (3 processi). "
            "Dimmi sì per confermare, oppure annulla.",
        ),
    ],
)
def test_localize(monkeypatch, en, it):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert lang.localize(en) == it
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    assert lang.localize(en) == en


def test_localize_unknown_text_unchanged(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert lang.localize("Il meteo è bello.") == "Il meteo è bello."


def test_localize_single_process(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert lang.localize(
        "I'm about to close a.exe (1 process). Say yes to close it, or cancel."
    ) == (
        "Sto per chiudere a.exe (1 processo). Dimmi sì per confermare, oppure annulla."
    )


def test_fill_name_multiline_and_untouched_elsewhere(monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "")
    out = lang.fill_name("ok , vedi\n\nCerto NOMEUTENTE, fatto.\n  due  spazi")
    assert out == "ok , vedi\n\nCerto, fatto.\n  due  spazi"


def test_fill_name_capitalisation_and_boundary(monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "")
    assert lang.fill_name("va bene, NOMEUTENTE, ok") == "va bene, ok"
    assert lang.fill_name("ciao NOMEUTENTE?") == "ciao?"
    assert lang.fill_name("NOMEUTENTEX resta") == "NOMEUTENTEX resta"
    assert lang.fill_name("Riga\nNOMEUTENTE, dimmi") == "Riga\ndimmi"


def test_placeholder_is_case_insensitive(monkeypatch):
    from ultron import lang

    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    assert lang.fill_name("Certo, Nomeutente.") == "Certo, Federico."
    assert lang.fill_name("Certo, nomeutente.") == "Certo, Federico."
    monkeypatch.setenv("ULTRON_CREATOR", "")
    assert lang.fill_name("Sì, Nomeutente?") == "Sì?"
    assert lang.strip_name("Certo, nomeutente.") == "Certo."
