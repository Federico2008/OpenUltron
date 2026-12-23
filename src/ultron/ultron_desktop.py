"""Ultron desktop app: a tray icon that keeps Ultron running in the background
and always listening for "Ultron".

Run:  .venv\\Scripts\\pythonw.exe -m ultron.ultron_desktop
(the tray menu can also make it start with Windows).

Privacy by design:
- Microphone audio never leaves this PC. The wake word (openWakeWord) and
  speech-to-text (faster-whisper) both run locally. Only the sentence you say
  after "Ultron" is sent, as text, to the Ultron server on 127.0.0.1.
- After a reply Ultron listens for a follow-up for a few seconds only, so
  nearby conversation isn't transcribed and sent to the cloud.
- "Voce privata" in the tray speaks with the offline Windows voice, so reply
  text isn't sent to Microsoft's online neural voice either.
- The mic pauses while the HUD page is listening (no double answers), and
  "Ascolto" in the tray turns it off completely.
"""

from __future__ import annotations

import sys

if __name__ == "__main__" and not {"--child", "--check"} & set(sys.argv):
    # The process that only watches over the app stops here, before the heavy imports.
    from ultron import desktop_watchdog

    desktop_watchdog.setup_logging()
    desktop_watchdog.watchdog()
    sys.exit()

import collections
import ctypes
import json
import logging
import os
import queue
import re
import socket
import subprocess
import threading
import time
import webbrowser
from pathlib import Path

import httpx
import numpy as np

from ultron import (
    desktop_hud,
    desktop_watchdog,
    keys,
    lang,
    light_whisper,
    stt_fast,
    trim,
    voice_id,
)
from ultron.core.paths import get_config_dir

ROOT = Path(__file__).resolve().parents[2]
HOME_DIR = get_config_dir()
KEYS = keys.path()
SETTINGS = HOME_DIR / "desktop.json"
API = "http://127.0.0.1:8000"
HUD_PORT = 5173  # ensure_services moves API/HUD to free ports if other apps hold these
HUD = "http://localhost:5173/ultron"
SR = 16000
CHUNK = 1280  # 80 ms, openWakeWord's frame size
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

log = logging.getLogger("ultron.desktop")

_DEFAULTS = {
    "listening": True,
    "private_voice": False,
    "mic": "",
    "voice": "",  # "" = Ultron voice
    "wake_threshold": 0.5,
    "follow_up_s": 8,
    "pause_s": 1.1,
}
_HALLUCINATION = re.compile(
    r"^\W*(thank you|thanks for watching|you|bye|\.+|okay"
    r"|sottotitoli (creati|a cura|e revisione)\b.*|grazie per (la visione|aver guardato)|grazie a tutti)\W*$",
    re.I,
)
_STOP = re.compile(
    r"^\W*(stop|wait|enough|quiet|shut up|cancel|ruko|bas|chup|basta|fermati|zitto|zitta|silenzio)\b\W*$",
    re.I,
)
# ponytail: speech-to-text spellings of "Ultron"; add more here if it misses you.
_ULTRON = r"(ultron|ultrons|iron ?tron|iron throne|ultran|ultrin|altron|alltron|all tron|ul tron|ultra on|ultraon|old ron|ultrón|ultròn)"
_WAKE_PREFIX = re.compile(
    r"^\W*(hey|hi|he|okay|ok|ehi|ciao)?\W*" + _ULTRON + r"\b\W*", re.I
)
_WAKE_ANY = re.compile(
    r"\b" + _ULTRON + r"\b", re.I
)  # detection: "Ultron" anywhere in the burst
_VIRTUAL = re.compile(
    r"virtual|oculus|vad|stereo mix|sound mapper|hands-free|cable|voicemeeter", re.I
)


# -- settings / environment --------------------------------------------------------


def load_settings() -> dict:
    try:
        s = {**_DEFAULTS, **json.loads(SETTINGS.read_text(encoding="utf-8"))}
        if s["voice"] == "en-GB-RyanNeural":  # the old Ultron voice -> Ultron's
            s["voice"] = ""
        return s
    except (OSError, ValueError):
        return dict(_DEFAULTS)


def save_settings(s: dict) -> None:
    SETTINGS.write_text(json.dumps(s, indent=1), encoding="utf-8")


def load_env() -> None:
    """The keys file, for this app and the server it starts (never logged)."""
    if not keys.load():
        log.warning("No key file at %s", KEYS)


def _port_open(port: int, timeout: float = 0.5) -> bool:
    # "localhost" tries both ::1 and 127.0.0.1, so this sees a server on either.
    try:
        socket.create_connection(("localhost", port), timeout).close()
        return True
    except OSError:
        return False


_CHILDREN: list[subprocess.Popen] = []


def _is_ultron(port: int) -> bool:
    try:
        return (
            "available"
            in httpx.get(f"http://127.0.0.1:{port}/v1/speech/health", timeout=2).json()
        )
    except (httpx.HTTPError, ValueError, TypeError):
        return False


def _is_hud(port: int) -> bool:
    try:
        return (
            "<title>Ultron</title>"
            in httpx.get(f"http://localhost:{port}/", timeout=2).text
        )
    except httpx.HTTPError:
        return False


def _pick_port(first: int, ours, env: str) -> int:
    """`first`, unless another app already holds it: then the next free port. `env` pins it."""
    if os.environ.get(env, "").isdigit():
        return int(os.environ[env])
    for port in range(first, first + 10):
        if not _port_open(port) or ours(port):
            return port
    return first


def _api_port() -> int:
    return _pick_port(8000, _is_ultron, "ULTRON_API_PORT")


def _stt_language() -> str:
    if lang.current() == "it":
        return "it"
    return os.environ.get("ULTRON_STT_LANGUAGE", "").strip().lower() or "en"


def _start_dev_hud(port: int, out) -> None:  # noqa: ANN001
    """The HUD through Vite's development server: ~500 MB, so only as a fallback."""
    if _is_hud(HUD_PORT):
        return
    log.info("Starting Ultron HUD (development server)")
    try:
        _CHILDREN.append(
            subprocess.Popen(
                desktop_hud.dev_command(HUD_PORT),
                cwd=desktop_hud.FRONTEND,
                env={**os.environ, **desktop_hud.dev_env(port)},
                stdout=out,
                stderr=out,
                creationflags=NOWIN,
            )
        )
    except OSError:
        log.warning("The HUD needs Node.js, which was not found")


