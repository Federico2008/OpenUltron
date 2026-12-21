"""WhatsApp commands -> the brain, with a short in-memory chat."""

from __future__ import annotations

import logging
import threading
from typing import Any

logger = logging.getLogger(__name__)

HISTORY_MAX = 20
_history: list[dict[str, Any]] = []
_lock = threading.Lock()


def handle(text: str) -> str:
    """Answer one command from the user's WhatsApp chat. "" on any failure."""
    try:
        from ultron.server import remote_guard, ultron_brain

        conv = remote_guard.REMOTE_CONV
        with _lock:
            messages = [*_history, {"role": "user", "content": text}]
            answer, _draft = ultron_brain.reply(conv, messages)
            _history[:] = [*messages, {"role": "assistant", "content": answer}][
                -HISTORY_MAX:
            ]
        return remote_guard.finish_reply(conv, answer)
    except Exception as exc:  # noqa: BLE001 - never log the content
        logger.warning("WhatsApp command failed: %s", type(exc).__name__)
        return ""
