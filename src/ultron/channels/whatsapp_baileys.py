"""The Node.js process that talks to WhatsApp (Baileys), for ultron.whatsapp_link.

Commands go to its stdin and events come from its stdout, one JSON object a line.
Every event is handed to ``event_hook`` as it is.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ultron.core.paths import get_config_dir

logger = logging.getLogger(__name__)

_BRIDGE_SRC = Path(__file__).resolve().parent / "whatsapp_baileys_bridge"
# Written in the runtime dir after a complete install: hash of the package files.
_INSTALLED = ".installed"


def _files(folder: Path) -> dict[str, bytes]:
    return {f.name: f.read_bytes() for f in folder.glob("*") if f.is_file()}


class WhatsAppBaileysChannel:
    """One bridge process. ``auth_dir`` keeps the pairing with the phone."""

    def __init__(
        self,
        event_hook: Callable[[dict[str, Any]], None],
        auth_dir: str = "",
        extra_env: dict[str, str] | None = None,
    ) -> None:
        self._event_hook = event_hook
        self._auth_dir = auth_dir
        self._extra_env = extra_env or {}
        self._status = "disconnected"
        self._process: subprocess.Popen | None = None
        self._reader_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._runtime_dir = get_config_dir() / "whatsapp_baileys_bridge"

    # -- setup -----------------------------------------------------------------------

    def _ensure_bridge(self) -> Path:
        """Copy the bridge to its runtime dir and install its packages if needed.

        They are installed again when the marker written after the last complete
        install is missing (it was interrupted) or belongs to other package files.
        Raises RuntimeError without Node.js, or when the install fails.
        """
        if shutil.which("node") is None:
            raise RuntimeError(
                "Node.js is required for WhatsApp but 'node' was not found on PATH. "
                "Install Node.js 22+ and try again."
            )

        runtime = self._runtime_dir
        runtime.mkdir(parents=True, exist_ok=True)

        # Copy the package files, so npm installs the exact versions we tested.
        wanted = hashlib.sha256()
        for name in ("package.json", "package-lock.json"):
            src, dst = _BRIDGE_SRC / name, runtime / name
            if src.exists():
                data = src.read_bytes()
                wanted.update(data)
                if not dst.exists() or dst.read_bytes() != data:
                    dst.write_bytes(data)
            elif name == "package-lock.json":
                dst.unlink(missing_ok=True)  # made by an old install, not ours

        dist_dst = runtime / "dist"
        dist_src = _BRIDGE_SRC / "dist"
        if dist_src.exists() and _files(dist_src) != _files(dist_dst):
            if dist_dst.exists():
                shutil.rmtree(dist_dst)
            shutil.copytree(dist_src, dist_dst)

        marker = runtime / _INSTALLED
        try:
            installed = marker.read_text(encoding="utf-8").strip()
        except OSError:
            installed = ""
        node_modules = runtime / "node_modules"
        if installed != wanted.hexdigest() or not node_modules.exists():
            self._tell({"type": "status", "status": "installing"})
            marker.unlink(missing_ok=True)
            self._npm_install(runtime)
            marker.write_text(wanted.hexdigest(), encoding="utf-8")
            self._tell({"type": "status", "status": "connecting"})

        bridge_js = runtime / "dist" / "bridge.js"
        if not bridge_js.exists():
            raise RuntimeError(
                f"Bridge entry point not found at {bridge_js}. "
                "Ensure the bridge TypeScript has been compiled."
            )
        return bridge_js

    @staticmethod
    def _npm_install(runtime: Path) -> None:
        # On Windows "npm" is npm.cmd; CreateProcess can't find or run the
        # extensionless script.
        npm = (os.name == "nt" and shutil.which("npm.cmd")) or "npm"
        verb = "ci" if (runtime / "package-lock.json").exists() else "install"
        logger.info("Running npm %s in %s", verb, runtime)
        try:
            subprocess.run(
                [npm, verb, "--omit=dev"],
                cwd=str(runtime),
                check=True,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.CalledProcessError) as exc:
            raise RuntimeError(f"npm {verb} failed: {type(exc).__name__}") from None

    def _tell(self, event: dict[str, Any]) -> None:
        try:
            self._event_hook(event)
        except Exception:
            logger.debug("WhatsApp event hook failed", exc_info=True)

    # -- life of the process ---------------------------------------------------------

    def connect(self) -> None:
        """Start the bridge and the thread that reads its events."""
        if self._status == "connected":
            return
        self._status = "connecting"
        try:
            bridge_js = self._ensure_bridge()
        except RuntimeError as exc:
            logger.error("Bridge setup failed: %s", exc)
            self._status = "error"
            return

        auth = self._auth_dir or str(self._runtime_dir / "auth")
        try:
            self._stop_event.clear()
            self._process = subprocess.Popen(
                # A small nursery and one helper thread: ~25 MB less for a process
                # that is idle nearly always.
                ["node", "--max-semi-space-size=1", "--v8-pool-size=1", str(bridge_js)]
                + ["--auth-dir", auth],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,  # never fill a pipe nobody drains
                text=True,
                encoding="utf-8",  # Windows would use cp1252 and break "SÌ" and emoji
                errors="replace",
                bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                env={
                    **os.environ,
                    # Node keeps its thousand modules ready from one start to the next.
                    "NODE_COMPILE_CACHE": str(self._runtime_dir / "cache"),
                    **self._extra_env,
                },
            )
            self._reader_thread = threading.Thread(
                target=self._reader_loop, daemon=True
            )
            self._reader_thread.start()
            logger.info("WhatsApp bridge started (pid=%s)", self._process.pid)
        except Exception:
            logger.exception("Failed to start the WhatsApp bridge")
            self._status = "error"

    def disconnect(self) -> None:
        """Ask the bridge to leave, then end the process."""
        self._stop_event.set()
        if self._process is not None:
            try:
                self.write_command({"type": "disconnect"})
            except Exception:
                logger.debug("Could not send disconnect command", exc_info=True)
            try:
                self._process.terminate()
                self._process.wait(timeout=5.0)
            except Exception:
                logger.debug("Bridge process termination error", exc_info=True)
            self._process = None
        if self._reader_thread is not None:
            self._reader_thread.join(timeout=5.0)
            self._reader_thread = None
        self._status = "disconnected"

    def status(self) -> str:
        """One of "disconnected", "connecting", "connected", "error"."""
        return self._status

    def write_command(self, cmd: dict[str, Any]) -> None:
        """Send one command to the bridge."""
        if self._process is None or self._process.stdin is None:
            raise RuntimeError("Bridge process not running")
        self._process.stdin.write(json.dumps(cmd, separators=(",", ":")) + "\n")
        self._process.stdin.flush()

    # -- events ----------------------------------------------------------------------

    def _reader_loop(self) -> None:
        proc = self._process
        if proc is None or proc.stdout is None:
            return
        try:
            for raw_line in proc.stdout:
                if self._stop_event.is_set():
                    break
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    logger.debug("The bridge wrote a line that is no JSON")
                    continue
                self._handle_bridge_event(event)
        except Exception:
            if not self._stop_event.is_set():
                logger.debug("Reader loop error", exc_info=True)
        finally:
            if not self._stop_event.is_set():  # the bridge ended on its own
                self._status = "error"
                self._tell({"type": "bridge_exit"})

    def _handle_bridge_event(self, event: dict[str, Any]) -> None:
        # An "error" event changes nothing here: the hook decides, most pass alone.
        self._tell(event)
        if event.get("type") == "status" and event.get("status") in (
            "connected",
            "disconnected",
        ):
            self._status = event["status"]


__all__ = ["WhatsAppBaileysChannel"]
