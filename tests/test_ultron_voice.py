"""Ultron's voice is heard while it is still being downloaded."""

from __future__ import annotations

import io

import numpy as np
import pytest

from ultron import ultron_voice

sf = pytest.importorskip("soundfile")
if "MP3" not in sf.available_formats():
    pytest.skip("this libsndfile can't write MP3", allow_module_level=True)

RATE = 24000


def _speech(*parts: tuple[float, float]) -> np.ndarray:
    """(seconds, loudness) stretches of something like a voice."""
    out = []
    for seconds, loud in parts:
        t = np.arange(int(seconds * RATE)) / RATE
        wave = np.sin(2 * np.pi * 140 * t) + 0.5 * np.sin(2 * np.pi * 420 * t)
        out.append(loud * wave * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t)))
    return np.concatenate(out).astype(np.float32)


def _mp3(x: np.ndarray) -> bytes:
    out = io.BytesIO()
    how = {"bitrate_mode": "CONSTANT", "compression_level": 0.9}
    sf.write(out, x, RATE, format="MP3", **how)
    return out.getvalue()


def _chunks(data: bytes, n: int = 720) -> list[bytes]:
    return [data[i : i + n] for i in range(0, len(data), n)]


TALK = [(0.1, 0), (0.9, 0.4), (0.15, 0), (1.4, 0.5), (0.12, 0), (0.8, 0.4), (0.8, 0)]


def test_the_pieces_are_the_whole_sentence(monkeypatch):
    monkeypatch.delenv("ULTRON_FX", raising=False)
    mp3 = _mp3(_speech(*TALK))
    got = [x for x, _ in ultron_voice.pieces(_chunks(mp3))]
    assert len(got) > 1
    y = np.concatenate(got)
    x, _ = ultron_voice._decode(mp3)
    loud = np.flatnonzero(np.abs(x) > ultron_voice.SILENCE)
    first, last = loud[0] - RATE // 100, loud[-1] + int(RATE * ultron_voice.TAIL_S)
    whole = ultron_voice._effect(x[first:last], RATE, 1.0)
    assert len(y) == len(whole)
    assert np.corrcoef(y, whole)[0, 1] > 0.999
    assert np.abs(y).max() <= 0.98
    # No click where two pieces meet.
    step = np.abs(np.diff(y)).max() / np.abs(y).max()
    assert step < 1.2 * np.abs(np.diff(whole)).max() / np.abs(whole).max()


def test_the_first_piece_does_not_wait_for_the_rest():
    came = []

    def arriving():
        for chunk in _chunks(_mp3(_speech(*TALK))):
            came.append(chunk)
            yield chunk

    next(ultron_voice.pieces(arriving()))
    assert sum(map(len, came)) < 8000  # of ~25 000 bytes


def test_silence_and_nothing_say_nothing():
    assert list(ultron_voice.pieces([])) == []
    assert list(ultron_voice.pieces(_chunks(_mp3(_speech((2, 0)))))) == []


def test_short_lines_are_kept(monkeypatch):
    calls = []

    def arriving(text, voice):
        calls.append(text)
        yield from _chunks(_mp3(_speech((0.1, 0), (0.6, 0.4), (0.3, 0))))

    monkeypatch.setattr(ultron_voice, "_arriving", arriving)
    monkeypatch.setattr(ultron_voice, "_KEPT", type(ultron_voice._KEPT)())
    first = list(ultron_voice.stream("Sì, Federico?"))
    again = list(ultron_voice.stream("Sì, Federico?"))
    assert calls == ["Sì, Federico?"] and len(first) == len(again) == 1
    long = "Una frase lunga che non si ripete quasi mai uguale, e che non va tenuta."
    list(ultron_voice.stream(long))
    list(ultron_voice.stream(long))
    assert calls.count(long) == 2


def test_an_error_is_told(monkeypatch):
    async def download(text, voice, put):
        put(OSError("no internet"))

    monkeypatch.setattr(ultron_voice, "_download", download)
    with pytest.raises(OSError, match="no internet"):
        list(ultron_voice.stream("Ciao a tutti, bella gente."))


def test_the_installed_voice_library_takes_our_options(monkeypatch):
    """edge-tts refuses an option it does not know: every sentence would then fail."""
    import edge_tts

    async def sound(self):  # noqa: ANN001, ANN202
        yield {"type": "audio", "data": b"mp3"}

    monkeypatch.setattr(edge_tts.Communicate, "stream", sound)
    assert list(ultron_voice._arriving("Fatto.", "it-IT-DiegoNeural")) == [b"mp3"]


@pytest.mark.parametrize("text", ["...", " — ", "", "🤖"])
def test_no_words_need_no_internet(monkeypatch, text):
    monkeypatch.setattr(ultron_voice, "_arriving", lambda *a: pytest.fail("asked"))
    assert list(ultron_voice.stream(text)) == []
