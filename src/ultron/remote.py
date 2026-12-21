"""WhatsApp commands -> the brain, with a short in-memory chat."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

HISTORY_MAX = 20
FAILED = "Non ci sono riuscito, qualcosa è andato storto. Riprova tra poco."
_history: list[dict[str, Any]] = []
_lock = threading.Lock()  # only around _history: a STOP must never wait for a task


def handle(
    text: str,
    ts: float | None = None,
    cancelled: Callable[[], bool] = lambda: False,
) -> str:
    """Answer one command from the user's WhatsApp chat.

    ``ts``: when it was written. ``cancelled``: True once a STOP came after it; the
    command is then dropped, or stops where it is, and nothing more is answered ("").
    """
    conv = "whatsapp"
    try:
        from ultron import whatsapp_link
        from ultron.server import remote_guard, ultron_brain

        conv = remote_guard.REMOTE_CONV
        if whatsapp_link.is_stop(text):  # no lock, no model: stop right now
            direct, _ = remote_guard.before_reply(conv, text)
            return remote_guard.finish_reply(conv, direct or "")
        if cancelled():
            return ""
        with _lock:
            messages = [*_history, {"role": "user", "content": text}]
        with remote_guard.task(cancelled, ts):
            answer, _draft = ultron_brain.reply(conv, messages)
        if cancelled():  # a tool that was already running may have left a draft
            ultron_brain._DRAFTS.pop(conv, None)
            return ""
        with _lock:
            _history[:] = [
                *_history,
                *messages[-1:],
                {"role": "assistant", "content": answer},
            ][-HISTORY_MAX:]
        return remote_guard.finish_reply(conv, answer) or FAILED
    except Exception as exc:  # noqa: BLE001 - never log the content
        logger.warning("WhatsApp command failed: %s", type(exc).__name__)
        try:
            from ultron.server import remote_guard

            remote_guard.revoke(conv)
        except Exception:  # noqa: BLE001, S110
            pass
        return "" if cancelled() else FAILED
