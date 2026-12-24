"""Google Calendar per Ultron: accesso solo agli eventi, lettura e scrittura.

Flusso OAuth minimo (app desktop, loopback 127.0.0.1, PKCE S256) con un token
tutto suo, così non tocca i file di credenziali condivisi del connettore.
Ogni chiamata HTTP passa dal parametro ``http`` (httpx o un finto nei test).
Nei log finiscono solo i nomi delle eccezioni, mai token, segreti o eventi.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import tempfile
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, quote, urlencode, urlparse

import httpx

from ultron import net
from ultron.core.paths import get_config_dir

logger = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/calendar.events"
CLIENT = get_config_dir() / "google_client.json"
TOKEN = get_config_dir() / "ultron_gcal_token.json"
API = "https://www.googleapis.com/calendar/v3"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
RECONNECT_TEXT = "Ricollega Google Calendar"
UNREACHABLE_TEXT = "Google Calendar non è raggiungibile ora."
_CONNECT = "uv run python -m ultron.gcal_link connect"
CONNECT_HINT = f"Collega Google Calendar con: {_CONNECT}"
EXPIRED_TEXT = (
    f"Google Calendar si è scollegato. {RECONNECT_TEXT} dal PC con: {_CONNECT}"
)
EXPIRED_NOTICE = (
    f"📅 Google Calendar si è scollegato. Ricollegalo dal PC con: {_CONNECT}"
)


class GcalError(RuntimeError):
    """Errore con testo italiano pronto per l'utente."""

    status: int | None = None  # risposta HTTP di Google, se è stata lei a rifiutare


@dataclass
class Event:
    id: str
    calendar_id: str
    title: str
    start: datetime
    end: datetime
    all_day: bool
    location: str


# -- token -------------------------------------------------------------------------


