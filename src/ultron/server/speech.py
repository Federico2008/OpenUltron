"""Speech-to-text for the HUD's microphone, on this PC."""

from __future__ import annotations

import asyncio
import io
import logging
from concurrent.futures import ThreadPoolExecutor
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


def transcribe(data: bytes, language: str | None) -> dict[str, Any]:
    """The words of a clip, unless another voice than the owner's says them. The model
    loads now and leaves memory by itself."""
    from ultron import stt_fast, voice_id

    audio = stt_fast.clip(io.BytesIO(data))
    if not voice_id.active():
        return {"text": stt_fast.write_down(audio, language)}
    # Whose voice it is is checked while the words are read, not before.
    with ThreadPoolExecutor(1, "voice-id") as pool:
        owner = pool.submit(voice_id.is_owner, audio)
        text = stt_fast.write_down(audio, language)
        if not owner.result():
            return {"text": "", "ignored": "not the owner's voice"}
    return {"text": text}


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

    language = str(form.get("language") or "") or lang.current()
    try:
        said = await asyncio.to_thread(transcribe, data, language)
    except Exception as exc:
        logger.exception("Speech transcription failed")
        raise HTTPException(
            status_code=500, detail=f"Speech transcription failed: {exc}"
        ) from exc
    return {"language": language, **said}


@speech_router.get("/health")
async def speech_health() -> dict[str, Any]:
    """Is this Ultron, can it transcribe, and which language and name does it use?"""
    return {
        "available": available(),
        "language": lang.current(),
        "user_name": lang.user_name(),
    }


__all__ = ["speech_router"]
