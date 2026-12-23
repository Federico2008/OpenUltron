"""Models leave memory when nobody uses them, and come back on demand."""

import threading

import pytest

from ultron import stt_fast


class FakeCt2:
    def __init__(self):
        self.loaded, self.loads, self.unloads = True, 0, 0

    def load_model(self):
        self.loaded = True
        self.loads += 1

    def unload_model(self):
        self.loaded = False
        self.unloads += 1


class FakeWhisper:
    def __init__(self):
        self.model = FakeCt2()

    def transcribe(self, audio, **kwargs):
        if audio == "bad":
            raise ValueError("bad audio")

        def segs():
            for word in ("ciao", "Ultron"):
                assert self.model.loaded, "model left while still transcribing"
                yield word

        return segs(), kwargs


class FakeTimer:
    made: list = []

    def __init__(self, seconds, fn):
        self.seconds, self.fn, self.cancelled = seconds, fn, False
        FakeTimer.made.append(self)

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True


@pytest.fixture
def timers(monkeypatch):
    FakeTimer.made = []
    monkeypatch.setattr(stt_fast.threading, "Timer", FakeTimer)
    return FakeTimer.made


def test_unused_model_leaves_and_returns(timers):
    w = FakeWhisper()
    m = stt_fast.IdleModel(w, idle_s=300)
    assert timers[-1].seconds == 300
    timers[-1].fn()
    assert not w.model.loaded
    segs, info = m.transcribe("audio", language="it")
    assert list(segs) == ["ciao", "Ultron"] and info == {"language": "it"}
    assert w.model.loads == 1


def test_never_unloads_while_segments_are_being_read(timers):
    w = FakeWhisper()
    m = stt_fast.IdleModel(w, idle_s=300)
    late = timers[-1]
    segs, _ = m.transcribe("audio")
    assert late.cancelled
    next(segs)
    late.fn()  # fired in the same instant it was cancelled
    assert w.model.loaded
    segs.close()  # a stale speculation stops half way
    timers[-1].fn()
    assert not w.model.loaded


def test_failed_transcription_does_not_keep_the_model(timers):
    w = FakeWhisper()
    m = stt_fast.IdleModel(w, idle_s=300)
    with pytest.raises(ValueError):
        m.transcribe("bad")
    timers[-1].fn()
    assert not w.model.loaded


def test_an_old_timer_does_not_cut_the_new_wait(timers):
    w = FakeWhisper()
    m = stt_fast.IdleModel(w, idle_s=300)
    list(m.transcribe("audio")[0])
    assert [t.cancelled for t in timers] == [True, False]


def test_preload_brings_it_back(timers):
    w = FakeWhisper()
    m = stt_fast.IdleModel(w, idle_s=300)
    timers[-1].fn()
    m.preload()
    for t in threading.enumerate():
        if t.name == "stt-load":
            t.join(5)
    assert w.model.loaded and w.model.loads == 1
    m.preload()
    assert w.model.loads == 1


@pytest.mark.parametrize(
    ("value", "seconds"),
    [(None, 300), ("", 300), ("10", 600), ("0", 0), ("-1", 0), ("boh", 300)],
)
def test_idle_minutes(monkeypatch, value, seconds):
    monkeypatch.delenv("ULTRON_STT_IDLE_MIN", raising=False)
    if value is not None:
        monkeypatch.setenv("ULTRON_STT_IDLE_MIN", value)
    assert stt_fast.idle_seconds() == seconds


def test_zero_keeps_it_loaded(timers):
    stt_fast.IdleModel(FakeWhisper(), idle_s=0)
    assert timers == []


@pytest.mark.parametrize(
    ("value", "keep", "warms"),
    [(None, "5m", False), ("", "5m", False), ("30m", "30m", False), ("-1", -1, True)],
)
def test_vision_model_loads_at_startup_only_on_request(monkeypatch, value, keep, warms):
    from ultron.server import assistant_tools

    if value is None:
        monkeypatch.delenv("ULTRON_VISION_KEEP", raising=False)
    else:
        monkeypatch.setenv("ULTRON_VISION_KEEP", value)
    started = []

    class FakeThread:
        def __init__(self, target, name, daemon):
            self.name = name

        def start(self):
            started.append(self.name)

    assert assistant_tools._vision_keep() == keep
    monkeypatch.setattr(assistant_tools, "VISION_KEEP", keep)
    monkeypatch.setattr(assistant_tools.threading, "Thread", FakeThread)
    assistant_tools.start()
    assert ("ultron-warm-vision" in started) is warms


def test_server_speech_model_leaves_too(timers, monkeypatch):
    from ultron.speech import faster_whisper

    w = FakeWhisper()
    monkeypatch.setattr(faster_whisper, "WhisperModel", lambda *a, **k: w)
    backend = faster_whisper.FasterWhisperBackend(device="cpu", compute_type="int8")
    assert backend.health()
    timers[-1].fn()
    assert not w.model.loaded
    assert backend.health() and not w.model.loaded  # asking again must not reload it