def _start_hud(port: int, out) -> None:  # noqa: ANN001
    """Build the HUD if its sources changed, then have the server open its port."""
    if desktop_hud.build(out):
        for _ in range(180):  # the server may still be starting
            if _is_hud(HUD_PORT):
                return
            try:
                r = httpx.post(
                    f"http://127.0.0.1:{port}/v1/ultron/hud",
                    params={"port": HUD_PORT},
                    timeout=5,
                )
                if r.is_success:
                    log.info("HUD ready on port %d", HUD_PORT)
                    return
                log.warning("The server refused the HUD: %d", r.status_code)
                break
            except httpx.HTTPError:
                time.sleep(1)
    _start_dev_hud(port, out)


def ensure_services() -> None:
    """Start the Ultron server and the HUD (hidden) unless already running."""
    global API, HUD, HUD_PORT
    out = open(HOME_DIR / "desktop-services.log", "ab")  # noqa: SIM115 -- lives as long as the children
    port = _api_port()
    API = f"http://127.0.0.1:{port}"
    HUD_PORT = _pick_port(5173, _is_hud, "ULTRON_HUD_PORT")
    HUD = f"http://localhost:{HUD_PORT}/ultron"
    if (port, HUD_PORT) != (8000, 5173):
        log.info(
            "Default ports are used by another app; Ultron uses API %d, HUD %d",
            port,
            HUD_PORT,
        )
    if not _port_open(port):
        log.info("Starting Ultron server")
        _CHILDREN.append(
            subprocess.Popen(
                [str(ROOT / ".venv" / "Scripts" / "python.exe"), "-m", "ultron.cli"]
                + ["serve", "--port", str(port)],
                cwd=ROOT,
                stdout=out,
                stderr=out,
                creationflags=NOWIN,
            )
        )
    if os.environ.get("ULTRON_HUD_DEV") == "1":  # live reload while editing the HUD
        _start_dev_hud(port, out)
    else:
        threading.Thread(
            target=_start_hud, args=(port, out), daemon=True, name="ultron-hud"
        ).start()
    for _ in range(180):
        if _port_open(port):
            return
        time.sleep(1)
    log.warning("Services did not come up in time")


def stop_server() -> None:
    """Stop Ultron's own server on its port (to load new code), whoever started it."""
    import psutil

    port = int(API.rsplit(":", 1)[1])
    for c in psutil.net_connections("tcp"):
        if c.laddr and c.laddr.port == port and c.status == "LISTEN" and c.pid:
            try:
                proc = psutil.Process(c.pid)
                if "ultron.cli" in " ".join(proc.cmdline()):  # never another app's
                    for parent in proc.parents():  # the venv launcher above it
                        if "ultron.cli" in " ".join(parent.cmdline()):
                            parent.terminate()
                    for child in proc.children(recursive=True):  # the WhatsApp bridge
                        child.terminate()
                    proc.terminate()
            except psutil.Error:
                pass


def stop_services() -> None:
    import psutil

    for p in _CHILDREN:
        try:
            for c in psutil.Process(p.pid).children(recursive=True):
                c.terminate()
            p.terminate()
        except psutil.Error:
            pass


def set_autostart(on: bool) -> None:
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            exe = ROOT / ".venv" / "Scripts" / "pythonw.exe"
            winreg.SetValueEx(
                k, "Ultron", 0, winreg.REG_SZ, f'"{exe}" -m ultron.ultron_desktop'
            )
        else:
            try:
                winreg.DeleteValue(k, "Ultron")
            except FileNotFoundError:
                pass


def autostart_on() -> bool:
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, "Ultron")
            return True
    except OSError:
        return False


# -- presence ------------------------------------------------------------------------------


def report_state(state: str) -> None:
    """Tell the API our voice state, so the humanoid look in the Ultron window follows it."""

    def post():
        try:
            httpx.post(f"{API}/v1/ultron/presence", json={"state": state}, timeout=2)
        except Exception:
            pass

    threading.Thread(target=post, daemon=True).start()


# -- voice out ------------------------------------------------------------------------

# PortAudio is reset after a mic error; playback must not run while that happens.
AUDIO_LOCK = threading.Lock()


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) > 2]


def is_echo(heard: str, said: list[str]) -> bool:
    """Most of what was heard is words Ultron just spoke."""
    words, spoken = _words(heard), set(_words(" ".join(said)))
    return len(words) >= 2 and sum(w in spoken for w in words) >= 0.7 * len(words)


def is_barge_in(heard: str, said: list[str]) -> bool:
    """The user talking over Ultron: 3+ real words, under 30% of them its own. Whisper
    invents words from short noise ("I'm sorry, I'm sorry"), so two isn't enough."""
    words, spoken = _words(heard), set(_words(" ".join(said)))
    return len(words) >= 3 and sum(w in spoken for w in words) < 0.3 * len(words)


class Mouth:
    """Speaks sentences in order on its own thread; stop() cuts it off at once."""

    def __init__(self, settings: dict):
        self.s = settings
        self.q: queue.Queue[tuple[int, str]] = queue.Queue()
        # Sentences are synthesized one ahead of playback, so there's no gap between them.
        self.ready: queue.Queue[tuple[int, str, object]] = queue.Queue()
        self.gen = 0
        self.busy = False
        self.last_spoke = 0.0
        self.said: collections.deque = collections.deque(maxlen=8)  # (time, sentence)
        self._sapi = None
        from ultron import ultron_voice

        ultron_voice.warm()  # so the first reply isn't held up by the imports
        threading.Thread(target=self._synth, daemon=True, name="ultron-voice").start()
        threading.Thread(target=self._loop, daemon=True, name="ultron-mouth").start()

    def say(self, text: str) -> None:
        if re.search(r"[a-z0-9]", text, re.I):
            self.q.put((self.gen, text))

    def stop(self) -> None:
        import sounddevice as sd

        self.gen += 1
        sd.stop()
        if self._sapi is not None:
            try:
                self._sapi.Speak("", 3)  # SVSFlagsAsync | SVSFPurgeBeforeSpeak
            except Exception:
                pass

    def echo(self, heard: str) -> bool:
        """True when the mic only caught Ultron's own recent words (the desktop mic has no echo cancelling)."""
        return is_echo(heard, [t for at, t in self.said if time.time() - at < 20])

    @property
    def speaking(self) -> bool:
        return self.busy or not self.q.empty() or not self.ready.empty()

    def _edge(self, text: str) -> np.ndarray | None:
        from ultron import ultron_voice

        return ultron_voice.synth(text, self.s.get("voice") or None)

    def _local(self, text: str, gen: int) -> None:
        import comtypes.client

        if self._sapi is None:
            self._sapi = comtypes.client.CreateObject("SAPI.SpVoice")
        self._sapi.Speak(text, 1)  # async
        while gen == self.gen and not self._sapi.WaitUntilDone(100):
            pass

    def _synth(self) -> None:
        while True:
            gen, text = self.q.get()
            if gen != self.gen:
                continue
            audio = None
            if not self.s["private_voice"]:
                try:
                    audio = self._edge(text)
                except Exception as exc:
                    log.warning(
                        "Online voice failed (%s); using the offline voice",
                        type(exc).__name__,
                    )
            self.ready.put((gen, text, audio))

    def _loop(self) -> None:
        import comtypes
        import sounddevice as sd

        comtypes.CoInitialize()
        while True:
            gen, text, audio = self.ready.get()
            if gen != self.gen:
                continue
            self.busy = True
            self.said.append((time.time(), text))
            try:
                if gen == self.gen:
                    if audio is not None:
                        with AUDIO_LOCK:
                            sd.play(*audio)
                            sd.wait()
                    else:
                        self._local(text, gen)
            except Exception:
                log.warning("Speaking failed", exc_info=True)
            finally:
                self.busy = False
                self.last_spoke = time.time()


