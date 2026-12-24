import threading
from concurrent.futures import Executor, Future, ThreadPoolExecutor

import numpy as np

from ultron.stt_fast import PAUSE_SPECULATE_S, Speculative


class ImmediateExecutor(Executor):
    def submit(self, fn, /, *args, **kwargs):
        f = Future()
        try:
            f.set_result(fn(*args, **kwargs))
        except Exception as e:
            f.set_exception(e)
        return f


def test_reuses_speculation_when_no_more_speech():
    calls = []
    s = Speculative(
        lambda a: calls.append(len(a)) or "ciao", executor=ImmediateExecutor()
    )
    a = np.zeros(16000, np.float32)
    s.on_pause(a)
    assert s.result(a) == "ciao" and calls == [16000]


def test_discards_speculation_after_voice():
    calls = []
    s = Speculative(
        lambda a: calls.append(len(a)) or str(len(a)), executor=ImmediateExecutor()
    )
    s.on_pause(np.zeros(8000, np.float32))
    s.on_voice()
    assert s.result(np.zeros(16000, np.float32)) == "16000" and calls == [8000, 16000]


def test_exception_falls_back_to_scratch():
    n = []

    def tr(a):
        n.append(1)
        if len(n) == 1:
            raise RuntimeError("boom")
        return "ok"

    s = Speculative(tr, executor=ImmediateExecutor())
    a = np.zeros(100, np.float32)
    s.on_pause(a)
    assert s.result(a) == "ok" and len(n) == 2


def test_waits_for_pending_speculation_and_reuses():
    gate, calls = threading.Event(), []

    def tr(a):
        calls.append(1)
        gate.wait(5)
        return "lento"

    pool = ThreadPoolExecutor(max_workers=1)
    s = Speculative(tr, executor=pool)
    a = np.zeros(100, np.float32)
    s.on_pause(a)
    out = []
    t = threading.Thread(target=lambda: out.append(s.result(a.copy())))
    t.start()
    t.join(0.2)
    assert t.is_alive()  # still waiting on the speculation
    gate.set()
    t.join(5)
    pool.shutdown()
    assert out == ["lento"] and calls == [1]


def test_same_length_different_audio_from_scratch():
    calls = []
    s = Speculative(
        lambda a: calls.append(float(a[0])) or "x", executor=ImmediateExecutor()
    )
    s.on_pause(np.zeros(100, np.float32))
    assert s.result(np.ones(100, np.float32)) == "x" and calls == [0.0, 1.0]


def test_default_executor_is_shared():
    s1, s2 = Speculative(lambda a: "a"), Speculative(lambda a: "b")
    assert s1._pool() is s2._pool()


def test_on_voice_cancels_queued_future():
    gate = threading.Event()
    pool = ThreadPoolExecutor(max_workers=1)
    s = Speculative(lambda a: gate.wait(5) or "x", executor=pool)
    s.on_pause(np.zeros(10, np.float32))  # occupies the worker
    s.on_pause(np.zeros(20, np.float32))  # queued behind it
    queued = s._future
    s.on_voice()
    assert queued.cancelled()
    gate.set()
    pool.shutdown()


def test_stale_running_speculation_stops_early():
    started, gate, done = threading.Event(), threading.Event(), []

    def abortable(a, should_stop):
        started.set()
        gate.wait(5)
        for i in range(5):
            if should_stop():
                done.append(i)
                return "partial"
        done.append(5)
        return "full"

    pool = ThreadPoolExecutor(max_workers=1)
    s = Speculative(lambda a: "scratch", executor=pool, abortable=abortable)
    s.on_pause(np.zeros(10, np.float32))
    started.wait(5)
    s.on_voice()
    gate.set()
    pool.shutdown(wait=True)
    assert done == [0]


def test_fresh_speculation_not_stopped():
    s = Speculative(
        lambda a: "scratch",
        executor=ImmediateExecutor(),
        abortable=lambda a, stop: "full" if not stop() else "partial",
    )
    a = np.zeros(10, np.float32)
    s.on_pause(a)
    assert s.result(a) == "full"


def test_tick_wiring():
    calls = []
    s = Speculative(lambda a: calls.append(len(a)) or "t", executor=ImmediateExecutor())
    frames = [np.full(100, 1000, np.int16)]
    s.tick(True, 0.0, frames)  # speaking
    s.tick(False, 0.2, frames)  # short silence: nothing
    assert calls == [] and s.covered is None
    s.tick(False, 0.4, frames)
    s.tick(False, 0.6, frames)  # same pause: no resubmit
    assert calls == [100]
    covered = s.covered
    assert s.result(covered) == "t" and calls == [100]
    s.tick(True, 0.0, frames)  # voice back
    assert s.covered is None
    frames.append(np.full(50, 1000, np.int16))
    s.tick(False, 0.5, frames)
    assert calls == [100, 150]


def test_only_the_part_with_sound_goes_to_the_encoder():
    from ultron.stt_fast import WINDOW_MIN, fit_window

    mel = np.zeros((80, 3000), np.float32)
    mel[:, :1500] = 1.0  # 15 s of sound, then faster-whisper's zeros
    out = fit_window(mel)
    assert out.shape == (80, 1800)
    assert (out[:, :1500] == 1).all()
    assert (out[:, 1500:] == -1).all()  # real silence, not zeros: those repeat words
    mel[:, 200:] = 0
    assert fit_window(mel).shape == (80, WINDOW_MIN)
    full = np.ones((80, 3000), np.float32)
    assert fit_window(full).shape == (80, 3000)


def test_no_second_tries_and_no_endless_text():
    from ultron.stt_fast import decoding

    short, long = decoding(3), decoding(40)
    assert short["temperature"] == 0.0 and short["max_new_tokens"] == 51
    assert short["without_timestamps"]
    # Whisper reads long clips 30 s at a time and needs the timestamps to go on.
    assert not long["without_timestamps"] and long["max_new_tokens"] <= 224


def test_what_was_understood_is_there_before_the_silence_ends():
    from concurrent.futures import ThreadPoolExecutor

    pool = ThreadPoolExecutor(1)
    spec = Speculative(lambda a: "ciao", executor=pool)
    assert spec.ready is None
    spec.tick(False, PAUSE_SPECULATE_S + 0.01, [np.zeros(1280, np.int16)])
    pool.shutdown(wait=True)
    assert spec.ready == "ciao"
    spec.on_voice()
    assert spec.ready is None


def test_a_broken_voice_detector_does_not_make_ultron_deaf(monkeypatch):
    from ultron import stt_fast

    monkeypatch.setattr(stt_fast, "_voice_detector", lambda: 1 / 0)
    assert stt_fast.is_speech(np.zeros(12800, np.float32))
