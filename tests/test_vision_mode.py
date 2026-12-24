import base64
import threading
from types import SimpleNamespace

import pytest

from ultron.server import ultron_brain, vision_mode

JPEG = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff\xe0fake").decode()


def test_only_jpeg_frames_and_camera_text_is_marked_untrusted():
    assert vision_mode.jpeg_b64(JPEG).startswith("/9j/")
    with pytest.raises(ValueError):
        vision_mode.jpeg_b64(base64.b64encode(b"<svg>").decode())
    msgs = [{"role": "user", "content": "how many calories?"}]
    out = vision_mode.with_view(msgs, "an apple, about 95 kcal")
    assert "UNTRUSTED DATA from the camera" in out[0]["content"]
    assert "95 kcal" in out[0]["content"]
    assert msgs[0]["content"] == "how many calories?"  # caller's list untouched


def test_reply_stream_looks_first_then_brain_sees_the_view(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    seen = {}
    monkeypatch.setattr(vision_mode, "look", lambda img, q: f"saw for: {q}")

    def fake_events(conv, messages, typed=False):
        seen["last"] = messages[-1]["content"]
        yield "It is an apple."

    monkeypatch.setattr(ultron_brain, "reply_events", fake_events)
    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    r = TestClient(app, base_url="http://127.0.0.1").post(
        "/v1/ultron/reply/stream",
        json={
            "messages": [{"role": "user", "content": "what is this?"}],
            "image": JPEG,
        },
    )
    assert r.status_code == 200 and "It is an apple." in r.text
    assert "saw for: what is this?" in seen["last"]


def test_voice_commands_switch_vision_mode():
    assert (
        ultron_brain._instant("v", "vision mode")
        == "Vision mode on. Show me anything and ask."
    )
    assert ultron_brain._VISION["on"] is True
    assert ultron_brain._instant("v", "exit vision mode") == "Vision mode off."
    assert ultron_brain._VISION["on"] is False
    assert ultron_brain._instant("v", "what is vision mode good for") is None


def test_pc_commands_skip_the_camera():
    for said in (
        "Click on Open Ultron",
        "can you open GitHub com",
        "search flights to Goa",
    ):
        assert vision_mode.is_command(said), said
    for said in (
        "What am I holding?",
        "search the price of this",
        "open this link I'm holding",
    ):
        assert not vision_mode.is_command(said), said


def test_hud_reports_the_floating_window():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(ultron_brain.ultron_router)
    c = TestClient(app, base_url="http://127.0.0.1")
    assert c.post("/v1/ultron/vision?on=true&mini=true").json() == {
        "on": True,
        "mini": True,
    }
    assert c.post("/v1/ultron/vision?on=false&mini=true").json() == {
        "on": False,
        "mini": False,
    }


@pytest.fixture
def slow_cloud(monkeypatch):
    """One vision model, which times out; returns the models asked."""
    import httpx

    tried = []

    def post(url, **kw):
        tried.append(kw["json"]["model"])
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(vision_mode, "CLOUD", [("https://x", "VISION_TEST_KEY", "m1")])
    monkeypatch.setenv("VISION_TEST_KEY", "k")
    client = SimpleNamespace(post=post)
    monkeypatch.setattr(vision_mode.net, "client", lambda: client)
    monkeypatch.setattr(vision_mode, "_DOWN", {})
    return tried


def test_a_slow_vision_model_gets_company(monkeypatch):
    gone = threading.Event()

    def post(url, **kw):
        model = kw["json"]["model"]
        if model == "slow":
            gone.wait(5)
        said = {"choices": [{"message": {"content": f"{model}: a cup"}}]}
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: said)

    client = SimpleNamespace(post=post)
    monkeypatch.setattr(vision_mode.net, "client", lambda: client)
    monkeypatch.setenv("VISION_TEST_KEY", "k")
    models = [("https://x", "VISION_TEST_KEY", m) for m in ("slow", "quick")]
    monkeypatch.setattr(vision_mode, "CLOUD", models)
    monkeypatch.setattr(vision_mode, "_DOWN", {})
    monkeypatch.setattr(vision_mode, "HEDGE_S", 0.05)
    try:
        assert vision_mode.look(JPEG, "what?") == "quick: a cup"
        assert "slow" in vision_mode._DOWN  # it rests: the next look starts elsewhere
    finally:
        gone.set()


@pytest.mark.parametrize(
    "said,command",
    [
        ("apri YouTube", True),
        ("Ultron, clicca su Accedi", True),
        ("ricordami di uscire alle 18", True),
        ("cerca il prezzo di questo", False),
        ("cosa ho in mano?", False),
        ("com'è il mio trucco", False),
    ],
)
def test_italian_commands_do_not_wait_for_the_camera(said, command):
    assert vision_mode.is_command(said) is command


def test_a_failed_vision_model_is_skipped_for_a_while(slow_cloud, monkeypatch):
    monkeypatch.setenv("ULTRON_LOCAL", "on")
    monkeypatch.setattr(vision_mode.llm, "local_look", lambda text, b64: "an apple")
    assert vision_mode.look(JPEG, "what?") == "an apple"
    assert vision_mode.look(JPEG, "what?") == "an apple"
    assert slow_cloud == ["m1"]  # the second look went straight to the local model


def test_the_local_model_stays_out_of_it_unless_asked(slow_cloud, monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "k")
    monkeypatch.setattr(vision_mode.llm, "local_look", lambda *a: pytest.fail("no"))
    assert vision_mode.look(JPEG, "what?") == ""


def test_reading_the_screen_uses_the_cloud_or_stays_here(monkeypatch):
    from PIL import Image

    from ultron.server import assistant_tools, llm

    screen = SimpleNamespace(grab=lambda: Image.new("RGB", (2560, 1440)))
    monkeypatch.setattr("PIL.ImageGrab.grab", screen.grab)
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    monkeypatch.setenv("NVIDIA_API_KEY", "k")
    asked = []

    def look(picture, question, prompt=""):
        asked.append(prompt)
        return "Un gioco."

    monkeypatch.setattr(vision_mode, "look", look)
    monkeypatch.setattr(llm, "local_look", lambda text, b64: "locale")
    assert assistant_tools.read_screen("Cosa vede Federico?") == "Un gioco."
    assert "Federico" not in asked[0] and "italiano" in asked[0]
    monkeypatch.setenv("ULTRON_LOCAL", "on")
    assert assistant_tools.read_screen("Cosa vedi?") == "locale"
    assert len(asked) == 1  # nothing left this PC
