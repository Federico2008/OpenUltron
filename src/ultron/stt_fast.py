"""Speech-to-text settings for the desktop orb: models, language, beam, warm-up."""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from ultron import lang

log = logging.getLogger("ultron.stt")

_HINTS_EN = (
    "Ultron, bug bounty, recon, scope, findings, Telegram, Gmail, calendar, "
    "reminder, YouTube, Chrome."
)
_HINTS_IT = (
    "Ultron, WhatsApp, Gmail, calendario, promemoria, YouTube, Chrome, "
    "modalità pilota, Spotify, volume, luminosità."
)


@dataclass(frozen=True)
class SttConfig:
    wake_model: str  # "tiny.en" | "tiny"
    stt_model: str  # "base.en" | "small" (or ULTRON_DESKTOP_STT)
    language: str  # "en" | "it"
    hints: str  # initial_prompt


def stt_config() -> SttConfig:
    override = os.environ.get("ULTRON_DESKTOP_STT", "").strip()
    if lang.current() == "it":
        return SttConfig("tiny", override or "small", "it", _HINTS_IT)
    return SttConfig("tiny.en", override or "base.en", "en", _HINTS_EN)


def beam_for(seconds: float) -> int:
    if lang.current() == "it":
        return 1 if seconds < 2.5 else 3
    return 5


def cpu_threads() -> int:
    import psutil

    return psutil.cpu_count(logical=False) or 2


def warm(model) -> None:
    """Run 1 s of silence through the model so the first real phrase isn't slow."""
    try:
        segs, _ = model.transcribe(
            np.zeros(16000, dtype=np.float32), without_timestamps=True
        )
        list(segs)
    except Exception:
        log.exception("STT warm-up failed")


PAUSE_SPECULATE_S = 0.35


class Speculative:
    """Transcribe at the first short pause; reuse it if the phrase ended there."""

    _shared: Executor | None = None
    _shared_lock = threading.Lock()

    def __init__(
        self,
        transcribe: Callable[[np.ndarray], str],
        executor: Executor | None = None,
    ) -> None:
        self._transcribe = transcribe
        self._executor = executor
        self._lock = threading.Lock()
        self._audio: np.ndarray | None = None
        self._future: Future | None = None

    def _pool(self) -> Executor:
        if self._executor is not None:
            return self._executor
        with Speculative._shared_lock:
            if Speculative._shared is None:
                Speculative._shared = ThreadPoolExecutor(
                    max_workers=1, thread_name_prefix="stt-spec"
                )
            return Speculative._shared

    def on_pause(self, audio: np.ndarray) -> None:
        with self._lock:
            self._audio = audio
            self._future = self._pool().submit(self._transcribe, audio)

    def on_voice(self) -> None:
        with self._lock:
            self._audio = self._future = None

    def result(self, audio: np.ndarray) -> str:
        with self._lock:
            spec, fut = self._audio, self._future
        if (
            fut is not None
            and spec is not None
            and (
                spec is audio
                or (len(spec) == len(audio) and np.array_equal(spec, audio))
            )
        ):
            try:
                return fut.result()
            except Exception:
                log.exception("Speculative transcription failed; redoing")
        return self._transcribe(audio)
