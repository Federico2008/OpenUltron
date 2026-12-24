"""Speech-to-text settings for the desktop orb: models, language, beam, warm-up."""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from concurrent.futures import Executor, Future, ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, BinaryIO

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
    full = model.encode
    model.encode = lambda features: full(fit_window(features))
    return model


def _words(model) -> int:
    return model.hf_tokenizer.get_vocab_size()


WINDOW_MIN, WINDOW_SPARE = 1000, 300  # 10 ms frames


def fit_window(features: np.ndarray) -> np.ndarray:
    """Only as much of Whisper's 30 s window as was said, and a little silence.

    The model studies the whole window however short the sentence is: most of the wait.
    On 70 Italian phone commands (742 words) 10 s windows made 131 mistakes, 30 s ones
    127, in 40% of the time. The spare part must be real silence, not faster-whisper's
    zeros: those are a sound, and Whisper repeats the sentence to fill it.
    """
    used = np.flatnonzero(features.any(axis=tuple(range(features.ndim - 1))))
    said = int(used[-1]) + 1 if len(used) else 0
    width = min(features.shape[-1], max(WINDOW_MIN, said + WINDOW_SPARE))
    out = features[..., :width].copy()
    # Whisper's log-mel scale: silence is 8 powers of ten (here 2) under the loudest
    # point, and never lower than -1.5.
    out[..., said:] = max(float(out[..., :said].max()) - 2, -1.5) if said else -1.5
    return out


def decoding(seconds: float) -> dict[str, Any]:
    """How hard to try on a sentence this long. By itself faster-whisper starts again up
    to five times when it isn't sure, and may write hundreds of words for a noise: the
    slowest of 70 commands took 9.7 s, now 2.6 s, with 134 mistakes instead of 131."""
    return {
        "beam_size": beam_for(seconds),
        "temperature": 0.0,
        "max_new_tokens": min(200, int(24 + 9 * seconds)),
        # Longer clips are read 30 s at a time, and the timestamps say where to go on.
        "without_timestamps": seconds < 28,
    }


@lru_cache(maxsize=1)
def _voice_detector():
    from ultron import light_whisper

    light_whisper.load()
    from faster_whisper.vad import get_vad_model

    return get_vad_model()


def is_speech(audio: np.ndarray, sure: float = 0.35) -> bool:
    """Is somebody speaking at the end of this clip? Loud isn't enough: a game or music
    never stops. (Silero, the detector that comes with faster-whisper: 2 ms.)"""
    try:
        end = audio[len(audio) % 512 :]
        return len(end) > 0 and float(_voice_detector()(end)[-4:].max()) > sure
    except Exception:  # a broken detector must never make Ultron deaf
        log.exception("Voice detector failed")
        return True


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


def clip(source: str | BinaryIO) -> np.ndarray:
    """A sound file as the samples Whisper wants (16 kHz, one channel)."""
    from ultron import light_whisper

    return light_whisper.load().decode_audio(source)


def write_down(audio: np.ndarray, language: str | None = None) -> str:
    """What is said in a recorded clip, as quickly as from the microphone. A clip with
    nobody speaking in it is not studied at all."""
    cfg = stt_config()
    segments, _ = shared_model().transcribe(
        audio,
        language=language or cfg.language,
        vad_filter=True,
        initial_prompt=cfg.hints,
        hotwords=os.environ.get("ULTRON_STT_HOTWORDS", "").strip() or None,
        **decoding(len(audio) / 16000),
    )
    return " ".join(t for seg in segments if (t := seg.text.strip()))


PAUSE_SPECULATE_S = 0.3


class Speculative:
    """Transcribe at the first short pause; reuse it if the phrase ended there."""

    _shared: Executor | None = None
    _shared_lock = threading.Lock()

    def __init__(
        self,
        transcribe: Callable[[np.ndarray], Any],
        executor: Executor | None = None,
        abortable: Callable[[np.ndarray, Callable[[], bool]], Any] | None = None,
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

    @property
    def ready(self) -> Any:
        """What the speculation found, None while there is nothing (yet)."""
        with self._lock:
            fut = self._future
        if fut is None or not fut.done() or fut.cancelled() or fut.exception():
            return None
        return fut.result()

    def tick(self, voice_now: bool, silent_s: float, frames: list) -> None:
        """Per-frame bookkeeping for the listening loop (call once speech started)."""
        if voice_now:
            if self.covered is not None:
                self.on_voice()
        elif silent_s > PAUSE_SPECULATE_S and self.covered is None:
            self.on_pause(np.concatenate(frames).astype(np.float32) / 32768.0)

    def result(self, audio: np.ndarray) -> Any:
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