# -- brain --------------------------------------------------------------------------------


def _persona(text: str) -> str:
    from ultron.server import llm

    text = lang.fill_name(llm.persona(text))
    creator = os.environ.get("ULTRON_CREATOR", "").strip()
    if creator:  # swapped in on this PC only, right before speaking
        text = re.sub(
            r"\bcreated by (my|your) creator\b",
            f"created by {creator}",
            text,
            flags=re.I,
        )
    return text


class Brain:
    def __init__(self, mouth: Mouth):
        self.mouth = mouth
        self.history: list[dict] = []

    @staticmethod
    def system_prompt() -> str:
        system = lang.t("desktop_system")
        reply_language = os.environ.get("ULTRON_REPLY_LANGUAGE", "").strip()
        # ULTRON_LANGUAGE=it already says "always in Italian": never add a second language.
        if not reply_language or lang.current() == "it":
            return system
        return f"{system} Always reply in {reply_language}, whatever language the request is in."

    def ask(self, text: str, on_text=None) -> str:
        self.history.append({"role": "user", "content": text})
        messages = [
            {"role": "system", "content": self.system_prompt()},
            {"role": "user", "content": "Who are you, and are you made by NVIDIA?"},
            {
                "role": "assistant",
                "content": lang.t("who_am_i"),
            },
            *self.history[-12:],
        ]
        gen = self.mouth.gen
        full = pending = ""
        try:
            with httpx.stream(
                "POST",
                f"{API}/v1/ultron/reply/stream",
                timeout=180,
                json={"conversation_id": "desktop", "messages": messages},
            ) as r:
                r.raise_for_status()
                for delta in r.iter_text():
                    if gen != self.mouth.gen:  # interrupted
                        break
                    full += delta
                    pending += delta
                    while m := re.match(r"^([\s\S]*?[.!?…।])(\s+)", pending):
                        self.mouth.say(_persona(m.group(1)))
                        pending = pending[m.end() :]
        except Exception as exc:
            log.warning("Brain request failed: %s", exc)
            full = full or lang.t("brain_down")
            pending = pending or full
        if gen == self.mouth.gen:
            self.mouth.say(_persona(pending))
        # History goes back to the cloud, so it keeps "my creator" (no name).
        self.history.append({"role": "assistant", "content": full.strip()})
        return full


# -- ears ------------------------------------------------------------------------------------


def pick_mic(wanted: str) -> int | None:
    import sounddevice as sd

    mme = next(i for i, h in enumerate(sd.query_hostapis()) if h["name"] == "MME")
    mics = [
        (i, d["name"])
        for i, d in enumerate(sd.query_devices())
        if d["max_input_channels"] > 0 and d["hostapi"] == mme
    ]
    if wanted:
        hit = next((i for i, n in mics if wanted.lower() in n.lower()), None)
        if hit is not None:
            return hit
    default = sd.default.device[0]
    if (
        default is not None
        and default >= 0
        and not _VIRTUAL.search(sd.query_devices(default)["name"])
    ):
        return default
    return next((i for i, n in mics if not _VIRTUAL.search(n)), None)


def list_mics() -> list[str]:
    import sounddevice as sd

    mme = next(i for i, h in enumerate(sd.query_hostapis()) if h["name"] == "MME")
    return [
        d["name"]
        for d in sd.query_devices()
        if d["max_input_channels"] > 0
        and d["hostapi"] == mme
        and not _VIRTUAL.search(d["name"])
    ]


# "Learn my voice" opens the voice setup in the window (recording there, never by ear:
# by ear it learned Ultron's own prompts). The server answers it and "forget my voice".
_LEARN = re.compile(r"\b(learn|train on|record|set up|remember) my voice\b", re.I)


