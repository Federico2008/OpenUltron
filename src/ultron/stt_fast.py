"""Speech-to-text settings for the desktop orb: models, language, beam, warm-up."""

from __future__ import annotations

import logging
import os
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
