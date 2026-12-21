"""Startup checklist logic: pure checks with injectable dependencies.

Every check returns a CheckResult (Italian texts for the user). Key values never
appear in ``why``, ``todo`` or ``detail``.
"""

from __future__ import annotations

import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx

Status = Literal["pending", "running", "ok", "warn", "fail"]

BLOCKING = {"python", "server"}

PROVIDER_TIMEOUT = 5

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
        r.fix, r.fix_label = "open_keys", "Apri cartella"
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


def check_provider(env: dict[str, str], http: Any = httpx) -> CheckResult:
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