def _load_token() -> dict[str, Any] | None:
    try:
        data = json.loads(Path(TOKEN).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _save_token(data: dict[str, Any]) -> None:
    path = Path(TOKEN)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".gcal_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _expired_path() -> Path:
    """Segno accanto al token: Google ha revocato il permesso (non l'utente)."""
    return Path(TOKEN).with_suffix(".expired")


def expired_at() -> str | None:
    """Quando il permesso è scaduto (identifica la scadenza), o None."""
    try:
        return _expired_path().read_text(encoding="utf-8").strip() or "?"
    except OSError:
        return None


def _mark_expired() -> None:
    """Ricorda la scadenza fino al prossimo ``connect``, poi cancella il token."""
    if expired_at() is None:
        try:
            _expired_path().write_text(str(time.time_ns()), encoding="utf-8")
        except OSError as e:
            logger.warning("Scadenza Google non salvata: %s", type(e).__name__)
    try:
        Path(TOKEN).unlink()
    except OSError:
        pass


def connected() -> bool:
    t = _load_token()
    return bool(t and t.get("refresh_token")) and expired_at() is None


def _client() -> dict[str, Any]:
    try:
        raw = json.loads(Path(CLIENT).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise GcalError(
            "Manca il file google_client.json. Segui la guida "
            "docs/user-guide/google-calendar-it.md."
        ) from e
    c = raw.get("installed") or raw.get("web") or raw
    if not c.get("client_id"):
        raise GcalError("Il file google_client.json non è valido.")
    return c


# -- OAuth (desktop, PKCE) -----------------------------------------------------------


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def consent_url(client_id: str, redirect_uri: str, challenge: str, state: str) -> str:
    return (
        AUTH_URL
        + "?"
        + urlencode(
            {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": SCOPE,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "access_type": "offline",
                "prompt": "consent",
                "state": state,
            }
        )
    )


def exchange_code(
    code: str, verifier: str, redirect_uri: str, http: Any = net.web
) -> dict[str, Any]:
    c = _client()
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "code_verifier": verifier,
        "redirect_uri": redirect_uri,
        "client_id": c["client_id"],
    }
    if c.get("client_secret"):
        data["client_secret"] = c["client_secret"]
    try:
        r = http.request("POST", c.get("token_uri", TOKEN_URL), data=data, timeout=20)
    except httpx.HTTPError as e:
        logger.warning("Scambio codice Google fallito: %s", type(e).__name__)
        raise GcalError(UNREACHABLE_TEXT) from None
    if r.status_code != 200:
        raise GcalError(
            "Google ha rifiutato il consenso. Riprova a collegare il calendario."
        )
    try:
        body = r.json()
    except ValueError:
        raise GcalError(UNREACHABLE_TEXT) from None
    if not isinstance(body, dict) or not body.get("refresh_token"):
        raise GcalError(
            "Google non ha dato il permesso permanente. "
            "Riprova a collegare il calendario."
        )
    token = {
        "access_token": body.get("access_token", ""),
        "refresh_token": body["refresh_token"],
        "expires_at": time.time() + int(body.get("expires_in", 3600)) - 60,
    }
    _expired_path().unlink(missing_ok=True)
    _save_token(token)
    return token


def _wait_for_code(server: HTTPServer, state: str, timeout: float) -> str | None:
    result: dict[str, str] = {}

    class _H(BaseHTTPRequestHandler):
        timeout = 5  # una connessione ferma non deve bloccare il ciclo

        def do_GET(self) -> None:  # noqa: N802
            q = parse_qs(urlparse(self.path).query)
            right_state = q.get("state", [""])[0] == state
            if right_state and q.get("code"):
                result["code"] = q["code"][0]
                msg = "Fatto! Puoi chiudere questa pagina e tornare a Ultron."
            elif right_state and q.get("error"):
                result["error"] = q["error"][0]
                msg = "Consenso negato. Puoi chiudere questa pagina."
            else:
                msg = "Collegamento non riuscito. Riprova da Ultron."
            body = f"<html><body><p>{msg}</p></body></html>".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a: Any) -> None:  # niente log (contengono il codice)
            pass

    server.RequestHandlerClass = _H
    server.timeout = 1
    deadline = time.time() + timeout
    while "code" not in result and "error" not in result and time.time() < deadline:
        server.handle_request()
    if "error" in result:
        if result["error"] == "access_denied":
            raise GcalError(
                "Hai negato il consenso: Google Calendar non è stato collegato. "
                "Riprova e premi Consenti."
            )
        raise GcalError(
            "Google ha interrotto il collegamento. Riprova a collegare il calendario."
        )
    return result.get("code")


def connect(
    open_browser: Callable[[str], Any] = webbrowser.open,
    http: Any = net.web,
    timeout: float = 180,
    receiver: Callable[[HTTPServer, str, float], str | None] = _wait_for_code,
) -> None:
    c = _client()
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(16)
    server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    try:
        redirect = f"http://127.0.0.1:{server.server_address[1]}"
        open_browser(consent_url(c["client_id"], redirect, challenge, state))
        code = receiver(server, state, timeout)
    finally:
        server.server_close()
    if not code:
        raise GcalError("Nessun consenso ricevuto entro il tempo limite.")
    exchange_code(code, verifier, redirect, http)


# -- chiamate API --------------------------------------------------------------------


_renewing = threading.Lock()


def _refresh(http: Any, old: str = "") -> str:
    """Un permesso nuovo al posto di ``old``. Uno alla volta: chi arriva mentre un
    altro lo rinnova prende il suo."""
    with _renewing:
        t = _load_token()
        if not t or not t.get("refresh_token"):
            raise GcalError(EXPIRED_TEXT)
        if t.get("access_token") != old and t.get("expires_at", 0) > time.time():
            return t["access_token"]
        return _renew(t, http)