class Ears:
    def __init__(self, app: UltronApp):
        self.app = app
        self.restart = threading.Event()

    def _models(self):
        WhisperModel = light_whisper.load().WhisperModel

        # No ready-made offline "Ultron" detector exists, so a tiny Whisper model checks the
        # first moment of every burst of speech (~0.3 s on an idle CPU), then base.en hears the rest.
        cfg = stt_fast.stt_config()
        if lang.current() != "it":  # English: exactly as before the Italian work
            wake = WhisperModel(
                cfg.wake_model, device="cpu", compute_type="int8", cpu_threads=2
            )
            stt = WhisperModel(cfg.stt_model, device="cpu", compute_type="int8")
            return wake, stt
        threads = stt_fast.cpu_threads()
        wake = WhisperModel(
            cfg.wake_model, device="cpu", compute_type="int8", cpu_threads=threads
        )
        stt = WhisperModel(
            cfg.stt_model, device="cpu", compute_type="int8", cpu_threads=threads
        )
        stt_fast.warm(wake)
        stt_fast.warm(stt)
        return wake, stt

    @staticmethod
    def burst_text(wake, audio: np.ndarray) -> str:
        segs, _ = wake.transcribe(
            audio,
            language=stt_fast.stt_config().language,
            beam_size=1,
            hotwords="Ultron",
            without_timestamps=True,
        )
        heard = " ".join(seg.text for seg in segs)
        log.info("Burst: %r", heard.strip()[:80])
        return heard

    def run(self) -> None:
        import sounddevice as sd

        wake, stt = self._models()
        # Both leave memory when nobody has spoken for a while. Silence never reaches a
        # model: the loop below only wakes them up for a loud enough sound.
        wake, stt = stt_fast.IdleModel(wake), stt_fast.IdleModel(stt)
        log.info("Ears ready")
        trim.later(30)
        voice_id.ensure_model()  # first start: fetch it now, for the voice setup
        while True:
            self.restart.clear()
            dev = pick_mic(self.app.s["mic"])
            try:
                with sd.InputStream(
                    samplerate=SR,
                    channels=1,
                    dtype="int16",
                    blocksize=CHUNK,
                    device=dev,
                ) as stream:
                    log.info(
                        "Listening on %s",
                        sd.query_devices(dev)["name"]
                        if dev is not None
                        else "default mic",
                    )
                    self._loop(stream, wake, stt)
            except Exception:
                log.warning("Microphone error; retrying in 5 s", exc_info=True)
                self.app.set_state("error")
                time.sleep(5)
                # A dead stream (device reset, sleep, a mic unplugged) leaves PortAudio in a bad
                # state; reopening on top of it can corrupt memory and kill the app. Start it fresh.
                try:
                    with AUDIO_LOCK:
                        sd._terminate()
                        sd._initialize()
                except Exception:
                    log.warning("Audio reset failed", exc_info=True)

    def _loop(self, stream, wake, stt) -> None:
        s = self.app.s
        mouth = self.app.mouth
        noise = 300.0
        # The 0.4 s before the trigger: the soft start of "Ul-tron" is under the
        # loudness bar, and Whisper hears nothing without it.
        pre: collections.deque = collections.deque(maxlen=5)
        while not self.restart.is_set():
            chunk = stream.read(CHUNK)[0][:, 0]
            if not s["listening"] or self.app.hud_listening:
                self.app.set_state("paused")
                continue
            level = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2)))
            follow = (
                not mouth.speaking
                and time.time() - mouth.last_spoke < s["follow_up_s"]
                and self.app.conversing
            )
            # While Ultron talks (and for the room's echo just after) its own voice reaches the
            # mic, so only a much louder voice counts.
            echoing = mouth.speaking or time.time() - mouth.last_spoke < 0.6
            loud = level > max(noise * (6 if echoing else 3), 500)
            if follow and loud:
                self.app.set_state("hearing")
                self._hear(stream, stt, [*pre, chunk], noise, wake_word=False)
                pre.clear()
            elif loud:
                wake.preload()  # back in ~0.15 s, while the burst is still recording
                frames, quiet, peak = [chunk], 0, level
                # Up to 1.6 s, or until 0.48 s of silence. Staying in needs a lower bar than
                # getting in: a quiet laptop mic dips below the trigger level mid-word.
                while len(frames) < 20 and quiet < 6:
                    c = stream.read(CHUNK)[0][:, 0]
                    frames.append(c)
                    lv = float(np.sqrt(np.mean(c.astype(np.float32) ** 2)))
                    peak = max(peak, lv)
                    quiet = quiet + 1 if lv < max(noise * 1.8, 250) else 0
                audio = np.concatenate([*pre, *frames]).astype(np.float32) / 32768.0
                audio = np.concatenate(
                    [audio, np.zeros(SR // 4, np.float32)]
                )  # Whisper mishears clipped endings
                log.info(
                    "Wake burst %.2fs, peak %.0f, noise %.0f",
                    len(audio) / SR,
                    peak,
                    noise,
                )
                frames = [*pre, *frames]
                pre.clear()
                heard = self.burst_text(wake, audio)
                if _WAKE_ANY.search(heard) and voice_id.is_owner(audio):
                    mouth.stop()
                    self.app.set_state("hearing")
                    self._hear(stream, stt, frames, noise, wake_word=True)
                elif (
                    mouth.speaking
                    and is_barge_in(
                        heard, [t for at, t in mouth.said if time.time() - at < 20]
                    )
                    and voice_id.is_owner(audio)
                ):
                    # You talked over Ultron: stop and listen, no wake word needed.
                    log.info("Barge-in")
                    mouth.stop()
                    self.app.set_state("hearing")
                    self._hear(stream, stt, frames, noise, wake_word=False)
            else:
                pre.append(chunk)
                noise = noise * 0.98 + level * 0.02 if not mouth.speaking else noise
                self.app.set_state(
                    "speaking" if mouth.speaking else "follow" if follow else "idle"
                )

    @staticmethod
    def _transcribe(stt, audio: np.ndarray, should_stop=None) -> str:
        # With the words Ultron hears most: fewer mishearings.
        cfg = stt_fast.stt_config()
        segs, _ = stt.transcribe(
            audio,
            language=_stt_language(),
            beam_size=stt_fast.beam_for(len(audio) / SR),
            vad_filter=True,
            initial_prompt=cfg.hints,
            hotwords=os.environ.get("ULTRON_STT_HOTWORDS", "").strip() or None,
        )
        parts = []
        for (
            seg
        ) in segs:  # lazy generator: a stale speculation can stop between segments
            if should_stop is not None and should_stop():
                break
            parts.append(seg.text)
        return " ".join(parts).strip()

    def _hear(self, stream, stt, frames, noise, wake_word: bool) -> None:
        stt.preload()  # loads while you are still talking
        s = self.app.s
        start = last_voice = time.time()
        voiced = bool(frames)
        spec = (
            stt_fast.Speculative(
                lambda a: self._transcribe(stt, a),
                abortable=lambda a, stop: self._transcribe(stt, a, stop),
            )
            if lang.current() == "it"
            else None
        )
        while time.time() - start < 20:
            chunk = stream.read(CHUNK)[0][:, 0]
            frames.append(chunk)
            loud = float(np.sqrt(np.mean(chunk.astype(np.float32) ** 2))) > max(
                noise * 2.5, 400
            )
            if loud:
                last_voice, voiced = time.time(), True
            silent = time.time() - last_voice
            if voiced and silent > s["pause_s"]:
                break
            if spec is not None and voiced:
                spec.tick(loud, silent, frames)
            if not voiced and time.time() - start > 5:
                self.app.set_state("idle")
                if wake_word:
                    self.app.mouth.say(lang.fill_name(lang.t("yes_name")))
                    self.app.conversing = True
                return
        # No new speech since the speculation: reuse exactly the audio it covers. The
        # sub-threshold trailing frames are dropped, same as endpointing would trim them.
        covered = spec.covered if spec else None
        audio = (
            covered
            if covered is not None
            else np.concatenate(frames).astype(np.float32) / 32768.0
        )
        self.app.set_state("thinking")
        text = spec.result(audio) if spec else self._transcribe(stt, audio)
        text = _WAKE_PREFIX.sub("", text).strip()
        log.info("Heard: %s", text[:200])
        if not text or _HALLUCINATION.match(text):
            if wake_word:
                self.app.mouth.say(lang.fill_name(lang.t("yes_name")))
                self.app.conversing = True
            return
        if not voice_id.is_owner(audio):
            log.info("Ignored: not the owner's voice")
            return
        if _LEARN.search(text):
            open_hud()
        if self.app.mouth.echo(text):
            log.info("Ignored: Ultron's own voice")
            return
        if _STOP.match(text):
            self.app.mouth.stop()
            self.app.conversing = False
            return
        self.app.conversing = True
        threading.Thread(target=self.app.brain.ask, args=(text,), daemon=True).start()


# -- HUD window + floating widget ------------------------------------------------------------------

EDGE = next(
    (
        p
        for p in (
            Path(os.environ.get("ProgramFiles(x86)", ""))
            / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("ProgramFiles", ""))
            / "Microsoft/Edge/Application/msedge.exe",
        )
        if p.is_file()
    ),
    None,
)


def _hud_window() -> int:
    """The open HUD app window (Edge, titled just "Ultron"), or 0."""
    from ctypes import wintypes

    user32, found = ctypes.windll.user32, []

    def check(hwnd, _):
        title, cls = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(64)
        user32.GetWindowTextW(hwnd, title, 64)
        user32.GetClassNameW(hwnd, cls, 64)
        if title.value == "Ultron" and cls.value == "Chrome_WidgetWin_1":
            found.append(hwnd)
        return True

    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)(check)
    user32.EnumWindows(proc, 0)
    return found[0] if found else 0


