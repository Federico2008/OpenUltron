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
    encode = None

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
    [(None, 120), ("", 120), ("10", 600), ("0", 0), ("-1", 0), ("boh", 120)],
)
def test_idle_minutes(monkeypatch, value, seconds):
    monkeypatch.delenv("ULTRON_STT_IDLE_MIN", raising=False)
    if value is not None:
        monkeypatch.setenv("ULTRON_STT_IDLE_MIN", value)
    assert stt_fast.idle_seconds() == seconds


def test_zero_keeps_it_loaded(timers):
    stt_fast.IdleModel(FakeWhisper(), idle_s=0)
    assert timers == []


def test_the_server_has_one_model_and_it_leaves_too(timers, monkeypatch):
    from types import SimpleNamespace

    from ultron import light_whisper

    made = []

    def whisper(name, **kw):
        made.append(name)
        return FakeWhisper()

    monkeypatch.setattr(
        light_whisper, "load", lambda: SimpleNamespace(WhisperModel=whisper)
    )
    monkeypatch.setattr(stt_fast, "_shared", None)
    m = stt_fast.shared_model()
    assert stt_fast.shared_model() is m and len(made) == 1
    timers[-1].fn()
    assert not m._model.model.loaded


def test_memory_goes_back_to_windows_after_a_model_leaves(timers, monkeypatch):
    released = []
    monkeypatch.setattr(stt_fast.trim, "release", lambda: released.append(1))
    stt_fast.IdleModel(FakeWhisper(), idle_s=300)
    assert released == []
    timers[-1].fn()
    assert released == [1]


class Opened:
    """Stands in for faster_whisper.WhisperModel."""

    encode = None
    on_disk = {"tiny", "small"}
    words = {"tiny": 10, "small": 10, "large-v3": 11}

    def __init__(self, name, local_files_only=False, **kw):
        if local_files_only and name not in self.on_disk:
            raise RuntimeError("Unable to open file 'model.bin'")
        self.local = local_files_only
        size = self.words[name]
        self.hf_tokenizer = type("T", (), {"get_vocab_size": lambda _s: size})()


def test_models_open_from_disk_and_share_the_word_list(monkeypatch):
    from types import SimpleNamespace

    from ultron import light_whisper

    monkeypatch.setattr(
        light_whisper, "load", lambda: SimpleNamespace(WhisperModel=Opened)
    )
    tiny = stt_fast.open_model("tiny")
    small = stt_fast.open_model("small", like=tiny)
    assert tiny.local and small.hf_tokenizer is tiny.hf_tokenizer
    large = stt_fast.open_model("large-v3", like=tiny)  # not on disk, other words
    assert not large.local and large.hf_tokenizer is not tiny.hf_tokenizer
