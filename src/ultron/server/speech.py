"""Speech-to-text for the HUD's microphone, on this PC."""

from __future__ import annotations

import asyncio
import io
import logging
import os
from importlib.util import find_spec
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from ultron import lang

logger = logging.getLogger(__name__)

# Keep uploaded audio bounded before passing it to the decoder.
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
# Allow room for multipart boundaries and the small language form field.
_MULTIPART_OVERHEAD_BYTES = 64 * 1024

speech_router = APIRouter(prefix="/v1/speech")


def available() -> bool:
    return find_spec("faster_whisper") is not None


def transcribe(audio: Any, language: str | None) -> tuple[str, str]:
    """(text, language) of a clip. The model loads now and leaves memory by itself."""
    from ultron import stt_fast

    cfg = stt_fast.stt_config()
    model = stt_fast.shared_model()
    segments, info = model.transcribe(
        audio,
        language=language or cfg.language,
        initial_prompt=cfg.hints,
        hotwords=os.environ.get("ULTRON_STT_HOTWORDS", "").strip() or None,
        beam_size=1,
    )
    return "".join(seg.text for seg in segments).strip(), info.language


def _too_big() -> HTTPException:
    return HTTPException(
        status_code=413, detail=f"Audio upload exceeds {MAX_UPLOAD_BYTES} bytes"
    )


@speech_router.post("/transcribe")
async def transcribe_speech(request: Request) -> dict[str, Any]:
    """Uploaded audio (multipart "file") -> text."""
    from ultron.server.ultron_brain import _check

    _check(request)
    if not available():
        raise HTTPException(status_code=501, detail="faster-whisper is not installed")
    length = request.headers.get("content-length", "0")
    if not length.isdigit():
        raise HTTPException(status_code=400, detail="Invalid Content-Length")
    if int(length) > MAX_UPLOAD_BYTES + _MULTIPART_OVERHEAD_BYTES:
        raise _too_big()
    form = await request.form()
    upload = form.get("file")
    if upload is None or isinstance(upload, str):
        raise HTTPException(status_code=400, detail="Missing 'file' field")
    data = await upload.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise _too_big()

    from ultron import voice_id

    try:
        if voice_id.active():  # learned the owner's voice: ignore anyone else
            from ultron import light_whisper

            decode = light_whisper.load().decode_audio
            clip = await asyncio.to_thread(decode, io.BytesIO(data))
            if not await asyncio.to_thread(voice_id.is_owner, clip):
                return {"text": "", "ignored": "not the owner's voice"}
        text, language = await asyncio.to_thread(
            transcribe, io.BytesIO(data), str(form.get("language") or "") or None
        )
    except Exception as exc:
        logger.exception("Speech transcription failed")
        raise HTTPException(
            status_code=500, detail=f"Speech transcription failed: {exc}"
        ) from exc
    return {"text": text, "language": language}


@speech_router.get("/health")
async def speech_health() -> dict[str, Any]:
    """Is this Ultron, can it transcribe, and which language and name does it use?"""
    return {
        "available": available(),
        "language": lang.current(),
        "user_name": lang.user_name(),
    }


__all__ = ["speech_router"]