def show_ram() -> None:
    """What uses the PC's memory, as a text file in Notepad."""

    def go() -> None:
        from ultron import ram

        file = HOME_DIR / "ram.txt"
        file.write_text(ram.report(), encoding="utf-8")
        subprocess.Popen(["notepad.exe", str(file)])  # nosemgrep

    threading.Thread(target=go, daemon=True, name="ultron-ram").start()


def open_hud() -> None:
    """Open the HUD in its own app window (no tabs, no address bar) once the web server
    is up, or bring the one already open to the front."""
    if hwnd := _hud_window():
        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        # Windows only lets a background app raise a window right after a key press.
        user32.keybd_event(0x12, 0, 0, 0)  # Alt down
        user32.keybd_event(0x12, 0, 2, 0)  # Alt up
        user32.SetForegroundWindow(hwnd)
        return

    def go():
        # Wait for Ultron's own HUD. Another app (e.g. a different vite site) may hold
        # the default port, so check the page itself, not just that the port is open.
        url = HUD
        for _ in range(240):  # after an update the HUD is built first
            env = os.environ.get("ULTRON_HUD_PORT", "")
            ports = [int(env)] if env.isdigit() else range(5173, 5183)
            # A closed port costs seconds on Windows if asked over HTTP: knock first.
            port = next((p for p in ports if _port_open(p, 0.25) and _is_hud(p)), None)
            if port:
                url = (
                    f"http://localhost:{port}/ultron?app=1"  # app=1: the page can float
                )
                break
            time.sleep(1)
        if EDGE:  # fixed exe paths, arg lists, no shell (semgrep false positive)
            subprocess.Popen(
                [str(EDGE), f"--app={url}", "--window-size=1280,820"],  # nosemgrep
                creationflags=NOWIN,
            )
        else:
            webbrowser.open(url)

    threading.Thread(target=go, daemon=True, name="ultron-open-hud").start()


_HUD_RECT: list[int] = []  # where the HUD window was before it floated


def float_hud(on: bool) -> None:
    """Vision mode while Ultron works on the PC: shrink the HUD window to a small camera
    that stays on top of every app (drag it by its title bar), then put it back."""
    from ctypes import wintypes

    user32, hwnd = ctypes.windll.user32, _hud_window()
    if not hwnd or on == bool(_HUD_RECT):
        return
    flags = 0x0010 | 0x0040  # SWP_NOACTIVATE | SWP_SHOWWINDOW: never steal focus
    pos = (
        ctypes.WINFUNCTYPE(  # typed, so HWND_TOPMOST (-1) reaches Windows as a pointer
            wintypes.BOOL,
            wintypes.HWND,
            wintypes.HWND,
            *[ctypes.c_int] * 4,
            wintypes.UINT,
        )(("SetWindowPos", user32))
    )
    if on:
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        _HUD_RECT[:] = [r.left, r.top, r.right - r.left, r.bottom - r.top]
        user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE: un-maximize first
        work = wintypes.RECT()
        user32.SystemParametersInfoW(0x30, 0, ctypes.byref(work), 0)  # SPI_GETWORKAREA
        k = user32.GetDpiForSystem() / 96
        w, h = round(400 * k), round(290 * k)
        x, y = work.right - w - round(16 * k), work.bottom - h - round(16 * k)
        pos(hwnd, -1, x, y, w, h, flags)  # HWND_TOPMOST
    else:
        pos(hwnd, -2, *_HUD_RECT, flags)  # HWND_NOTOPMOST
        _HUD_RECT.clear()


def orb_look(state: str) -> tuple[str, bool]:
    """(which loop shows this state, in grey?): grey while starting or with the mic off."""
    name = {"follow": "hearing", "starting": "idle", "paused": "idle"}.get(state, state)
    return name, state in ("starting", "paused")


def orb_frames(look: tuple[str, bool], size: int) -> list:
    """The floating orb: loops rendered from the HUD's v3 neural orb (scripts/make_widget_orb.py)."""
    from PIL import Image, ImageOps, ImageSequence

    name, grey = look
    frames = []
    with Image.open(Path(__file__).with_name("widget_orb") / f"{name}.webp") as im:
        for f in ImageSequence.Iterator(im):
            f = f.convert("RGBA").resize((size, size), Image.LANCZOS)
            if grey:
                f = Image.merge(
                    "RGBA",
                    (*ImageOps.grayscale(f).convert("RGB").split(), f.getchannel("A")),
                )
            frames.append(f)
    return frames


