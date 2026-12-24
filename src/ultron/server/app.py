"""Ultron's local server: the brain, the HUD's API and what runs beside them."""

from __future__ import annotations

import logging
import threading

from fastapi import FastAPI

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    """The API. It loads nothing it doesn't need: tools import on first use."""
    from ultron import local_only
    from ultron.server.middleware import security_headers
    from ultron.server.speech import speech_router
    from ultron.server.ultron_brain import ultron_router

    app = FastAPI(title="Ultron", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(ultron_router)
    app.include_router(speech_router)
    app.add_middleware(security_headers)
    app.add_middleware(local_only.guard)  # the outermost: it answers for every route
    return app


def start_helpers() -> None:
    """What runs beside the API: voice, app usage, WhatsApp, reminders."""
    from ultron import trim, ultron_voice, whatsapp_link
    from ultron.server import app_tracker, assistant_tools, ultron_brain

    ultron_voice.warm()  # first spoken reply otherwise waits on the imports
    threading.Thread(target=ultron_brain.get_ready, name="ready", daemon=True).start()
    app_tracker.start()  # Windows app-usage sampler (app names only, local DB)
    # Before the scheduler: its first pass sends the reminders that came due while
    # the PC was off, and WhatsApp must already be there to take them.
    try:
        whatsapp_link.start()  # only if ULTRON_WHATSAPP=on; never blocks the server
    except Exception:
        logger.warning("WhatsApp link not started")
    assistant_tools.start()  # reminders + daily morning brief
    trim.later(60)


__all__ = ["create_app", "start_helpers"]
