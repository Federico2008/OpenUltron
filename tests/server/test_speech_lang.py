"""Speech routes follow ULTRON_LANGUAGE (health, transcribe default)."""

from unittest.mock import MagicMock

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from ultron.speech._stubs import TranscriptionResult  # noqa: E402


@pytest.fixture
def backend():
    b = MagicMock()
    b.backend_id = "fake"
    b.health.return_value = True
    b.transcribe.return_value = TranscriptionResult(
        text="ciao", language="it", confidence=0.9, duration_seconds=1.0, segments=[]
    )
    return b


@pytest.fixture
def client(backend):
    from ultron.server.api_routes import speech_router

    app = FastAPI()
    app.state.speech_backend = backend
    app.include_router(speech_router)
    return TestClient(app)


def _post(client, **data):
    return client.post(
        "/v1/speech/transcribe",
        files={"file": ("a.wav", b"RIFF" + b"\0" * 64, "audio/wav")},
        data=data,
    )


def test_health_reports_language(client, monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert client.get("/v1/speech/health").json()["language"] == "it"
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    assert client.get("/v1/speech/health").json()["language"] == "en"


def test_transcribe_defaults_to_current_language(client, backend, monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert _post(client).status_code == 200
    assert backend.transcribe.call_args.kwargs["language"] == "it"


def test_transcribe_english_keeps_autodetect(client, backend, monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    _post(client)
    assert backend.transcribe.call_args.kwargs["language"] is None


def test_transcribe_explicit_language_wins(client, backend, monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    _post(client, language="hi")
    assert backend.transcribe.call_args.kwargs["language"] == "hi"


def test_health_reports_user_name(client, monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    assert client.get("/v1/speech/health").json()["user_name"] == "Federico"


def test_health_without_backend_still_reports_language_and_name(monkeypatch):
    from ultron.server.api_routes import speech_router

    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    app = FastAPI()
    app.state.speech_backend = None
    app.include_router(speech_router)
    body = TestClient(app).get("/v1/speech/health").json()
    assert body["available"] is False
    assert body["language"] == "it"
    assert body["user_name"] == "Federico"
