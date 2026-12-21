"""Startup checklist logic: pure checks with injectable dependencies.

Every check returns a CheckResult (Italian texts for the user). Key values never
appear in ``why``, ``todo`` or ``detail``.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import traceback
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

import httpx
import psutil

Status = Literal["pending", "running", "ok", "warn", "fail"]

BLOCKING = {"python", "server"}

PROVIDER_TIMEOUT = 5
OLLAMA = "http://127.0.0.1:11434"
DEFAULT_LOCAL_MODEL = "qwen3.5:2b"  # same default as ultron_brain.LOCAL_MODEL
STALE_AFTER = 120  # seconds: younger copies may still be starting up
TAIL_BYTES = 64 * 1024
HEALTH_WINDOW = 10  # seconds a copy gets to answer before it counts as dead
KEYS_HEADER = "# Ultron - file delle chiavi"

_DISPLAY = {
    "openai": "OpenAI",
    "gemini": "Gemini",
    "claude": "Claude",
    "glm": "GLM",
    "deepseek": "DeepSeek",
    "openrouter": "OpenRouter",
    "nvidia": "NVIDIA",
    "custom": "personalizzata",
}

_INSTALL_CMD = (
    "Esegui nella cartella del progetto: "
    "uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser"
)


@dataclass
class CheckResult:
    key: str  # "python","keys","provider","ollama","stale","server","hud","mic"
    title: str
    status: Status = "pending"
    why: str = ""  # causa, italiano
    todo: str = ""  # cosa fare, italiano
    fix: str | None = None  # "pull_model" | "open_keys" | "relink_whatsapp"
    fix_label: str = ""  # testo del pulsante
    detail: str = ""  # testo tecnico per "Copia errore" (senza segreti)


def read_keys(path: Path) -> dict[str, str]:
    """Like ultron_desktop.load_env: utf-8-sig, skip comments/empty, last wins."""
    out: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return out
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            if v.strip():
                out[k.strip()] = v.strip()
    return out


def _providers() -> dict[str, tuple[str, str, str]]:
    from ultron.server.ultron_brain import PROVIDERS

    return PROVIDERS


def check_python() -> CheckResult:
    r = CheckResult("python", "Python e dipendenze")
    try:
        import ultron.server.ultron_brain  # noqa: F401
        import ultron.ultron_desktop  # noqa: F401
    except Exception:
        r.status = "fail"
        r.why = "Mancano pezzi di Python necessari a Ultron"
        r.todo = _INSTALL_CMD
        r.detail = traceback.format_exc()
        return r
    r.status = "ok"
    return r


def check_keys(path: Path) -> CheckResult:
    r = CheckResult("keys", "File delle chiavi")
    if not path.is_file():
        r.status = "fail"
        r.why = "Non trovo il file delle chiavi"
        r.todo = f"Crea il file cloud-keys.env in {path.parent}"
        r.fix, r.fix_label = "open_keys", "Apri file"
        r.detail = f"File mancante: {path}"
        return r
    env = read_keys(path)
    name = env.get("ULTRON_PROVIDER", "").strip().lower()
    try:
        providers = _providers()
    except Exception:
        providers = {}
    if name in providers:
        key_name = providers[name][1]
        if not env.get(key_name):
            r.status = "fail"
            r.why = f"Il provider {name} è scelto ma manca la chiave"
            r.todo = f"Aggiungi {key_name}=... in cloud-keys.env"
            r.fix, r.fix_label = "open_keys", "Apri file"
            r.detail = f"Chiave mancante: {key_name} (provider {name})"
            return r
    r.status = "ok"
    return r


def _provider_title(env: dict[str, str]) -> str:
    """Row title check_provider will use for this env (same label logic)."""
    name = env.get("ULTRON_PROVIDER", "").strip().lower()
    try:
        known = name in _providers()
    except Exception:
        return "Chiave del provider valida"
    if known:
        return f"Chiave {_DISPLAY.get(name, name.capitalize())} valida"
    if env.get("OMNIROUTE_URL", "").strip() or env.get("OMNIROUTE_API_KEY", "").strip():
        return "Chiave OmniRoute valida"
    return "Chiave del provider valida"


def _omniroute_launcher(env: dict[str, str]) -> Path | None:
    """Where ultron_desktop looks for the local OmniRoute launcher (npm global)."""
    appdata = env.get("APPDATA", "").strip() or os.environ.get("APPDATA", "").strip()
    return Path(appdata) / "npm" / "omniroute.cmd" if appdata else None


def check_provider(
    env: dict[str, str],
    http: Any = httpx,
    exists: Callable[[Path], bool] = lambda p: p.exists(),
) -> CheckResult:
    name = env.get("ULTRON_PROVIDER", "").strip().lower()
    try:
        providers = _providers()
    except Exception as e:
        return CheckResult(
            "provider",
            "Chiave del provider valida",
            "warn",
            why="Non riesco a leggere l'elenco dei provider",
            todo="Controlla l'installazione di Python e dipendenze",
            detail=f"Import ultron.server.ultron_brain fallito: {type(e).__name__}",
        )
    # ULTRON_PROVIDER absent or unknown: ultron_brain talks to OmniRoute instead.
    omniroute = bool(
        env.get("OMNIROUTE_URL", "").strip() or env.get("OMNIROUTE_API_KEY", "").strip()
    )
    if name not in providers:
        if omniroute:
            return CheckResult(
                "provider",
                "Chiave OmniRoute valida",
                "ok",
                why="Uso OmniRoute",
                detail="OmniRoute configurato, nessuna verifica di rete",
            )
        launcher = None if name else _omniroute_launcher(env)
        if launcher is not None and exists(launcher):
            # ultron_brain defaults to a local OmniRoute (127.0.0.1:20128), which
            # ultron_desktop starts from this launcher. Offline: no HTTP here.
            return CheckResult(
                "provider",
                "Chiave del provider valida",
                "ok",
                why="Userò OmniRoute locale",
                detail=f"OmniRoute locale trovato: {launcher.name}",
            )
        return CheckResult(
            "provider",
            "Chiave del provider valida",
            "warn",
            why="Nessun cervello cloud configurato: userò solo il modello locale",
            todo="Per il cloud imposta ULTRON_PROVIDER e la chiave in cloud-keys.env",
            fix="open_keys",
            fix_label="Apri file",
        )

    base, key_name, _model = providers[name]
    label = _DISPLAY.get(name, name.capitalize())
    r = CheckResult("provider", f"Chiave {label} valida")
    key = env.get(key_name, "").strip()
    if not key:
        r.status = "warn"
        r.why = "Manca la chiave: userò il modello locale"
        r.todo = f"Aggiungi {key_name}=... in cloud-keys.env"
        r.fix, r.fix_label = "open_keys", "Apri file"
        r.detail = f"Chiave mancante: {key_name}"
        return r
    base = env.get("ULTRON_API_BASE", base).rstrip("/")
    if name == "openrouter":
        url = "https://openrouter.ai/api/v1/key"
    elif base:
        url = f"{base}/models"
    else:
        r.status = "warn"
        r.why = "Manca l'indirizzo del provider (ULTRON_API_BASE)"
        r.todo = "Aggiungi ULTRON_API_BASE=... in cloud-keys.env"
        r.fix, r.fix_label = "open_keys", "Apri file"
        return r
    host = url.split("/")[2]
    try:
        resp = http.get(
            url, headers={"Authorization": f"Bearer {key}"}, timeout=PROVIDER_TIMEOUT
        )
    except Exception as e:
        r.status = "warn"
        r.why = (
            "Non riesco a verificare la chiave (niente internet): "
            "userò il modello locale se serve"
        )
        r.todo = "Controlla la connessione a internet"
        r.detail = f"{type(e).__name__} verso {host}"
        return r
    code = resp.status_code
    r.detail = f"HTTP {code} da {host}"
    if code in (401, 403):
        r.status = "fail"
        r.why = "Il provider dice: chiave sbagliata o revocata"
        r.todo = f"Controlla {key_name} in cloud-keys.env"
        r.fix, r.fix_label = "open_keys", "Apri file"
    elif code in (402, 429):
        r.status = "warn"
        r.why = "Il provider dice: credito o limite esaurito: userò il modello locale"
        r.todo = "Ricarica il credito o attendi il rinnovo del limite"
    elif 200 <= code < 300:
        r.status = "ok"
    else:
        r.status = "warn"
        r.why = (
            f"Il provider ha risposto con un errore ({code}): userò il locale se serve"
        )
        r.todo = "Riprova tra poco"
    return r


def _no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _local_model(env: dict[str, str]) -> str:
    return env.get("OMNIROUTE_LOCAL_FALLBACK", "").strip() or DEFAULT_LOCAL_MODEL


def check_ollama(
    env: dict[str, str],
    http: Any = httpx,
    which=shutil.which,
    popen=subprocess.Popen,
    sleep=time.sleep,
) -> CheckResult:
    r = CheckResult("ollama", "Ollama e modello locale")
    model = _local_model(env)
    tags_url = f"{OLLAMA}/api/tags"

    def probe():
        try:
            return http.get(tags_url, timeout=2)
        except Exception:
            return None

    resp = probe()
    if resp is None:
        if not which("ollama"):
            r.status = "warn"
            r.why = (
                "Ollama non è installato: senza internet Ultron non potrà rispondere"
            )
            r.todo = "Installa Ollama da ollama.com se vuoi usare Ultron offline"
            return r
        try:
            popen(["ollama", "serve"], creationflags=_no_window())
        except Exception as e:
            r.status = "warn"
            r.why = "Non riesco ad avviare Ollama"
            r.todo = "Apri Ollama dal menu Start"
            r.detail = f"{type(e).__name__} avviando ollama serve"
            return r
        for _ in range(10):
            sleep(1)
            resp = probe()
            if resp is not None:
                break
    if resp is None:
        r.status = "warn"
        r.why = "Ollama non risponde: senza internet Ultron non potrà rispondere"
        r.todo = "Apri Ollama dal menu Start e premi Riprova"
        return r
    try:
        names = {m.get("name", "") for m in resp.json().get("models", [])}
    except Exception:
        names = set()
    if model in names or f"{model}:latest" in names:
        r.status = "ok"
        return r
    r.status = "warn"
    r.why = f"Manca il modello locale {model}"
    r.todo = "Scaricalo una volta sola (serve internet), poi Ultron funziona offline"
    r.fix = "pull_model"
    r.fix_label = (
        "Scarica (2,7 GB)" if model == DEFAULT_LOCAL_MODEL else f"Scarica {model}"
    )
    r.detail = f"Modello mancante: {model}"
    return r


def _tcp_open(host: str, port: int, timeout: float = 0.25) -> bool:
    """Fast prefilter: is anything listening? (skips slow HTTP on dead ports)"""
    try:
        socket.create_connection((host, port), timeout).close()
        return True
    except OSError:
        return False


def _ultron_port(http: Any, tcp: Callable[[str, int], bool] = _tcp_open) -> int | None:
    """Port of the local Ultron server (8000-8009), or None."""
    # Same marker as ultron_desktop._is_ultron (not imported: Windows-only deps).
    for port in range(8000, 8010):
        if not tcp("127.0.0.1", port):
            continue
        try:
            if (
                "available"
                in http.get(
                    f"http://127.0.0.1:{port}/v1/speech/health", timeout=2
                ).json()
            ):
                return port
        except Exception:
            continue
    return None


def _healthy_ultron(http: Any, tcp: Callable[[str, int], bool] = _tcp_open) -> bool:
    return _ultron_port(http, tcp) is not None


def check_stale(
    http: Any = httpx,
    procs: Callable[[], Iterable[Any]] = psutil.process_iter,
    now=time.time,
    sleep=time.sleep,
    tcp: Callable[[str, int], bool] = _tcp_open,
) -> CheckResult:
    r = CheckResult("stale", "Copia di Ultron in esecuzione")
    try:
        candidates = list(procs())
    except Exception:
        candidates = []
    mine: list[Any] = []
    ages: list[float] = []
    for p in candidates:
        try:
            if "ultron.ultron_desktop" not in " ".join(p.cmdline()):
                continue
            ages.append(now() - p.create_time())
            mine.append(p)
        except Exception:  # vanished, access denied, ...
            continue
    r.status = "ok"
    if not mine:
        return r  # nothing to judge: no network calls at all
    if min(ages) <= STALE_AFTER:
        return r  # the watchdog may have just restarted a child: leave it be
    # Spec: stale = does not answer within 10 s. Healthy at any point counts.
    for attempt in range(HEALTH_WINDOW):
        if _healthy_ultron(http, tcp):
            r.why = "Già aperto: mostro la finestra"
            return r
        if attempt < HEALTH_WINDOW - 1:
            sleep(1)
    killed = 0
    for p in mine:
        try:
            p.kill()
            killed += 1
        except Exception:
            continue
    if killed:
        r.why = "Ho chiuso una copia di Ultron rimasta bloccata"
    return r


def check_mic(pick: Callable[[str], int | None]) -> CheckResult:
    r = CheckResult("mic", "Microfono")
    try:
        found = pick("")
    except Exception as e:
        r.status = "warn"
        r.why = "Non riesco a leggere il microfono"
        r.todo = "Controlla che il microfono sia collegato e abilitato in Windows"
        r.detail = f"{type(e).__name__} cercando il microfono"
        return r
    if found is None:
        r.status = "warn"
        r.why = "Non trovo un microfono"
        r.todo = "Collega un microfono: senza, Ultron non può ascoltarti"
        return r
    r.status = "ok"
    return r


def repair(
    fix: str,
    env: dict[str, str],
    progress: Callable[[str], None],
    http: Any = httpx,
    popen=subprocess.Popen,
    keys_path: Path | None = None,
    current: CheckResult | None = None,
    tcp: Callable[[str, int], bool] | None = None,
    sleep=time.sleep,
    now=time.monotonic,
) -> CheckResult:
    if fix == "pull_model":
        return _pull_model(env, progress, http)
    if fix == "open_keys":
        return _open_keys(popen, keys_path, current)
    if fix == "relink_whatsapp":
        return _relink_whatsapp(env, progress, http, popen, keys_path, tcp, sleep, now)
    return CheckResult(
        fix, "Riparazione", "fail", why="Riparazione sconosciuta", detail=f"fix={fix}"
    )


def _pull_model(env: dict[str, str], progress, http: Any) -> CheckResult:
    model = _local_model(env)
    r = CheckResult("ollama", "Ollama e modello locale")
    progress(f"Scarico {model}…")
    try:
        with http.stream(
            "POST",
            f"{OLLAMA}/api/pull",
            json={"model": model, "stream": True},
            timeout=httpx.Timeout(10, read=120),
        ) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if not line:
                    continue
                ev = json.loads(line)
                if ev.get("error"):
                    r.status = "fail"
                    r.why = "Il download del modello non è riuscito"
                    r.todo = "Controlla internet e riprova"
                    r.detail = f"Ollama: {ev['error']}"
                    return r
                total = ev.get("total")
                if total:
                    pct = int(100 * ev.get("completed", 0) / total)
                    progress(f"Scarico {model}… {pct}%")
    except Exception as e:
        r.status = "fail"
        r.why = "Il download del modello non è riuscito"
        r.todo = "Controlla che Ollama sia acceso e che internet funzioni, poi riprova"
        r.detail = f"{type(e).__name__} scaricando {model}"
        return r
    r.status = "ok"
    r.why = f"Modello {model} scaricato"
    return r


def _open_keys(
    popen, keys_path: Path | None, current: CheckResult | None = None
) -> CheckResult:
    r = CheckResult("keys", "File delle chiavi")
    path = keys_path or Path.home() / ".openjarvis" / "cloud-keys.env"
    try:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(KEYS_HEADER + "\n", encoding="utf-8")
        popen(["notepad.exe", str(path)], creationflags=_no_window())
    except Exception as e:
        r.status = "fail"
        r.why = "Non riesco ad aprire il file delle chiavi"
        r.todo = f"Aprilo a mano: {path}"
        r.detail = f"{type(e).__name__} aprendo il file"
        return r
    # Opening the file fixes nothing: the row keeps its problem until Riprova.
    r.status = current.status if current and current.status != "ok" else "warn"
    if current is not None:
        r.title, r.todo, r.detail = current.title, current.todo, current.detail
    r.why = "File aperto: correggi, salva e premi Riprova"
    return r


# -- runner ------------------------------------------------------------------------


@dataclass
class Context:
    keys_path: Path
    env: dict[str, str]
    http: Any = httpx
    pick: Callable[[str], int | None] | None = None


Title = str | Callable[["Context"], str]


def check(key: str, title: Title):
    """Declare the row key/title of a check, so running and final rows match."""

    def deco(fn):
        fn.check_key = key
        fn.check_title = title
        return fn

    return deco


@check("python", "Python e dipendenze")
def _check_python(ctx: Context) -> CheckResult:
    return check_python()


@check("keys", "File delle chiavi")
def _check_keys(ctx: Context) -> CheckResult:
    return check_keys(ctx.keys_path)


@check("provider", lambda ctx: _provider_title(ctx.env))
def _check_provider(ctx: Context) -> CheckResult:
    return check_provider(ctx.env, ctx.http)


@check("ollama", "Ollama e modello locale")
def _check_ollama(ctx: Context) -> CheckResult:
    return check_ollama(ctx.env)


@check("stale", "Copia di Ultron in esecuzione")
def _check_stale(ctx: Context) -> CheckResult:
    return check_stale()


@check("mic", "Microfono")
def _check_mic(ctx: Context) -> CheckResult:
    pick = ctx.pick
    if pick is None:
        try:
            from ultron.ultron_desktop import pick_mic as pick
        except Exception as e:
            return CheckResult(
                "mic",
                "Microfono",
                "warn",
                why="Non riesco a controllare il microfono",
                todo="Controlla l'installazione di Python e dipendenze",
                detail=f"Import ultron.ultron_desktop fallito: {type(e).__name__}: {e}",
            )
    wanted = ctx.env.get("ULTRON_MIC", "").strip()
    return check_mic(lambda _: pick(wanted))


PRE_CHECKS: list[Callable[[Context], CheckResult]] = [
    _check_python,
    _check_keys,
    _check_provider,
    _check_ollama,
    _check_stale,
    _check_mic,
]


WA_POLL_S = 20  # how long a "connecting" bridge gets before the row warns
WA_QR_WAIT_S = 930  # the QR window gives up by itself: 10 + 5 minutes at most


def _wa_row(status: Status, why: str = "", todo: str = "", **kw) -> CheckResult:
    return CheckResult("whatsapp", "WhatsApp", status, why, todo, **kw)


def _wa_relink_row(why: str) -> CheckResult:
    return _wa_row(
        "warn",
        why,
        "Premi Ricollega (QR) e scansiona il codice con il telefono",
        fix="relink_whatsapp",
        fix_label="Ricollega (QR)",
    )


@check("whatsapp", "WhatsApp")
def check_whatsapp(
    ctx: Context,
    tcp: Callable[[str, int], bool] | None = None,
    sleep=time.sleep,
    now=time.monotonic,
) -> CheckResult:
    """WhatsApp state from the local server (it must be up already). Never blocking."""
    if ctx.env.get("ULTRON_WHATSAPP", "").strip().lower() != "on":
        return CheckResult("whatsapp", "WhatsApp (spento)", "ok")
    port = _ultron_port(ctx.http, tcp or _tcp_open)
    if port is None:
        return _wa_row(
            "warn",
            "Non riesco a controllare WhatsApp: il server non risponde",
            "Premi Riprova tra poco",
        )
    url = f"http://127.0.0.1:{port}/v1/whatsapp/status"
    deadline = now() + WA_POLL_S
    while True:
        try:
            resp = ctx.http.get(url, timeout=3)
            if resp.status_code != 200:
                raise ValueError(f"HTTP {resp.status_code}")
            state = resp.json()["state"]
        except Exception as e:
            return _wa_row(
                "warn",
                "Non riesco a controllare WhatsApp",
                "Premi Riprova tra poco",
                detail=type(e).__name__,
            )
        if state == "connected":
            return _wa_row("ok", "Collegato")
        if state == "qr":
            return _wa_relink_row("WhatsApp non è collegato al telefono")
        if state == "error":
            return _wa_relink_row(
                "Il collegamento di WhatsApp è caduto o la sessione è scaduta"
            )
        if state == "installing":  # npm is downloading: nothing to press yet
            return _wa_row(
                "warn",
                "Preparo WhatsApp: la prima volta servono alcuni minuti",
                "Premi Riprova tra qualche minuto",
            )
        if state == "off":
            return _wa_row(
                "warn",
                "WhatsApp è acceso nelle impostazioni ma il server non l'ha avviato",
                "Chiudi e riavvia Ultron",
            )
        if state != "connecting":
            return _wa_row(
                "warn",
                "WhatsApp ha dato una risposta che non capisco",
                "Premi Riprova tra poco",
                detail=f"stato: {str(state)[:30]}",
            )
        if now() >= deadline:
            return _wa_row(
                "warn",
                "WhatsApp non si è ancora collegato",
                "Attendi un momento e premi Riprova",
            )
        sleep(min(1, max(0, deadline - now())))


def _relink_whatsapp(
    env: dict[str, str],
    progress: Callable[[str], None],
    http: Any,
    popen,
    keys_path: Path | None,
    tcp,
    sleep,
    now,
) -> CheckResult:
    """Open the QR window (its own process: no second Tk in a worker thread), wait
    for it to close, then look at WhatsApp again."""
    ctx = Context(keys_path or Path(), env, http)
    port = _ultron_port(http, tcp or _tcp_open)
    if port is None:
        return _wa_row(
            "warn",
            "Non riesco a ricollegare WhatsApp: il server non risponde",
            "Premi Riprova tra poco",
        )
    from ultron.startup_check import find_pythonw

    progress("Apro il codice QR di WhatsApp…")
    cmd = [
        find_pythonw(sys.executable),
        "-m",
        "ultron.whatsapp_qr",
        "--port",
        str(port),
    ]
    try:
        proc = popen(cmd, creationflags=_no_window())
        try:
            proc.wait(timeout=WA_QR_WAIT_S)
        except subprocess.TimeoutExpired:
            proc.kill()
    except Exception as e:
        return _wa_row(
            "fail",
            "Non riesco ad aprire la finestra del codice QR",
            "Riavvia Ultron e riprova",
            detail=type(e).__name__,
        )
    progress("Controllo WhatsApp…")
    return check_whatsapp(ctx, tcp=tcp, sleep=sleep, now=now)


def _identity(fn, index: int, ctx: Context) -> tuple[str, str]:
    key = getattr(fn, "check_key", None)
    if key is None:
        name = getattr(fn, "__name__", "")
        if not name or name == "<lambda>":
            key = f"extra{index}"
        else:
            key = name.removeprefix("_check_").removeprefix("check_")
    title = getattr(fn, "check_title", None) or "Controllo"
    if callable(title):
        try:
            title = title(ctx)
        except Exception:
            title = "Controllo"
    return key, title


def run_checks(
    ctx: Context,
    on_update: Callable[[CheckResult], None],
    extra: Sequence[Callable[[Context], CheckResult]] = (),
    pre: Sequence[Callable[[Context], CheckResult]] | None = None,
) -> list[CheckResult]:
    """``pre``: the checks to run first (default PRE_CHECKS); () runs only ``extra``."""
    results: list[CheckResult] = []
    for index, fn in enumerate([*(PRE_CHECKS if pre is None else pre), *extra]):
        key, title = _identity(fn, index, ctx)
        on_update(CheckResult(key, title, "running"))
        try:
            result = fn(ctx)
            if result.key != key:
                result = replace(result, key=key)
        except Exception:
            result = CheckResult(
                key,
                title,
                "fail",
                why="Il controllo si è interrotto per un errore imprevisto",
                todo="Premi Copia errore e mandalo a chi mantiene Ultron",
                detail=traceback.format_exc(),
            )
        on_update(result)
        results.append(result)
    return results


def _safe_tail(log_tail: Callable[[], str]) -> str:
    try:
        return log_tail()
    except Exception as e:
        return f"Impossibile leggere il log: {type(e).__name__}"


def wait_service(
    key: str,
    title: str,
    probe: Callable[[], bool],
    timeout_s: float,
    on_update: Callable[[CheckResult], None],
    log_tail: Callable[[], str],
    sleep=time.sleep,
    now=time.time,
) -> CheckResult:
    on_update(CheckResult(key, title, "running"))
    deadline = now() + timeout_s
    while True:
        try:
            up = bool(probe())
        except Exception:
            up = False
        if up:
            result = CheckResult(key, title, "ok")
            break
        if now() >= deadline:
            result = CheckResult(
                key,
                title,
                "fail",
                why=f"Non ha risposto entro {timeout_s:g} s",
                todo="Premi Apri log per vedere cosa è successo, poi Riprova",
                detail=_safe_tail(log_tail),
            )
            break
        sleep(min(1, max(0, deadline - now())))
    on_update(result)
    return result


def tail(path: Path, lines: int = 15) -> str:
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - TAIL_BYTES))
            data = f.read()
    except OSError:
        return ""
    text = data.decode("utf-8", errors="replace")
    return "\n".join(text.splitlines()[-lines:])


def overall(results: Sequence[CheckResult]) -> Literal["ok", "warn", "fail"]:
    if any(r.status == "fail" and r.key in BLOCKING for r in results):
        return "fail"
    if any(r.status in ("warn", "fail") for r in results):
        return "warn"
    return "ok"