def _renew(t: dict[str, Any], http: Any) -> str:
    c = _client()  # se manca o non è valido, errore suo e il token resta
    data = {
        "grant_type": "refresh_token",
        "refresh_token": t["refresh_token"],
        "client_id": c["client_id"],
    }
    if c.get("client_secret"):
        data["client_secret"] = c["client_secret"]
    try:
        r = http.request("POST", c.get("token_uri", TOKEN_URL), data=data, timeout=20)
    except httpx.HTTPError as e:
        logger.warning("Rinnovo token Google fallito: %s", type(e).__name__)
        raise GcalError(UNREACHABLE_TEXT) from None
    try:
        body = r.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        body = {}
    if r.status_code in (400, 401) and body.get("error") in (
        "invalid_grant",
        "invalid_client",
    ):
        _mark_expired()  # Google ha detto che il permesso non vale più
        raise GcalError(EXPIRED_TEXT)
    if r.status_code != 200 or not body.get("access_token"):
        logger.warning("Rinnovo token Google: risposta %s", r.status_code)
        raise GcalError(UNREACHABLE_TEXT)
    t["access_token"] = body["access_token"]
    t["expires_at"] = time.time() + int(body.get("expires_in", 3600)) - 60
    _save_token(t)
    return t["access_token"]


def _access(http: Any) -> str:
    t = _load_token()
    if not t or not t.get("refresh_token"):
        raise GcalError(f"{RECONNECT_TEXT}. {CONNECT_HINT}")
    if t.get("access_token") and t.get("expires_at", 0) > time.time():
        return t["access_token"]
    return _refresh(http, t.get("access_token", ""))


def _call(
    method: str,
    path: str,
    http: Any,
    params: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
) -> Any:
    token = _access(http)
    for attempt in (0, 1):
        try:
            r = http.request(
                method,
                API + path,
                headers={"Authorization": f"Bearer {token}"},
                params=params,
                json=body,
                timeout=20,
            )
        except httpx.HTTPError as e:
            logger.warning("Chiamata Google Calendar fallita: %s", type(e).__name__)
            raise GcalError(UNREACHABLE_TEXT) from None
        if r.status_code != 401:
            break
        if attempt == 1:
            # Google ha appena accettato il rinnovo: il permesso vale ancora,
            # quindi il token non si tocca (solo invalid_grant lo cancella).
            raise GcalError("Google Calendar ha rifiutato l'accesso. Riprova tra poco.")
        token = _refresh(http, token)
    if r.status_code >= 400:
        err = GcalError(f"Google Calendar ha risposto con errore {r.status_code}.")
        err.status = r.status_code
        raise err
    if r.status_code == 204 or not getattr(r, "content", b"x"):
        return None
    return r.json()


def calendars() -> list[str]:
    extra = [
        c.strip()
        for c in os.environ.get("ULTRON_CALENDARS", "").split(",")
        if c.strip()
    ]
    return list(dict.fromkeys(["primary", *extra]))


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.astimezone()  # ora locale, con l'ora legale giusta


def _parse(item: dict[str, Any], cal: str) -> Event:
    s, e = item.get("start", {}), item.get("end", {})
    if "date" in s:
        start = datetime.combine(
            date.fromisoformat(s["date"]), datetime.min.time()
        ).astimezone()
        end = datetime.combine(
            date.fromisoformat(e.get("date", s["date"])), datetime.min.time()
        ).astimezone()
        all_day = True
    else:
        start = _aware(datetime.fromisoformat(s["dateTime"])).astimezone()
        end = _aware(
            datetime.fromisoformat(e.get("dateTime", s["dateTime"]))
        ).astimezone()
        all_day = False
    return Event(
        id=item.get("id", ""),
        calendar_id=cal,
        title=item.get("summary") or "(senza titolo)",
        start=start,
        end=end,
        all_day=all_day,
        location=item.get("location", ""),
    )


def _cal_path(calendar_id: str) -> str:
    return f"/calendars/{quote(calendar_id, safe='')}/events"


_unreadable: list[int] = []


def unreadable() -> list[int]:
    """Posizioni in ULTRON_CALENDARS (da 1) che l'ultima lettura ha saltato."""
    return list(_unreadable)