class Looks:
    """The orb's pictures: each loop is drawn when first needed, off the UI thread, and
    forgotten once Ultron has been calm for a while (~4-8 MB each)."""

    KEEP_S = 60

    def __init__(self, size: int, photo, draw=orb_frames, now=time.time) -> None:  # noqa: ANN001
        self.size, self.photo, self.draw, self.now = size, photo, draw, now
        self.ready: dict[tuple[str, bool], list] = {}  # what Tk shows
        self.drawn: dict[tuple[str, bool], list] = {}  # waiting for the UI thread
        self.busy: set[tuple[str, bool]] = set()
        self.used: dict[tuple[str, bool], float] = {}

    def _draw(self, look: tuple[str, bool]) -> None:
        try:
            self.drawn[look] = self.draw(look, self.size)
        except Exception:  # stays in `busy`: a file that can't be read won't later
            log.exception("Orb rendering failed")
        else:
            self.busy.discard(look)

    def get(self, state: str) -> list:
        """Frames for this state; the previous look stands in while they are drawn."""
        look = orb_look(state)
        if look not in self.ready and look in self.drawn:
            self.ready[look] = [self.photo(f) for f in self.drawn.pop(look)]
        if look not in self.ready:
            if look not in self.busy:
                self.busy.add(look)
                threading.Thread(target=self._draw, args=(look,), daemon=True).start()
            return self.ready[max(self.used, key=self.used.get)] if self.used else []
        self.used[look] = now = self.now()
        for old in [k for k, at in self.used.items() if now - at > self.KEEP_S]:
            del self.used[old], self.ready[old]
        return self.ready[look]


def widget_label_font(size: int) -> tuple[str, int, str]:
    """Font for the "ULTRON" label under the orb, which is ``size`` pixels wide.

    ``size`` is already scaled to real pixels for the display DPI. Tk reads a
    positive font size as points and scales points by the DPI again, so the
    size is given in pixels instead (a negative size). At 96 DPI the 15 pt
    label is 20 px tall, and it keeps that share of the orb at any scale.
    """
    return ("Segoe UI", -max(13, round(size * 0.16 * 96 / 72)), "bold")


def full_screen() -> bool:
    """A full-screen game, video or presentation covers the desktop."""
    state = ctypes.c_int(0)
    try:
        ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
    except (AttributeError, OSError):
        return False
    return state.value in (2, 3, 4)  # QUNS_BUSY, D3D full screen, presentation


class Widget:
    """Small always-on-top orb: dim when idle, bright while you talk to Ultron. Click = open Ultron, drag = move."""

    KEY = "#010203"  # this colour is see-through on Windows
    ALPHA = {
        "idle": 0.9,
        "follow": 1.0,
        "hearing": 1.0,
        "thinking": 1.0,
        "speaking": 1.0,
        "paused": 0.55,
        "error": 0.9,
        "starting": 0.6,
    }
    ACTIVE = ("hearing", "thinking", "speaking", "follow")
    SIZE = 96

    def __init__(self, app: UltronApp):
        import tkinter as tk

        self.app = app
        self.SIZE = round(
            96 * ctypes.windll.user32.GetDpiForSystem() / 96
        )  # same look at any display scale
        self.root = tk.Tk()
        self.root.withdraw()
        self.win = tk.Toplevel(self.root)
        self.win.overrideredirect(True)
        self.win.attributes(
            "-topmost", True, "-transparentcolor", self.KEY, "-alpha", 0.4
        )
        self.win.configure(bg=self.KEY)
        self.LABEL_H = round(self.SIZE * 0.3)
        self.canvas = tk.Canvas(
            self.win,
            width=self.SIZE,
            height=self.SIZE + self.LABEL_H,
            bg=self.KEY,
            highlightthickness=0,
            bd=0,
        )
        self.canvas.pack()
        self.img = self.canvas.create_image(0, 0, anchor="nw")
        # "ULTRON" under the orb — shadow first for legibility on any wallpaper.
        font = widget_label_font(self.SIZE)
        ty = self.SIZE + self.LABEL_H // 2
        self.canvas.create_text(
            self.SIZE // 2 + 1, ty + 1, text="ULTRON", fill="#1a0202", font=font
        )
        self.canvas.create_text(
            self.SIZE // 2, ty, text="ULTRON", fill="#ff3b2e", font=font
        )
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x, y = app.s.get("widget_pos") or (sw - self.SIZE - 24, sh - self.SIZE - 90)
        # keep it on screen, counting every monitor (the virtual desktop)
        m = ctypes.windll.user32.GetSystemMetrics
        vx, vy, vw, vh = m(76), m(77), m(78), m(79)
        x, y = (
            min(max(vx, x), vx + vw - self.SIZE),
            min(max(vy, y), vy + vh - self.SIZE),
        )
        self.win.geometry(f"{self.SIZE}x{self.SIZE + self.LABEL_H}+{x}+{y}")
        from PIL import ImageTk

        self.looks = Looks(self.SIZE, ImageTk.PhotoImage)
        self.tick, self.press, self.shown = 0, None, None
        self.covered, self.next_look = False, 0.0
        self._pill_init(tk, sw)
        self.menu = tk.Menu(self.win, tearoff=0)
        self.menu.add_command(label=_say("open"), command=open_hud)
        self.menu.add_command(label=_say("hide"), command=app.toggle_widget)
        for ev, fn in (
            ("<ButtonPress-1>", self._down),
            ("<B1-Motion>", self._drag),
            ("<ButtonRelease-1>", self._up),
            ("<Button-3>", lambda e: self.menu.tk_popup(e.x_root, e.y_root)),
        ):
            self.canvas.bind(ev, fn)
        self._frame()

    def _pill_init(self, tk, sw: int) -> None:  # noqa: ANN001
        """Pilot mode's pill (drawn by pilot_pill): top centre, see-through to clicks."""
        from ultron import pilot_pill

        self.pill_k = self.SIZE / 96
        w, h = round(pilot_pill.W * self.pill_k), round(pilot_pill.H * self.pill_k)
        self.pill = tk.Toplevel(self.root)
        self.pill.overrideredirect(True)
        self.pill.attributes("-topmost", True, "-transparentcolor", self.KEY)
        self.pill.configure(bg=self.KEY)
        self.pill_label = tk.Label(self.pill, bg=self.KEY, bd=0, highlightthickness=0)
        self.pill_label.pack()
        self.pill.geometry(f"{w}x{h}+{(sw - w) // 2}+{round(10 * self.pill_k)}")
        self.pill.withdraw()
        self.pill_shown = False
        self.pill_last: tuple = ()
        self.pill.update_idletasks()
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(self.pill.winfo_id())
        ex = user32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE: layered, click-through
        user32.SetWindowLongW(hwnd, -20, ex | 0x80000 | 0x20)

    def _pill_frame(self) -> None:
        from PIL import ImageTk

        from ultron import pilot_pill

        status, info = self.app.pilot, self.app.pilot_info
        if bool(status) != self.pill_shown:
            (self.pill.deiconify if status else self.pill.withdraw)()
            self.pill_shown = bool(status)
        if not status:
            return
        working = pilot_pill.mood(status) == "busy" and status != "ready"
        secs = (
            time.time() - info["since"] if working and info["since"] else info["took"]
        )
        frame = (status, info["step"], round(secs, 1), self.tick if working else 0)
        if frame == self.pill_last:  # idle: nothing moves, nothing to draw
            return
        self.pill_last = frame
        self.pill.attributes("-topmost", True)
        img = pilot_pill.render(status, info["step"], secs, self.tick, self.pill_k)
        self.pill_img = ImageTk.PhotoImage(img)  # kept: Tk drops unreferenced images
        self.pill_label.configure(image=self.pill_img)

    def _down(self, e):
        self.press = [e.x_root, e.y_root, self.win.winfo_x(), self.win.winfo_y(), False]

    def _drag(self, e):
        x0, y0, wx, wy, moved = self.press
        dx, dy = e.x_root - x0, e.y_root - y0
        if moved or abs(dx) + abs(dy) > 4:
            self.press[4] = True
            self.win.geometry(f"+{wx + dx}+{wy + dy}")

    def _up(self, _e):
        if self.press and self.press[4]:
            self.app.s["widget_pos"] = [self.win.winfo_x(), self.win.winfo_y()]
            save_settings(self.app.s)
        else:
            open_hud()
        self.press = None

    def _frame(self):
        if self.app.done:
            self.root.destroy()
            return
        self._pill_frame()
        state = self.app.state or "starting"
        talking = state in self.ACTIVE
        now = time.time()
        if now >= self.next_look:  # every 2 s: both ask Windows
            self.next_look = now + 2
            self.covered = full_screen()
            if self.shown:
                self.win.attributes("-topmost", True)
        # Over a full-screen game or video the orb only shows while you talk to it: a
        # window on top costs the game frames.
        visible = self.app.s.get("widget", True) and (talking or not self.covered)
        if visible != self.shown:
            (self.win.deiconify if visible else self.win.withdraw)()
            self.shown, self.alpha = visible, None
        if visible:
            if self.alpha != self.ALPHA[state]:
                self.alpha = self.ALPHA[state]
                self.win.attributes("-alpha", self.alpha)
            if frames := self.looks.get(state):
                self.tick += 1
                image = frames[self.tick % len(frames)]
                self.canvas.itemconfigure(self.img, image=image)
        busy = self.pill_shown or (visible and talking)
        # calm states turn slowly; hidden, only a change of state matters
        self.root.after(70 if busy else 140 if visible else 250, self._frame)

    def run(self):
        self.root.mainloop()


