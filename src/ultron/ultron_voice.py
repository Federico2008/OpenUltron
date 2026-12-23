"""Ultron's voice: a deep Edge neural voice plus a metallic, layered effect.

Used by the desktop app, the HUD (/v1/ultron/speak) and Telegram voice notes.
ponytail: plain numpy filters (comb + doubling + ring mod), no DSP library: scipy was
~65 MB in both the app and the server for two short formulas.
Tune with ULTRON_VOICE / ULTRON_PITCH / ULTRON_FX (0 = clean, 1 = default, 2 = heavy).
"""

from __future__ import annotations

import asyncio
import io
import os
import re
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
# Hindi (Devanagari) read by an English voice comes out mangled: it gets a Hindi voice
# (English mode only: with Italian, Hindi detection would misfire on Italian words).
HINDI_VOICE = os.environ.get("ULTRON_HINDI_VOICE", "hi-IN-MadhurNeural")
# Hindi in Latin letters ("haan sir, koi aur baat") too: the model often writes it that
# way, and the Hindi voice reads it far better (Whisper check: 0.97 vs 0.78 match).
# ponytail: a word list, not a language model; grow it from what Ultron actually says.
_HINGLISH = set(
    "hai hain tha thi nahi nahin kya kyun kyon haan aur toh bhi abhi kuch koi baat kar karo "
    "karna karenge karunga raha rahi rahe gaya gayi bolo batao theek thik accha acha aap tum "
    "mujhe aapka aapki aapko kaise kaisa kab kahan yeh woh mein ka ki ke ko se ne lekin "
    "kyunki bahut zyada thoda thodi chahiye sakta sakte hoga hogi baad pehle aaj kal".split()
)


def is_hindi(text: str) -> bool:
    """Devanagari, or mostly Hindi words written in Latin letters."""
    if re.search("[\u0900-\u097f]", text):
        return True
    words = re.findall(r"[a-z]+", text.lower())
    hits = sum(w in _HINGLISH for w in words)
    return hits >= 2 and hits >= 0.25 * len(words)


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
    """Text -> (mono float32 audio with the Ultron effect, sample rate). Needs internet (Edge TTS)."""
    import edge_tts
    import soundfile as sf

    async def grab() -> bytes:
        buf = b""
        async for chunk in edge_tts.Communicate(
            text,
            HINDI_VOICE
            if lang.current() == "en" and is_hindi(text)
            else voice or default_voice(),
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


if __name__ == "__main__":
    import sys

    sr = 24000
    tone = np.sin(2 * np.pi * 220 * np.arange(sr) / sr).astype(np.float32) * 0.5
    y = fx(tone, sr)
    assert (
        y.shape == tone.shape and np.max(np.abs(y)) <= 0.91 and not np.allclose(y, tone)
    )
    assert np.allclose(fx(tone, sr, 0), tone)
    assert is_hindi("Haan, sir, Vishal sir ne kiya hai. Koi aur baat?")
    assert is_hindi(
        "Aaj Hyderabad mein clear sky hai, temperature 23.7°C aur feels like 24.9°C."
    )
    assert is_hindi("नमस्ते सर")
    assert not is_hindi("It's 12:26 AM. Your latest email is from GitHub.")
    assert not is_hindi("Open my email and read the latest message to me.")
    print("ultron fx ok")
    if len(sys.argv) > 1:  # python -m ultron.ultron_voice out.wav "text"
        a, r = synth(
            sys.argv[2] if len(sys.argv) > 2 else "I am Ultron. How can I help, sir?"
        )
        open(sys.argv[1], "wb").write(wav_bytes(a, r))
        print("wrote", sys.argv[1])
