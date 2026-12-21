"""WhatsApp link: runs the Baileys bridge in "self chat only" mode.

Only the user's own chat is read (the bridge already drops everything else;
``is_owner_chat`` checks again). Ultron's own messages are ignored by id and by
the ``🤖`` prefix. Commands older than 5 minutes are never executed. Message
content is never logged. Nothing here talks to anyone but the user.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from ultron import notify
from ultron.core.paths import get_config_dir

logger = logging.getLogger(__name__)

PREFIX = "🤖"
BACKLOG_SECONDS = 300
BACKLOG_QUIET = 3.0
QUEUE_MAX = 50
QUEUE_TTL = 600
SENT_IDS_MAX = 200


def _digits(value: str) -> str:
    return "".join(c for c in value if c.isdigit())


def _bare(jid: str) -> str:
    """'39333:12@s.whatsapp.net' -> '39333@s.whatsapp.net'."""
    at = jid.find("@")
    if at < 0:
        return jid
    return jid[:at].split(":")[0] + jid[at:]


def _default_spawn(fn: Callable[[], None]) -> None:
    threading.Thread(target=fn, daemon=True).start()


class Link:
    def __init__(
        self,
        channel_factory: Callable[..., Any],
        handler: Callable[[str], str],
        transcribe: Callable[[str], str],
        now: Callable[[], float] = time.time,
        home: Path | None = None,
        spawn: Callable[[Callable[[], None]], None] = _default_spawn,
        target: str | None = None,
    ) -> None:
        self._factory = channel_factory
        self._handler = handler
        self._transcribe = transcribe
        self._now = now
        self._home = Path(home) if home is not None else get_config_dir()
        self._dir = self._home / "whatsapp"
        self._spawn = spawn
        self._target = (
            target
            if target is not None
            else os.environ.get("ULTRON_WHATSAPP_TARGET", "self")
        ).strip() or "self"
        self._lock = threading.RLock()
        self._work = threading.Lock()  # one command at a time
        self._channel: Any = None
        self._state = "off"
        self._qr: str | None = None
        self._self_ids: list[str] = []
        self._connected = False
        self._queue: list[tuple[float, dict[str, Any]]] = []
        self._sent_ids: list[str] = self._load_ids()
        self._backlog: list[float] = []
        self._backlog_last = 0.0

    # -- persistence ------------------------------------------------------------

    def _ids_path(self) -> Path:
        return self._dir / "sent_ids.json"

    def _load_ids(self) -> list[str]:
        try:
            data = json.loads(self._ids_path().read_text(encoding="utf-8"))
            return [str(x) for x in data][-SENT_IDS_MAX:]
        except Exception:
            return []

    def _remember_id(self, message_id: str) -> None:
        if not message_id:
            return
        with self._lock:
            self._sent_ids.append(message_id)
            self._sent_ids = self._sent_ids[-SENT_IDS_MAX:]
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
                tmp = self._ids_path().with_suffix(".tmp")
                tmp.write_text(json.dumps(self._sent_ids), encoding="utf-8")
                os.replace(tmp, self._ids_path())
            except Exception as exc:
                logger.warning("sent_ids save failed: %s", type(exc).__name__)

    # -- lifecycle --------------------------------------------------------------

    def start(self) -> None:
        env = {"ULTRON_SELF_CHAT": "1"}
        if self._target != "self":
            env["ULTRON_TARGET_JID"] = self._target_jid()
        self._dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._state = "connecting"
            self._channel = self._factory(
                auth_dir=str(self._dir / "auth"),
                extra_env=env,
                event_hook=self.on_event,
            )
        try:
            self._channel.connect()
        except Exception as exc:
            logger.warning("WhatsApp bridge start failed: %s", type(exc).__name__)
            with self._lock:
                self._state = "error"

    def status(self) -> dict:
        with self._lock:
            return {"state": self._state, "qr": self._qr}

    # -- owner chat -------------------------------------------------------------

    def _target_jid(self) -> str:
        if self._target == "self":
            return ""
        return f"{_digits(self._target)}@s.whatsapp.net"

    def is_owner_chat(self, jid: Any) -> bool:
        if not isinstance(jid, str) or not jid:
            return False
        if self._target == "self":
            return _bare(jid) in {_bare(i) for i in self._self_ids}
        return _bare(jid) == self._target_jid()

    def _send_jid(self) -> str | None:
        if self._target != "self":
            return self._target_jid()
        return _bare(self._self_ids[0]) if self._self_ids else None

    # -- sending ----------------------------------------------------------------

    def send(self, text: str) -> bool:
        body = text if text.startswith(PREFIX) else f"{PREFIX} {text}"
        return self._enqueue({"type": "send", "text": body})

    def send_image(self, path: Path, caption: str) -> bool:
        cap = caption if caption.startswith(PREFIX) else f"{PREFIX} {caption}"
        return self._enqueue({"type": "send_image", "path": str(path), "caption": cap})

    def _enqueue(self, cmd: dict[str, Any]) -> bool:
        with self._lock:
            self._queue.append((self._now(), cmd))
            self._queue = self._queue[-QUEUE_MAX:]
        self._flush()
        return True

    def _flush(self) -> None:
        with self._lock:
            if not self._connected or self._channel is None:
                return
            jid = self._send_jid()
            if jid is None:
                return
            fresh = [(t, c) for t, c in self._queue if self._now() - t <= QUEUE_TTL]
            self._queue = []
            for i, (t, cmd) in enumerate(fresh):
                try:
                    self._channel.write_command({**cmd, "jid": jid})
                except Exception as exc:
                    logger.warning("WhatsApp write failed: %s", type(exc).__name__)
                    self._queue = fresh[i:]
                    return

    # -- events from the bridge ---------------------------------------------------

    def on_event(self, event: dict) -> None:
        try:
            self._on_event(event)
        except Exception as exc:
            logger.warning("WhatsApp event failed: %s", type(exc).__name__)

    def _on_event(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "status":
            if event.get("status") == "connected":
                with self._lock:
                    self._connected = True
                    self._state = "connected"
                    self._qr = None
                    ids = event.get("self_ids")
                    if isinstance(ids, list):
                        self._self_ids = [i for i in ids if isinstance(i, str)]
                self._flush()
            elif event.get("status") == "disconnected":
                with self._lock:
                    self._connected = False
                    if self._state != "error":
                        self._state = "connecting"
        elif kind == "qr":
            with self._lock:
                self._qr = str(event.get("data") or "") or None
                self._state = "qr"
        elif kind == "error":
            with self._lock:
                self._state = "error"
            logger.warning("WhatsApp bridge error")
        elif kind == "sent":
            self._remember_id(str(event.get("message_id") or ""))
        elif kind == "message":
            self._on_message(event)

    def _on_message(self, event: dict) -> None:
        if not self.is_owner_chat(event.get("jid")):
            return
        path = event.get("path") if event.get("kind") == "audio" else None
        try:
            if event.get("message_id") in self._sent_ids:
                return
            text = event.get("text") if event.get("kind") != "audio" else ""
            if isinstance(text, str) and text.lstrip().startswith(PREFIX):
                return
            ts = event.get("ts")
            ts = float(ts) if isinstance(ts, (int, float)) else self._now()
            if self._now() - ts > BACKLOG_SECONDS:
                self._note_backlog(ts)
                return
            if path:
                text = self._transcribe(str(path))
        finally:
            if path:
                try:
                    Path(str(path)).unlink(missing_ok=True)
                except OSError:
                    pass
        if not isinstance(text, str) or not text.strip():
            return
        if text.lstrip().startswith(PREFIX):
            return
        self._spawn(lambda: self._run(text))

    def _run(self, text: str) -> None:
        from ultron import lang
        from ultron.server.ultron_safety import redact

        with self._work:
            try:
                reply = self._handler(text)
            except Exception as exc:
                logger.warning("WhatsApp command failed: %s", type(exc).__name__)
                return
            if reply:
                self.send(lang.fill_name(redact(reply)))

    # -- backlog ------------------------------------------------------------------

    def _note_backlog(self, ts: float) -> None:
        with self._lock:
            self._backlog.append(ts)
            self._backlog_last = self._now()
        timer = threading.Timer(BACKLOG_QUIET + 0.2, self.flush_backlog)
        timer.daemon = True
        timer.start()

    def flush_backlog(self) -> None:
        """Send the single "Ero spento" notice once the burst has stopped."""
        with self._lock:
            if not self._backlog or self._now() - self._backlog_last < BACKLOG_QUIET:
                return
            first, last = min(self._backlog), max(self._backlog)
            self._backlog = []
        a = datetime.fromtimestamp(first).strftime("%H:%M")
        b = datetime.fromtimestamp(last).strftime("%H:%M")
        self.send(
            f"Ero spento: non ho eseguito i messaggi delle {a}–{b}. "
            "Ripeti quello che ti serve ancora."
        )


# -- module level ---------------------------------------------------------------

_link: Link | None = None


def link() -> Link | None:
    return _link


def _transcribe(path: str) -> str:
    from faster_whisper import WhisperModel

    from ultron import stt_fast

    cfg = stt_fast.stt_config()
    model = WhisperModel(cfg.stt_model, device="cpu", compute_type="int8")
    segments, _ = model.transcribe(
        path, language=cfg.language, initial_prompt=cfg.hints, beam_size=1
    )
    return " ".join(s.text.strip() for s in segments).strip()


def _default_handler(text: str) -> str:
    try:
        from ultron import remote
    except ImportError:  # Task 4 not there yet: stay silent
        return ""
    return remote.handle(text)


def start() -> None:
    global _link
    if os.environ.get("ULTRON_WHATSAPP", "off").strip().lower() != "on":
        return
    if _link is not None:
        return
    from ultron.channels.whatsapp_baileys import WhatsAppBaileysChannel

    lk = Link(WhatsAppBaileysChannel, _default_handler, _transcribe)
    _link = lk
    notify.register("whatsapp", lk.send)
    lk.start()