# -- texts of the tray and the widget -----------------------------------------------

_TEXTS = {  # (Italian, English)
    "open": ("Apri Ultron", "Open Ultron"),
    "hide": ("Nascondi questa sfera", "Hide this widget"),
    "widget": ("Sfera sullo schermo", "Floating widget"),
    "listen": ('Ascolto ("Ultron")', 'Listening ("Ultron")'),
    "private": ("Voce privata (offline, robotica)", "Private voice (offline, robotic)"),
    "mic": ("Microfono", "Microphone"),
    "autostart": ("Avvia con Windows", "Start with Windows"),
    "pilot": ("Modalità pilota (guido io il PC)", "Pilot mode (I drive the PC)"),
    "ram": ("Cosa occupa la RAM?", "What uses the memory?"),
    "quit": ("Chiudi Ultron", "Quit Ultron"),
    "idle": ('Ultron: di\' "Ultron"', 'Ultron: say "Ultron"'),
    "follow": ("Ultron: ti ascolto ancora", "Ultron: listening for your follow-up"),
    "hearing": ("Ultron: ti sento", "Ultron: hearing you"),
    "thinking": ("Ultron: ci penso", "Ultron: thinking"),
    "speaking": ("Ultron: parlo", "Ultron: speaking"),
    "paused": ("Ultron: microfono spento", "Ultron: microphone off"),
    "error": (
        "Ultron: problema col microfono (vedi desktop.log)",
        "Ultron: microphone problem (see desktop.log)",
    ),
    "starting": ("Ultron: mi avvio", "Ultron: starting up"),
}


def _say(key: str) -> str:
    return _TEXTS[key][lang.current() != "it"]


# -- tray app -----------------------------------------------------------------------------------


