"""Ultron's voice: a deep Edge neural voice plus a metallic, layered effect.

Used by the desktop app and the HUD (/v1/ultron/speak).
ponytail: plain numpy filters (comb + doubling + ring mod), no DSP library: scipy was
~65 MB in both the app and the server for two short formulas.
Tune with ULTRON_VOICE / ULTRON_PITCH / ULTRON_FX (0 = clean, 1 = default, 2 = heavy).
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import queue
import threading
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator
from typing import Any

import numpy as np

from ultron import lang

log = logging.getLogger("ultron.voice")


def default_voice() -> str:
    """Read at synthesis time: ULTRON_LANGUAGE may be loaded after import."""
    if v := os.environ.get("ULTRON_VOICE"):
        return v
    return "it-IT-DiegoNeural" if lang.current() == "it" else "en-US-ChristopherNeural"


PITCH = os.environ.get("ULTRON_PITCH", "-12Hz")
RATE = os.environ.get("ULTRON_RATE", "-6%")


def _comb(x: np.ndarray, d: int, feedback: float) -> np.ndarray:
    """y[n] = x[n] + feedback * y[n - d], a block of d samples at a time."""
    y = x.astype(np.float64)
    for i in range(d, len(y), d):
        y[i : i + d] += feedback * y[i - d : i][: len(y) - i]
    return y


def _lowpass(x: np.ndarray, cutoff: float, sr: int) -> np.ndarray:
    """2nd-order Butterworth low-pass (scipy's butter(2, ...) + lfilter)."""
    w = np.tan(np.pi * cutoff / sr)
    norm = 1 + np.sqrt(2) * w + w * w
    b = float(w * w / norm)
    a1, a2 = float(2 * (w * w - 1) / norm), float((1 - np.sqrt(2) * w + w * w) / norm)
    padded = np.concatenate([np.zeros(2), x.astype(np.float64)])
    fed = (b * (padded[2:] + 2 * padded[1:-1] + padded[:-2])).tolist()
    y1 = y2 = 0.0
    for i, v in enumerate(
        fed
    ):  # recursive, so a plain loop: a few ms per second of voice
        y1, y2 = v - a1 * y1 - a2 * y2, y1
        fed[i] = y1
    return np.array(fed)


def _effect(x: np.ndarray, sr: int, k: float) -> np.ndarray:
    """Metallic resonance + a second, slightly late voice + a faint digital buzz. What
    comes out at any moment depends only on what came before it."""
    d = int(sr * 0.0085)  # ~118 Hz comb = hollow metal-mask ring
    comb = _comb(x, d, 0.5)
    late = np.concatenate([np.zeros(int(sr * 0.021), np.float32), x])[
        : len(x)
    ]  # layered "many voices"
    low = _lowpass(x, 260, sr)
    t = np.arange(len(x)) / sr
    ring = x * np.sin(2 * np.pi * 46 * t)
    return x + k * (0.32 * comb + 0.28 * late + 0.55 * low + 0.12 * ring)


def fx(audio: np.ndarray, sr: int, amount: float | None = None) -> np.ndarray:
    """The effect on a whole clip, as loud as it can be."""
    k = float(os.environ.get("ULTRON_FX", "1")) if amount is None else amount
    x = audio.mean(axis=1) if audio.ndim > 1 else audio
    x = x.astype(np.float32)
    if k <= 0:
        return x
    y = _effect(x, sr, k)
    peak = float(np.max(np.abs(y), initial=0)) or 1.0
    return (y / peak * 0.9).astype(np.float32)


# -- the voice while it downloads ----------------------------------------------------

Piece = tuple[np.ndarray, int]  # mono float32 sound, sample rate

FIRST_BYTES = 4800  # 0.8 s of Edge's 48 kbit/s MP3: enough to start speaking
SILENCE = 0.01  # quieter than this is not the voice
TAIL_S = 0.18  # silence kept after a sentence; Edge sends ~0.8 s of it


def _decode(mp3: bytes) -> Piece:
    import soundfile as sf

    x, sr = sf.read(io.BytesIO(mp3), dtype="float32")
    return (x.mean(axis=1) if x.ndim > 1 else x), sr


def _quiet_cut(x: np.ndarray, sr: int) -> int:
    """Where to cut sound that goes on: the quietest 10 ms near its end. The last
    50 ms are left out, the decoder finishes them with the bytes still to come."""
    n = sr // 100
    end = len(x) - sr // 20
    start = max(0, end - sr // 4)
    count = (end - start) // n
    if count < 1:
        return max(0, end)
    frames = x[start : start + count * n].reshape(count, n)
    return start + int(np.abs(frames).mean(axis=1).argmin()) * n + n // 2


class _Level:
    """One loudness for the pieces of a sentence: it can only go down, and gently."""

    def __init__(self) -> None:
        self.gain = 0.0

    def __call__(self, y: np.ndarray, sr: int, last: bool) -> np.ndarray:
        peak = float(np.max(np.abs(y), initial=0)) or 1.0
        if not self.gain:  # louder words may follow: leave them some room
            self.gain = 0.9 / (peak if last else peak * 1.2)
            return y * self.gain
        old, self.gain = self.gain, min(self.gain, 0.9 / peak)
        ramp = np.full(len(y), self.gain)
        n = min(len(y), sr // 50)
        ramp[:n] = np.linspace(old, self.gain, n, endpoint=False)
        return np.clip(y * ramp, -0.98, 0.98)


def pieces(mp3: Iterable[bytes]) -> Iterator[Piece]:
    """An MP3 as it arrives -> stretches of sound with the effect, the first as soon as
    there is something to hear, without the silence around the words."""
    k = float(os.environ.get("ULTRON_FX", "1"))
    level = _Level()
    data, want, begin, done, sr = b"", FIRST_BYTES, -1, 0, 0

    def cut(x: np.ndarray, end: int, last: bool) -> Piece:
        y = _effect(x[begin:end], sr, k) if k > 0 else x[begin:end]
        return level(y[done - begin :], sr, last).astype(np.float32), sr

    for chunk in mp3:
        data += chunk
        if len(data) < want:
            continue
        want = 2 * len(data)
        x, sr = _decode(data)
        x = x[: _quiet_cut(x, sr)]
        loud = np.flatnonzero(np.abs(x) > SILENCE)
        if not len(loud):
            want = len(data) + FIRST_BYTES // 4
            continue
        if begin < 0:
            begin = done = max(0, int(loud[0]) - sr // 100)
        # Silence waits for what comes next: words, or the end of the sentence.
        end = min(len(x), int(loud[-1]) + sr // 100)
        if end - done > sr // 4:
            yield cut(x, end, False)
            done = end
    if not data:
        return
    x, sr = _decode(data)
    loud = np.flatnonzero(np.abs(x) > SILENCE)
    if not len(loud):
        return
    if begin < 0:
        begin = done = max(0, int(loud[0]) - sr // 100)
    end = min(len(x), int(loud[-1]) + int(sr * TAIL_S))
    if end > done:
        yield cut(x, end, True)


# -- Edge's voices -------------------------------------------------------------------

# Short lines Ultron says over and over ("Sì, Federico?", "Fatto.") are kept: said again
# at once, and the same as before. ~100 KB each.
_KEPT: OrderedDict[tuple[str, str], list[Piece]] = OrderedDict()
KEEP_LINES, KEEP_CHARS = 24, 60

_loop: asyncio.AbstractEventLoop | None = None
_loop_lock = threading.Lock()


def _online() -> asyncio.AbstractEventLoop:
    """The thread that downloads voices: one, instead of one for each sentence."""
    global _loop
    with _loop_lock:
        if _loop is None:
            _loop = asyncio.new_event_loop()
            threading.Thread(
                target=_loop.run_forever, name="ultron-voice-net", daemon=True
            ).start()
        return _loop


async def _download(text: str, voice: str, put: Callable[[Any], None]) -> None:
    """Edge TTS into *put*: MP3 bytes, then None, or the error."""
    import edge_tts

    try:
        # A dead connection must reach the offline voice soon, not after a minute.
        line = edge_tts.Communicate(
            text,
            voice,
            rate=RATE,
            pitch=PITCH,
            connect_timeout=5,
            receive_timeout=10,
            retry_delay=0.2,
        )
        async for chunk in line.stream():
            if chunk["type"] == "audio":
                put(chunk["data"])
        put(None)
    except Exception as exc:
        put(exc)


def _arriving(text: str, voice: str) -> Iterator[bytes]:
    got: queue.SimpleQueue = queue.SimpleQueue()
    job = asyncio.run_coroutine_threadsafe(_download(text, voice, got.put), _online())
    try:
        while (item := got.get()) is not None:
            if isinstance(item, Exception):
                raise item
            yield item
    finally:
        job.cancel()  # cut off half way: stop downloading


def stream(text: str, voice: str | None = None) -> Iterator[Piece]:
    """Text -> pieces of speech with the Ultron effect, each as soon as it is there.
    Needs internet (Edge TTS)."""
    if not any(c.isalnum() for c in text):  # "...": Edge would only answer an error
        return
    key = (voice or default_voice(), text)
    if kept := _KEPT.get(key):
        _KEPT.move_to_end(key)
        yield from kept
        return
    said = []
    for piece in pieces(_arriving(text, key[0])):
        said.append(piece)
        yield piece
    if said and len(text) <= KEEP_CHARS:
        _KEPT[key] = said
        while len(_KEPT) > KEEP_LINES:
            _KEPT.popitem(last=False)


def pcm16(x: np.ndarray) -> bytes:
    """What the HUD plays: 16 bit samples, half the size of floats."""
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


def warm(*lines: str) -> None:
    """In the background: import the voice libraries, so the first reply isn't late, and
    fetch the *lines* that are said most."""

    def load() -> None:
        import edge_tts  # noqa: F401
        import soundfile  # noqa: F401

        for line in lines:
            try:
                for _ in stream(line):
                    pass
            except Exception as exc:  # no internet: later, when needed
                log.info("Voice not reachable yet: %s", type(exc).__name__)
                return

    threading.Thread(target=load, name="ultron-voice-warm", daemon=True).start()
