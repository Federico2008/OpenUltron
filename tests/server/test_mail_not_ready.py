"""Gmail that is not linked, or refuses the password, is told as it is."""

from __future__ import annotations

import imaplib
import smtplib

import pytest

from ultron.server import ultron_brain as brain


@pytest.fixture(autouse=True)
def mail(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.delenv("GMAIL_ADDRESS", raising=False)
    monkeypatch.delenv("GMAIL_APP_PASSWORD", raising=False)
    monkeypatch.setattr(brain, "log_action", lambda *a, **k: None)
    yield
    brain._FINAL.pop("c", None)
    brain._DRAFTS.pop("c", None)


LETTER = {"to": "anna@posta.it", "subject": "Ciao", "body": "Ciao Anna"}


@pytest.mark.parametrize("name,args", [("check_email", {}), ("draft_email", LETTER)])
def test_no_gmail_is_said_in_italian(name, args):
    """It answered "Tool failed: Gmail is not set up", and a letter was prepared, read
    out and approved before saying that it could not leave."""
    assert brain._run_tool("c", name, args, "email") == "Answered the user directly."
    said = brain._FINAL["c"]
    assert said.startswith("Gmail non è collegato.") and "GMAIL_APP_PASSWORD" in said
    assert "c" not in brain._DRAFTS


def _refuse(error):
    class Server:
        def __init__(self, *a, **k): ...
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def login(self, *a):
            raise error

    return Server


def test_a_refused_password_says_which_one_to_use(monkeypatch):
    monkeypatch.setenv("GMAIL_ADDRESS", "io@gmail.com")
    monkeypatch.setenv("GMAIL_APP_PASSWORD", "la-mia-password")
    no = imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials")
    monkeypatch.setattr(brain.imaplib, "IMAP4_SSL", _refuse(no))
    brain._run_tool("c", "check_email", {}, "email")
    assert "password per le app" in brain._FINAL["c"]

    no = smtplib.SMTPAuthenticationError(535, b"5.7.8 Username not accepted")
    monkeypatch.setattr(brain.smtplib, "SMTP_SSL", _refuse(no))
    said = brain._approved("c", dict(LETTER), "invia")
    assert "password per le app" in said and "5.7.8" not in said
