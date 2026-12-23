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
import queue
import shutil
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


_STOP_WORDS = {"stop", "fermati", "basta"}


def is_stop(text: str) -> bool:
    """STOP / fermati / basta on their own (case-insensitive, trailing punctuation)."""
    return text.strip().rstrip(".!?,;: ").strip().lower() in _STOP_WORDS


def _remove_audio(path: str) -> None:
    """Delete a voice note and the temp folder the bridge made for it."""
    try:
        file = Path(path)
        file.unlink(missing_ok=True)
        if file.parent.name.startswith("ultron-wa-"):
            file.parent.rmdir()
    except OSError:
        pass


class _Item:
    """One queued command; a voice note is filled in by the transcriber thread.

    ``ts``: when it was written. ``seq``: its place among the commands, so a STOP
    drops only what came before it.
    """

    def __init__(
        self, ts: float, seq: int, text: str | None = None, path: str | None = None
    ) -> None:
        self.ts = ts
        self.seq = seq
        self.text = text
        self.path = path
        self.ready = threading.Event()
        if path is None:
            self.ready.set()


class Link:
    def __init__(
        self,
        channel_factory: Callable[..., Any],
        handler: Callable[[str, float, Callable[[], bool]], str],
        transcribe: Callable[[str], str],
        now: Callable[[], float] = time.time,
        home: Path | None = None,
        threaded: bool = True,
        target: str | None = None,
    ) -> None:
        self._factory = channel_factory
        self._handler = handler
        self._transcribe = transcribe
        self._now = now
        self._home = Path(home) if home is not None else get_config_dir()
        self._dir = self._home / "whatsapp"
        self._threaded = threaded
        self._target = (
            target
            if target is not None
            else os.environ.get("ULTRON_WHATSAPP_TARGET", "self")
        ).strip() or "self"
        self._lock = threading.RLock()
        self._flush_lock = threading.Lock()  # keeps queue writes in order
        self._commands: queue.Queue[_Item] = queue.Queue()  # FIFO, one worker
        self._voice: queue.Queue[_Item] = queue.Queue()  # one transcriber
        self._seq = 0  # last command received
        self._stop_seq = 0  # commands up to here were stopped
        self._workers_started = False
        self._channel: Any = None
        self._state = "off"
        self._qr: str | None = None
        self._self_ids: list[str] = []
        self._connected = False
        self._queue: list[tuple[float, dict[str, Any]]] = []
        self._sent_ids: list[str] = self._load_ids()
        self._backlog: list[float] = []
        self._backlog_last = 0.0
        self._notice_sent = False  # one "Ero spento" per reconnect
        self._gen = 0  # one per bridge: late events of an old one are ignored
        self._logged_out = False  # the last error was a logout (session is dead)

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
        """Never blocks or raises: the bridge starts in a background thread."""
        with self._lock:
            self._state = "connecting"
        if not self._threaded:
            self._start_sync()
            return
        self._start_workers()
        threading.Thread(target=self._start_sync, daemon=True).start()

    def _start_workers(self) -> None:
        if self._workers_started:
            return
        self._workers_started = True
        threading.Thread(target=self._worker_loop, daemon=True).start()
        threading.Thread(target=self._voice_loop, daemon=True).start()

    def _fail(self, gen: int | None = None) -> None:
        with self._lock:
            if gen is not None and gen != self._gen:
                return  # an old bridge failing must not touch the new one
            self._connected = False
            self._state = "error"

    def _start_sync(self, gen: int | None = None) -> None:
        gen = self._gen if gen is None else gen
        try:
            env = {"ULTRON_SELF_CHAT": "1"}
            if self._target != "self":
                env["ULTRON_TARGET_JID"] = self._target_jid()
            self._dir.mkdir(parents=True, exist_ok=True)
            channel = self._factory(
                auth_dir=str(self._dir / "auth"),
                extra_env=env,
                event_hook=lambda ev, g=gen: self._on_event_gen(g, ev),
            )
            with self._lock:
                if gen != self._gen:
                    return
                self._channel = channel
            channel.connect()
            st = getattr(channel, "status", None)
            if callable(st) and str(getattr(st(), "value", st())) == "error":
                self._fail(gen)
        except Exception as exc:
            logger.warning("WhatsApp bridge start failed: %s", type(exc).__name__)
            self._fail(gen)

    def relink(self) -> str:
        """Start a fresh bridge after an error, without blocking the caller.

        Returns "started", or the current state when there is nothing to do
        ("off" if WhatsApp never started). The saved session (`auth/`) is deleted
        only when the error was a logout: a passing network failure must never
        force a new pairing. A second call while one is running does nothing.
        """
        with self._lock:
            if self._state != "error":
                return self._state
            old, self._channel = self._channel, None
            logged_out, self._logged_out = self._logged_out, False
            self._gen += 1
            gen = self._gen
            self._state, self._qr, self._connected = "connecting", None, False
        if self._threaded:
            threading.Thread(
                target=self._restart, args=(old, gen, logged_out), daemon=True
            ).start()
        else:
            self._restart(old, gen, logged_out)
        return "started"

    def _restart(self, old: Any, gen: int, logged_out: bool) -> None:
        if old is not None:
            try:
                old.disconnect()
            except Exception as exc:
                logger.warning("Old bridge stop failed: %s", type(exc).__name__)
        if logged_out:
            try:
                shutil.rmtree(self._dir / "auth", ignore_errors=True)
            except OSError as exc:
                logger.warning("Session delete failed: %s", type(exc).__name__)
        with self._lock:
            if gen != self._gen:
                return
        self._start_sync(gen)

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
        with self._flush_lock:
            with self._lock:
                if not self._connected or self._channel is None:
                    return
                jid = self._send_jid()
                if jid is None:
                    return
                channel = self._channel
                now = self._now()
                fresh = [(t, c) for t, c in self._queue if now - t <= QUEUE_TTL]
                self._queue = []
            for i, (t, cmd) in enumerate(fresh):
                try:
                    channel.write_command({**cmd, "jid": jid})
                except Exception as exc:
                    logger.warning("WhatsApp write failed: %s", type(exc).__name__)
                    with self._lock:
                        self._queue = (fresh[i:] + self._queue)[-QUEUE_MAX:]
                    return

    # -- events from the bridge ---------------------------------------------------

    def on_event(self, event: dict) -> None:
        self._on_event_gen(None, event)

    def _on_event_gen(self, gen: int | None, event: dict) -> None:
        """``gen``: the bridge that sent it (None: the current one)."""
        try:
            if gen is not None and gen != self._gen:
                return
            self._on_event(event)
        except Exception as exc:
            logger.warning("WhatsApp event failed: %s", type(exc).__name__)

    def _on_event(self, event: dict) -> None:
        kind = event.get("type")
        if kind == "status":
            if event.get("status") == "connected":
                with self._lock:
                    self._connected = True
                    self._logged_out = False
                    self._notice_sent = False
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
                        self._state, self._qr = "connecting", None
            elif event.get("status") in ("installing", "connecting"):
                with self._lock:  # ours, around the npm install of the first start
                    if not self._connected:
                        self._state = event["status"]
        elif kind == "qr":
            with self._lock:
                self._qr = str(event.get("data") or "") or None
                self._state = "qr"
        elif kind == "error":
            msg = str(event.get("message") or "").lower()
            # Only a logout is fatal. The bridge gets over a lost connection by
            # itself (state "connecting" until then); its end is "bridge_exit".
            if "logged out" in msg:
                with self._lock:
                    self._logged_out = True
                self._fail()
                logger.warning("WhatsApp bridge error (fatal)")
            else:
                logger.warning("WhatsApp bridge error")
        elif kind == "bridge_exit":
            self._fail()
        elif kind == "sent":
            self._remember_id(str(event.get("message_id") or ""))
        elif kind == "message":
            self._on_message(event)

    def _on_message(self, event: dict) -> None:
        path = event.get("path") if event.get("kind") == "audio" else None
        path = path if isinstance(path, str) else None
        handed_off = False
        try:
            if not self.is_owner_chat(event.get("jid")):
                return
            if event.get("message_id") in self._sent_ids:
                return
            text = event.get("text") if path is None else ""
            if isinstance(text, str) and text.lstrip().startswith(PREFIX):
                return
            ts = event.get("ts")
            ts = float(ts) if isinstance(ts, (int, float)) else self._now()
            if self._now() - ts > BACKLOG_SECONDS:
                self._note_backlog(ts)
                return
            if path is not None:
                handed_off = True
                self._submit_voice(self._item(ts, path=path))
            elif isinstance(text, str) and text.strip():
                self._submit_text(self._item(ts, text=text))
        finally:
            if path is not None and not handed_off:
                _remove_audio(path)

    def _item(self, ts: float, **kw: Any) -> _Item:
        with self._lock:
            self._seq += 1
            return _Item(ts, self._seq, **kw)

    def _stop(self, item: _Item) -> None:
        """Priority path: handled now, outside the worker, so it interrupts a task
        that is still running. What was queued before it is dropped."""
        with self._lock:
            self._stop_seq = max(self._stop_seq, item.seq)
        if self._threaded:
            threading.Thread(target=self._run, args=(item, True), daemon=True).start()
        else:
            self._run(item, True)

    def _submit_text(self, item: _Item) -> None:
        if is_stop(item.text or ""):
            self._stop(item)
        elif self._threaded:
            self._start_workers()
            self._commands.put(item)
        else:
            self._run(item)

    def _submit_voice(self, item: _Item) -> None:
        if not self._threaded:
            self._transcribe_item(item)
            if item.text:
                self._submit_text(item)
            return
        self._start_workers()
        self._commands.put(item)  # keeps its place in the order
        self._voice.put(item)

    def _transcribe_item(self, item: _Item) -> None:
        text = ""
        try:
            text = self._transcribe(str(item.path)) or ""
        except Exception as exc:
            logger.warning("WhatsApp transcription failed: %s", type(exc).__name__)
        finally:
            if item.path:
                _remove_audio(item.path)
        if text.lstrip().startswith(PREFIX):
            text = ""
        item.text = text.strip() or None

    def _voice_loop(self) -> None:
        while True:
            item = self._voice.get()
            try:
                self._transcribe_item(item)
                if item.text and is_stop(item.text):
                    stop = _Item(item.ts, item.seq, text=item.text)
                    item.text = None
                    self._stop(stop)
            finally:
                item.ready.set()

    def _worker_loop(self) -> None:
        while True:
            item = self._commands.get()
            item.ready.wait()
            if item.text:
                self._run(item)

    def _run(self, item: _Item, stop: bool = False) -> None:
        from ultron import lang
        from ultron.server.ultron_safety import redact

        def cancelled() -> bool:
            return not stop and item.seq <= self._stop_seq

        if cancelled():
            return
        try:
            reply = self._handler(item.text or "", item.ts, cancelled)
            if reply and not cancelled():
                self.send(lang.fill_name(redact(reply)))
        except Exception as exc:
            logger.warning("WhatsApp command failed: %s", type(exc).__name__)

    # -- backlog ------------------------------------------------------------------

    def _note_backlog(self, ts: float) -> None:
        with self._lock:
            if self._notice_sent:
                return
            self._backlog.append(ts)
            self._backlog_last = self._now()
        if self._threaded:
            timer = threading.Timer(BACKLOG_QUIET + 0.2, self.flush_backlog)
            timer.daemon = True
            timer.start()

    def flush_backlog(self) -> None:
        """Send the one "Ero spento" notice (per reconnect) once the burst stops."""
        with self._lock:
            if (
                self._notice_sent
                or not self._backlog
                or self._now() - self._backlog_last < BACKLOG_QUIET
            ):
                return
            first, last = min(self._backlog), max(self._backlog)
            self._backlog = []
            self._notice_sent = True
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


_model: Any = None
_model_lock = threading.Lock()


def _get_model() -> Any:
    """The Whisper model, built once; it leaves memory between voice notes."""
    global _model
    with _model_lock:
        if _model is None:
            from faster_whisper import WhisperModel

            from ultron import stt_fast

            _model = stt_fast.IdleModel(
                WhisperModel(
                    stt_fast.stt_config().stt_model, device="cpu", compute_type="int8"
                )
            )
        return _model


def _transcribe(path: str) -> str:
    """Voice note -> text. "" on any failure. The file is always removed."""
    try:
        from ultron import stt_fast

        cfg = stt_fast.stt_config()
        segments, _ = _get_model().transcribe(
            path, language=cfg.language, initial_prompt=cfg.hints, beam_size=1
        )
        return " ".join(seg.text.strip() for seg in segments).strip()
    except Exception as exc:
        logger.warning("Voice transcription failed: %s", type(exc).__name__)
        return ""
    finally:
        _remove_audio(path)


def _default_handler(text: str, ts: float, cancelled: Callable[[], bool]) -> str:
    from ultron import remote

    return remote.handle(text, ts, cancelled)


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
