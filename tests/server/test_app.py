"""The server itself: who may talk to it, its headers, what it loads."""

from __future__ import annotations

import subprocess
import sys

import pytest

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from ultron import local_only  # noqa: E402
from ultron.server.app import create_app  # noqa: E402
from ultron.server.middleware import SECURITY_HEADERS  # noqa: E402


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(), base_url="http://127.0.0.1:8000")


def test_health_has_the_security_headers(client):
    r = client.get("/health")
    assert r.json() == {"status": "ok"}
    for name, value in SECURITY_HEADERS.items():
        assert r.headers[name] == value


def test_the_headers_allow_the_hud_its_voice():
    assert "media-src 'self' blob:" in SECURITY_HEADERS["Content-Security-Policy"]
    assert "microphone=(self)" in SECURITY_HEADERS["Permissions-Policy"]
    assert "geolocation=()" in SECURITY_HEADERS["Permissions-Policy"]


@pytest.mark.parametrize("path", ["/health", "/v1/speech/health", "/v1/ultron/stats"])
@pytest.mark.parametrize(
    "headers",
    [
        {"host": "evil.example"},  # DNS rebinding: a site's own name for this PC
        {"host": "192.168.1.20:8000"},
        {"host": "127.0.0.1:8000", "x-forwarded-for": "10.0.0.2"},  # a tunnel
        {"host": "localhost", "tailscale-user-login": "someone"},
    ],
)
def test_only_this_pc_gets_an_answer(client, path, headers):
    assert client.get(path, headers=headers).status_code == 403


@pytest.mark.parametrize("host", ["localhost:5173", "127.0.0.1:8003", "[::1]:8000"])
def test_every_name_of_this_pc_works(client, host):
    assert client.get("/health", headers={"host": host}).status_code == 200


def test_a_web_page_of_someone_else_is_refused(client):
    r = client.get("/v1/ultron/stats", headers={"origin": "https://evil.example"})
    assert r.status_code == 403


def test_host_of():
    assert local_only.host_of("[::1]:8001") == "[::1]"
    assert local_only.host_of("LOCALHOST:5173") == "localhost"
    assert local_only.host_of(None) == ""


def test_it_starts_light():
    """What a tool needs is imported when the tool runs, not when the server starts."""
    heavy = (
        "numpy PIL faster_whisper ctranslate2 onnxruntime edge_tts playwright "
        "soundfile torch scipy pandas openai tkinter"
    )
    code = (
        "import sys; from ultron.server.app import create_app; create_app(); "
        f"print([m for m in {heavy.split()} if m in sys.modules])"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60
    )
    assert out.stdout.strip() == "[]", out.stdout + out.stderr[-500:]
