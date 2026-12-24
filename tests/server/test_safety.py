"""What must never reach the cloud or the action log, and the one open database."""

from __future__ import annotations

import pytest

from ultron.server import ultron_safety as safety


@pytest.mark.parametrize(
    "said, secret",
    [
        ("Il tuo codice di verifica è 482913, scade tra 5 minuti", "482913"),
        ("Usa il codice 5521 per entrare", "5521"),
        ("codice OTP: 771200", "771200"),
        ("la password è gattonero", "gattonero"),
        ("password: hunter2", "hunter2"),
        ("Your verification code is 4821", "4821"),
    ],
)
def test_codes_and_passwords_are_hidden(said, secret):
    assert secret not in safety.redact(said) and safety.HIDDEN in safety.redact(said)


@pytest.mark.parametrize(
    "said",
    [
        "Il codice postale di Verona è 37100",
        "La partita del 2024 è finita 3 a 1",
        "Reset the password and log in",
        "password e nome utente dimenticati",
    ],
)
def test_ordinary_numbers_and_words_stay(said):
    assert safety.redact(said) == said


def test_one_connection_follows_the_path(tmp_path, monkeypatch):
    monkeypatch.setattr(safety, "DB_PATH", tmp_path / "a.db")
    first = safety.db()
    assert safety.db() is first
    safety.log_action("voce", "get_weather", {"location": "Roma"}, "sole")
    assert [a["tool"] for a in safety.recent_actions()] == ["get_weather"]
    monkeypatch.setattr(safety, "DB_PATH", tmp_path / "b.db")
    assert safety.db() is not first and safety.recent_actions() == []
