"""The HUD's microphone: /v1/speech/transcribe and /v1/speech/health."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from ultron import stt_fast, voice_id  # noqa: E402
from ultron.server import speech  # noqa: E402


class Model:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.error: Exception | None = None

    def transcribe(self, audio, **kwargs):
        self.calls.append({"data": audio, **kwargs})
        if self.error:
            raise self.error
        said = [SimpleNamespace(text=" ciao"), SimpleNamespace(text=" Ultron")]
        return iter(said), SimpleNamespace(language=kwargs["language"])


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> Model:
    fake = Model()
    monkeypatch.setattr(stt_fast, "shared_model", lambda: fake)
    monkeypatch.setattr(stt_fast, "clip", lambda source: source.read())
    monkeypatch.setattr(speech, "available", lambda: True)
    monkeypatch.setattr(voice_id, "active", lambda: False)
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    return fake


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(speech.speech_router)
    return TestClient(app)


def _post(client: TestClient, data: bytes = b"RIFF", **form):
    return client.post(
        "/v1/speech/transcribe", files={"file": ("a.wav", data)}, data=form
    )


def test_transcribes_in_the_current_language(client, model):
    r = _post(client)
    assert r.status_code == 200
    assert r.json() == {"text": "ciao Ultron", "language": "it"}
    assert model.calls[0]["data"] == b"RIFF"
    assert model.calls[0]["language"] == "it"


def test_an_explicit_language_wins(client, model):
    assert _post(client, language="en").json()["language"] == "en"


def test_refuses_a_huge_upload(client, model, monkeypatch):
    monkeypatch.setattr(speech, "MAX_UPLOAD_BYTES", 4)
    assert _post(client, b"12345").status_code == 413
    assert model.calls == []


def test_refuses_a_request_without_a_file(client, model):
    r = client.post("/v1/speech/transcribe", files={"other": ("a.wav", b"x")})
    assert r.status_code == 400


def test_reports_a_failure(client, model):
    model.error = RuntimeError("missing cublas64_12.dll")
    r = _post(client)
    assert r.status_code == 500
    assert "missing cublas64_12.dll" in r.json()["detail"]


def test_ignores_another_voice(client, model, monkeypatch):
    monkeypatch.setattr(voice_id, "active", lambda: True)
    monkeypatch.setattr(voice_id, "is_owner", lambda clip: False)
    said = _post(client).json()
    assert said["text"] == "" and "owner" in said["ignored"]


def test_the_owner_is_checked_while_the_words_are_read(client, model, monkeypatch):
    together = threading.Barrier(2, timeout=5)
    read = model.transcribe

    def transcribe(audio, **kwargs):
        together.wait()  # breaks unless the voice check is running too
        return read(audio, **kwargs)

    monkeypatch.setattr(model, "transcribe", transcribe)
    monkeypatch.setattr(voice_id, "active", lambda: True)
    monkeypatch.setattr(voice_id, "is_owner", lambda clip: together.wait() >= 0)
    assert _post(client).json()["text"] == "ciao Ultron"


def test_without_whisper_it_says_so(client, model, monkeypatch):
    monkeypatch.setattr(speech, "available", lambda: False)
    assert _post(client).status_code == 501


def test_health_tells_language_and_name(client, monkeypatch):
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    for language in ("it", "en"):
        monkeypatch.setenv("ULTRON_LANGUAGE", language)
        body = client.get("/v1/speech/health").json()
        assert body["language"] == language
        assert body["user_name"] == "Federico"
        assert isinstance(body["available"], bool)