def list_events(start: datetime, end: datetime, http: Any = net.web) -> list[Event]:
    """Eventi di tutti i calendari. Un calendario extra sbagliato o non condiviso
    (404/403) si salta: gli altri devono continuare a funzionare."""
    global _unreadable
    out: list[Event] = []
    skipped: list[int] = []
    params = {
        "timeMin": _aware(start).isoformat(),
        "timeMax": _aware(end).isoformat(),
        "singleEvents": "true",
        "orderBy": "startTime",
        "maxResults": 250,
    }
    cals = calendars()  # il primo è primary
    _access(http)  # un rinnovo solo, prima di chiedere tutti i calendari insieme
    with ThreadPoolExecutor(min(8, len(cals))) as pool:
        asked = [pool.submit(_call, "GET", _cal_path(c), http, params) for c in cals]
    for position, (cal, answer) in enumerate(zip(cals, asked, strict=True)):
        try:
            data = answer.result()
        except GcalError as e:
            if position == 0 or e.status not in (403, 404):
                raise
            logger.warning(
                "Calendario extra n. %s non leggibile (errore %s)", position, e.status
            )
            skipped.append(position)
            continue
        for item in (data or {}).get("items", []):
            if item.get("status") == "cancelled":
                continue
            out.append(_parse(item, cal))
    out.sort(key=lambda ev: ev.start)
    _unreadable = skipped
    return out


def get_event(
    event_id: str, calendar_id: str = "primary", http: Any = net.web
) -> Event:
    item = _call("GET", f"{_cal_path(calendar_id)}/{quote(event_id, safe='')}", http)
    return _parse(item, calendar_id)


def create_event(
    title: str,
    start: datetime,
    minutes: int = 60,
    location: str = "",
    http: Any = net.web,
) -> Event:
    start = _aware(start)
    body: dict[str, Any] = {
        "summary": title,
        "start": {"dateTime": start.isoformat()},
        "end": {"dateTime": (start + timedelta(minutes=minutes)).isoformat()},
    }
    if location:
        body["location"] = location
    return _parse(_call("POST", _cal_path("primary"), http, body=body), "primary")


def update_event(
    event_id: str,
    *,
    title: str | None = None,
    start: datetime | None = None,
    minutes: int | None = None,
    calendar_id: str = "primary",
    http: Any = net.web,
) -> Event:
    body: dict[str, Any] = {}
    if title is not None:
        body["summary"] = title
    if start is not None or minutes is not None:
        cur = get_event(event_id, calendar_id, http)
        new_start = _aware(start) if start is not None else cur.start
        midnight = new_start.hour == new_start.minute == new_start.second == 0
        if cur.all_day and minutes is None and midnight:
            # resta una giornata intera: solo campi `date`, `dateTime` azzerato
            days = max(1, (cur.end.date() - cur.start.date()).days)
            first = new_start.date()
            body["start"] = {"date": first.isoformat(), "dateTime": None}
            body["end"] = {
                "date": (first + timedelta(days=days)).isoformat(),
                "dateTime": None,
            }
        else:
            if cur.all_day:
                length = timedelta(minutes=minutes if minutes is not None else 60)
            elif minutes is not None:
                length = timedelta(minutes=minutes)
            else:
                length = cur.end - cur.start  # durata reale, anche oltre l'ora legale
            body["start"] = {"dateTime": new_start.isoformat()}
            body["end"] = {"dateTime": (new_start + length).isoformat()}
            if cur.all_day:  # da giornata intera a evento con orario
                body["start"]["date"] = None
                body["end"]["date"] = None
    path = f"{_cal_path(calendar_id)}/{quote(event_id, safe='')}"
    return _parse(_call("PATCH", path, http, body=body), calendar_id)


def delete_event(
    event_id: str, calendar_id: str = "primary", http: Any = net.web
) -> None:
    try:
        _call("DELETE", f"{_cal_path(calendar_id)}/{quote(event_id, safe='')}", http)
    except GcalError as e:
        if not re.search(r"errore (404|410)\.", str(e)):  # già cancellato: va bene
            raise


if __name__ == "__main__":
    import sys

    if sys.argv[1:] == ["connect"]:
        try:
            connect()
            print("Google Calendar collegato.")
        except GcalError as e:
            print(f"Errore: {e}")
            raise SystemExit(1) from None
    else:
        print("Uso: uv run python -m ultron.gcal_link connect")
