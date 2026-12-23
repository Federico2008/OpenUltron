"""Ultron's voice: a deep Edge neural voice plus a metallic, layered effect.

Used by the desktop app and the HUD (/v1/ultron/speak).
ponytail: plain numpy filters (comb + doubling + ring mod), no DSP library: scipy was
~65 MB in both the app and the server for two short formulas.
Tune with ULTRON_VOICE / ULTRON_PITCH / ULTRON_FX (0 = clean, 1 = default, 2 = heavy).
"""

from __future__ import annotations

import asyncio
import io
import os
import threading

import numpy as np

from ultron import lang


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


def fx(audio: np.ndarray, sr: int, amount: float | None = None) -> np.ndarray:
    """Metallic resonance + a second, slightly late voice + a faint digital buzz."""
    k = float(os.environ.get("ULTRON_FX", "1")) if amount is None else amount
    x = audio.mean(axis=1) if audio.ndim > 1 else audio
    x = x.astype(np.float32)
    if k <= 0:
        return x
    d = int(sr * 0.0085)  # ~118 Hz comb = hollow metal-mask ring
    comb = _comb(x, d, 0.5)
    late = np.concatenate([np.zeros(int(sr * 0.021), np.float32), x])[
        : len(x)
    ]  # layered "many voices"
    low = _lowpass(x, 260, sr)
    t = np.arange(len(x)) / sr
    ring = x * np.sin(2 * np.pi * 46 * t)
    y = x + k * (0.32 * comb + 0.28 * late + 0.55 * low + 0.12 * ring)
    peak = float(np.max(np.abs(y))) or 1.0
    return (y / peak * 0.9).astype(np.float32)


def warm() -> None:
    """Import the voice libraries in the background so the first reply isn't late."""

    def load() -> None:
        import edge_tts  # noqa: F401
        import soundfile  # noqa: F401

    threading.Thread(target=load, name="ultron-voice-warm", daemon=True).start()


def synth(text: str, voice: str | None = None) -> tuple[np.ndarray, int]:
    """Text -> (mono float32 audio with the Ultron effect, sample rate).
    Needs internet (Edge TTS)."""
    import edge_tts
    import soundfile as sf

    async def grab() -> bytes:
        buf = b""
        async for chunk in edge_tts.Communicate(
            text,
            voice or default_voice(),
            rate=RATE,
            pitch=PITCH,
        ).stream():
            if chunk["type"] == "audio":
                buf += chunk["data"]
        return buf

    data, sr = sf.read(io.BytesIO(asyncio.run(grab())), dtype="float32")
    return fx(data, sr), sr


def wav_bytes(
    audio: np.ndarray, sr: int, fmt: str = "WAV", subtype: str | None = None
) -> bytes:
    import soundfile as sf

    out = io.BytesIO()
    sf.write(out, audio, sr, format=fmt, subtype=subtype)
    return out.getvalue()
