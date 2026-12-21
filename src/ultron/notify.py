"""Send Ultron notifications to the user's own channels, with dedup and expiry.

Every message starts with "🤖 ". Channels register a sender with ``register``;
Telegram registers itself when ``TELEGRAM_BOT_TOKEN`` is set. Nothing here ever
raises: a failing channel just means ``notify`` returns False.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable

from ultron import lang

logger = logging.getLogger(__name__)

Sender = Callable[[str], bool]  # True if sent
PREFIX = "🤖 "

_senders: dict[str, Sender] = {}
_dedup_lock = threading.Lock()


def register(name: str, sender: Sender) -> None:
    _senders[name] = sender


def _telegram_sender(text: str) -> bool:
    from ultron.server import assistant_tools

    assistant_tools._telegram(text)
    return True


def _ensure_telegram() -> None:
    if os.environ.get("TELEGRAM_BOT_TOKEN", "").strip():
        _senders.setdefault("telegram", _telegram_sender)


def notify(
    kind: str,
    text: str,
    key: str | None = None,
    *,
    due: float | None = None,
    now: Callable[[], float] = time.time,
) -> bool:
    """Send ``text`` to every registered channel. True if at least one sent it.

    ``key``: skipped if ``notified:<key>`` is already in the kv; otherwise it is
    marked before sending (so a crash never causes a double send).
    ``due``: latest time at which the message is still useful.
    """
    try:
        from ultron.server import assistant_tools
        from ultron.server.ultron_safety import redact

        if due is not None and now() > due:
            return False
        if key is not None:
            with _dedup_lock:
                if assistant_tools._kv(f"notified:{key}") is not None:
                    return False
                assistant_tools._kv(f"notified:{key}", str(int(now())))
        _ensure_telegram()
        body = lang.fill_name(redact(text))
        message = body if body.startswith("🤖") else PREFIX + body
    except Exception as exc:
        logger.warning("notify(%s) failed: %s", kind, type(exc).__name__)
        return False
    sent = False
    for name, sender in list(_senders.items()):
        try:
            sent = bool(sender(message)) or sent
        except Exception as exc:
            logger.warning(
                "notify(%s) via %s failed: %s", kind, name, type(exc).__name__
            )
    return sent