class UltronApp:
    COLORS = {
        "idle": (255, 40, 30),
        "follow": (255, 90, 40),
        "hearing": (255, 70, 50),
        "thinking": (255, 150, 30),
        "speaking": (255, 30, 20),
        "paused": (110, 110, 110),
        "error": (180, 0, 200),
        "starting": (110, 110, 110),
    }

    def __init__(self):
        self.started = time.time()
        self.s = load_settings()
        self.mouth = Mouth(self.s)
        self.brain = Brain(self.mouth)
        self.ears = Ears(self)
        self.hud_listening = False
        self.pilot = ""  # Pilot mode's status while it is on ("" = off)
        self.pilot_info = {"step": 0, "since": 0.0, "took": 0.0}
        self.conversing = False
        self.state = ""
        self.icon = None
        self.done = False

    def _image(self, rgb):
        from PIL import Image, ImageDraw

        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((4, 4, 60, 60), outline=rgb + (255,), width=6)
        d.ellipse((22, 22, 42, 42), fill=rgb + (255,))
        return img

    def set_state(self, state: str) -> None:
        if state == self.state or self.icon is None:
            return
        self.state = state
        report_state(state)
        self.icon.icon = self._image(self.COLORS[state])
        self.icon.title = _say(state)

    def _events(self) -> None:
        """Speak reminders / morning brief and pause while the HUD listens."""
        vision = False
        http = httpx.Client(timeout=5)  # kept: a new one each time loads certificates
        while True:
            try:
                d = http.get(
                    f"{API}/v1/ultron/events", params={"client": "desktop"}
                ).json()
                self.hud_listening = bool(d.get("hud_listening"))
                vision = bool(d.get("vision_on"))
                float_hud(vision and bool(d.get("vision_mini")))
                self.pilot = (
                    (d.get("pilot_status") or "ready") if d.get("pilot_on") else ""
                )
                self.pilot_info = {
                    k: d.get(f"pilot_{k}") or 0 for k in ("step", "since", "took")
                }
                if d.get("restart_at", 0) > self.started:  # "Ultron, restart yourself"
                    self._restart()
                for ev in d.get("events", []):
                    if (
                        time.time() - ev.get("ts", 0) < 600
                    ):  # don't read out stale reminders
                        self.mouth.say(_persona(ev["text"]))
                        if self.icon is not None:
                            self.icon.notify(lang.fill_name(ev["text"])[:250], "Ultron")
            except Exception:
                pass
            # the float and Pilot's pill follow quickly
            time.sleep(1 if vision or self.pilot else 2)

    def _restart(self) -> None:
        """Finish speaking, stop the services this app started, and exit: the watchdog
        starts a fresh copy, which starts the server again on the current code.
        ponytail: a server this app didn't start keeps running its old code."""
        end = time.time() + 15
        while self.mouth.speaking and time.time() < end:
            time.sleep(0.2)
        log.info("Restarting on request")
        stop_services()
        stop_server()
        os._exit(3)  # nonzero: the watchdog restarts us

    def _set_pilot(self, on: bool) -> None:
        try:
            r = httpx.post(f"{API}/v1/ultron/pilot", params={"on": on}, timeout=5)
            self.pilot = ("ready" if r.json().get("on") else "") if r.is_success else ""
            self.mouth.say(r.json().get("say", ""))
        except Exception:
            log.warning("Couldn't switch Pilot mode", exc_info=True)

    def _toggle(self, key: str):
        def fn(_icon, _item):
            self.s[key] = not self.s[key]
            save_settings(self.s)
            if key == "listening" and not self.s[key]:
                self.mouth.stop()

        return fn

    def _set_mic(self, name: str):
        def fn(_icon, _item):
            self.s["mic"] = name
            save_settings(self.s)
            self.ears.restart.set()

        return fn

    def menu(self):
        import pystray
        from pystray import MenuItem as Item

        mics = [
            Item(
                n,
                self._set_mic(n),
                checked=lambda _i, n=n: self.s["mic"] == n,
                radio=True,
            )
            for n in list_mics()
        ]
        return pystray.Menu(
            Item(_say("open"), lambda *_: open_hud(), default=True),
            Item(
                _say("widget"),
                lambda *_: self.toggle_widget(),
                checked=lambda _i: self.s.get("widget", True),
            ),
            Item(
                _say("listen"),
                self._toggle("listening"),
                checked=lambda _i: self.s["listening"],
            ),
            Item(
                _say("private"),
                self._toggle("private_voice"),
                checked=lambda _i: self.s["private_voice"],
            ),
            Item(_say("mic"), pystray.Menu(*mics)),
            Item(
                _say("autostart"),
                lambda *_: set_autostart(not autostart_on()),
                checked=lambda _i: autostart_on(),
            ),
            Item(
                _say("pilot"),
                lambda *_: self._set_pilot(not self.pilot),
                checked=lambda _i: bool(self.pilot),
            ),
            Item(_say("ram"), lambda *_: show_ram()),
            pystray.Menu.SEPARATOR,
            Item(_say("quit"), self.quit),
        )

    def toggle_widget(self) -> None:
        self.s["widget"] = not self.s.get("widget", True)
        save_settings(self.s)

    def quit(self, icon, _item) -> None:
        self.mouth.stop()
        stop_services()
        self.done = True
        icon.stop()

    def _boot(self) -> None:
        self.set_state("starting")
        ensure_services()
        # Online as soon as the brain answers; the voice models keep loading in the background.
        self.set_state("idle")
        threading.Thread(target=self._events, daemon=True, name="ultron-events").start()
        threading.Thread(target=self.ears.run, daemon=True, name="ultron-ears").start()
        self.mouth.say(lang.fill_name(lang.t("online")))

    def run(self) -> None:
        import pystray

        self.icon = pystray.Icon(
            "ultron",
            self._image(self.COLORS["starting"]),
            _say("starting"),
            self.menu(),
        )
        threading.Thread(target=self._boot, daemon=True, name="ultron-boot").start()
        self.icon.run_detached()  # tray runs in the background; the widget needs the main thread
        Widget(self).run()


def main() -> None:
    desktop_watchdog.setup_logging()
    logging.getLogger("httpx").setLevel(logging.WARNING)  # no line for every poll
    # One copy only (a second one would answer every question twice).
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\UltronDesktop")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        if "--open" in sys.argv:  # already running: the shortcut just opens the window
            open_hud()
            time.sleep(3)
        return
    try:  # draw the orb at real pixels (sharp) instead of letting Windows stretch it
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    load_env()
    if "--open" in sys.argv:  # from the icon; not when Windows starts Ultron: ~200 MB
        open_hud()
    try:
        UltronApp().run()
    except Exception:
        log.exception("Ultron desktop crashed")
        raise


if __name__ == "__main__":
    if "--check" in sys.argv:  # quick self-check, no mic or tray
        assert (
            _WAKE_PREFIX.sub("", "Hey Ultron, what's the time?").strip()
            == "what's the time?"
        )
        assert (
            _WAKE_PREFIX.match(" He Ultron")
            and _WAKE_PREFIX.match("Altron.")
            and not _WAKE_PREFIX.match("Ultraviolet light")
        )
        assert _HALLUCINATION.match("Thank you.") and not _HALLUCINATION.match(
            "thank you for the help"
        )
        assert _STOP.match("stop") and not _STOP.match("stop the music")
        assert (
            _WAKE_PREFIX.sub("", "Ehi Ultron, che ore sono?").strip() == "che ore sono?"
            and _WAKE_PREFIX.sub("", "Ok Ultròn apri Chrome").strip() == "apri Chrome"
            and _WAKE_PREFIX.sub("", "Ciao Altron, alza il volume").strip()
            == "alza il volume"
        )
        assert _HALLUCINATION.match("Sottotitoli creati dalla comunità Amara.org")
        assert _HALLUCINATION.match("Grazie per la visione.")
        assert all(_STOP.match(w) for w in ("basta", "fermati", "zitto", "silenzio"))
        assert not _STOP.match("basta con la musica rock domani")
        print("mic:", pick_mic(""), list_mics())
        print("desktop checks ok")
    else:
        main()
