"""Speech-to-text settings for the desktop orb: models, language, beam, warm-up."""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np

from ultron import lang, trim

log = logging.getLogger("ultron.stt")

_HINTS_EN = "Ultron, WhatsApp, Gmail, calendar, reminder, YouTube, Chrome."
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


def open_model(name: str, threads: int = 0, like=None):
    """A faster-whisper model on the CPU. *like*: one already open, whose word list
    (~12 MB) it shares when the two are the same."""
    from ultron import light_whisper

    fw = light_whisper.load()
    options = {"device": "cpu", "compute_type": "int8", "cpu_threads": threads}
    try:  # by itself faster-whisper asks the internet for news at every start
        model = fw.WhisperModel(name, local_files_only=True, **options)
    except Exception:  # not downloaded yet, or only in part
        model = fw.WhisperModel(name, **options)
    if like is not None and _words(like) == _words(model):
        model.hf_tokenizer = like.hf_tokenizer
    return model


def _words(model) -> int:
    return model.hf_tokenizer.get_vocab_size()


def warm(model) -> None:
    """Run 1 s of silence through the model so the first real phrase isn't slow."""
    try:
        segs, _ = model.transcribe(
            np.zeros(16000, dtype=np.float32), without_timestamps=True
        )
        list(segs)
    except Exception:
        log.exception("STT warm-up failed")


def idle_seconds() -> float:
    """How long an unused speech model stays in memory; 0 = always."""
    try:
        return max(0.0, float(os.environ.get("ULTRON_STT_IDLE_MIN", "") or 2) * 60)
    except ValueError:
        return 120.0


class IdleModel:
    """A WhisperModel that leaves memory after a quiet while and comes back when used.

    Reloading ``small`` takes under a second, so ``preload()`` when someone starts
    speaking hides it.
    """

    def __init__(self, model, idle_s: float | None = None) -> None:
        self._model = model  # faster-whisper; its .model is the CTranslate2 one
        self._idle_s = idle_seconds() if idle_s is None else idle_s
        self._lock = threading.Lock()
        self._busy = 0
        self._timer: threading.Timer | None = None
        self._loaded = True
        self._enter()  # start the clock: it may never be used
        self._exit()

    def _enter(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            if not self._loaded:
                self._model.model.load_model()
                self._loaded = True
            self._busy += 1

    def _exit(self) -> None:
        with self._lock:
            self._busy -= 1
            if self._busy == 0 and self._idle_s > 0:
                self._timer = threading.Timer(self._idle_s, self._unload)
                self._timer.daemon = True
                self._timer.start()

    def _unload(self) -> None:
        with self._lock:
            # A timer that fired just as someone came in must not take the model away.
            if self._busy or not self._loaded or self._timer is None:
                return
            self._timer = None
            try:
                self._model.model.unload_model()
                self._loaded = False
                log.info("Speech model idle: memory freed")
            except Exception:
                log.exception("Couldn't unload the speech model")
        trim.release()

    def preload(self) -> None:
        """Bring the model back in the background, if it left."""
        if not self._loaded:
            threading.Thread(target=self._touch, daemon=True, name="stt-load").start()

    def _touch(self) -> None:
        try:
            self._enter()
        except Exception:
            log.exception("Couldn't reload the speech model")
        else:
            self._exit()

    def transcribe(self, audio, **kwargs):
        """Like WhisperModel.transcribe; the model stays until the segments are read."""
        self._enter()
        try:
            segments, info = self._model.transcribe(audio, **kwargs)
        except BaseException:
            self._exit()
            raise

        def read():
            try:
                yield from segments
            finally:
                self._exit()

        return read(), info


_shared: IdleModel | None = None
_shared_lock = threading.Lock()


def shared_model() -> IdleModel:
    """The server's one model, for WhatsApp voice notes and the HUD's microphone."""
    global _shared
    with _shared_lock:
        if _shared is None:
            _shared = IdleModel(open_model(stt_config().stt_model))
        return _shared


PAUSE_SPECULATE_S = 0.35


class Speculative:
    """Transcribe at the first short pause; reuse it if the phrase ended there."""

    _shared: Executor | None = None
    _shared_lock = threading.Lock()

    def __init__(
        self,
        transcribe: Callable[[np.ndarray], str],
        executor: Executor | None = None,
        abortable: Callable[[np.ndarray, Callable[[], bool]], str] | None = None,
    ) -> None:
        self._transcribe = transcribe
        # Like `transcribe` but polls should_stop(); used for speculative runs only.
        self._abortable = abortable
        self._gen = 0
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
            gen = self._gen
            if self._abortable is None:
                job = self._transcribe
            else:
                abortable = self._abortable

                def job(a, gen=gen):
                    return abortable(a, lambda: self._gen != gen)

            self._future = self._pool().submit(job, audio)

    def on_voice(self) -> None:
        with self._lock:
            self._gen += 1  # running speculation sees it is stale and stops early
            if self._future is not None:
                self._future.cancel()  # helps when still queued
            self._audio = self._future = None

    @property
    def covered(self) -> np.ndarray | None:
        """Audio the current speculation covers (None if none / invalidated)."""
        with self._lock:
            return self._audio

    def tick(self, voice_now: bool, silent_s: float, frames: list) -> None:
        """Per-frame bookkeeping for the listening loop (call once speech started)."""
        if voice_now:
            if self.covered is not None:
                self.on_voice()
        elif silent_s > PAUSE_SPECULATE_S and self.covered is None:
            self.on_pause(np.concatenate(frames).astype(np.float32) / 32768.0)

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
