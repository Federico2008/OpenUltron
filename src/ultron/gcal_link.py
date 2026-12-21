"""Google Calendar per Ultron: accesso solo agli eventi, lettura e scrittura.

Flusso OAuth minimo (app desktop, loopback 127.0.0.1, PKCE S256) con un token
tutto suo, cosi' non tocca i file di credenziali condivisi del connettore.
Ogni chiamata HTTP passa dal parametro ``http`` (httpx o un finto nei test).
Nei log finiscono solo i nomi delle eccezioni, mai token, segreti o eventi.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import tempfile
import time
import webbrowser
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, quote, urlencode, urlparse

import httpx

from ultron.core.paths import get_config_dir

logger = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/calendar.events"
CLIENT = get_config_dir() / "google_client.json"
TOKEN = get_config_dir() / "ultron_gcal_token.json"
API = "https://www.googleapis.com/calendar/v3"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
RECONNECT_TEXT = "Ricollega Google Calendar"
CONNECT_HINT = "Collega Google Calendar con: uv run python -m ultron.gcal_link connect"


class GcalError(RuntimeError):
    """Errore con testo italiano pronto per l'utente."""


@dataclass
class Event:
    id: str
    calendar_id: str
    title: str
    start: datetime
    end: datetime
    all_day: bool
    location: str


def local_tz() -> tzinfo:
    """Fuso del sistema; i test lo sostituiscono."""
    return datetime.now().astimezone().tzinfo  # type: ignore[return-value]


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


def _disconnect() -> None:
    try:
        Path(TOKEN).unlink()
    except OSError:
        pass


def connected() -> bool:
    t = _load_token()
    return bool(t and t.get("refresh_token"))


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
        raise GcalError("Il file google_client.json non e' valido.")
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
    code: str, verifier: str, redirect_uri: str, http: Any = httpx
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
    r = http.request("POST", c.get("token_uri", TOKEN_URL), data=data, timeout=20)
    if r.status_code != 200:
        raise GcalError(
            "Google ha rifiutato il consenso. Riprova a collegare il calendario."
        )
    body = r.json()
    if not body.get("refresh_token"):
        raise GcalError(
            "Google non ha dato il permesso permanente. "
            "Riprova a collegare il calendario."
        )
    token = {
        "access_token": body.get("access_token", ""),
        "refresh_token": body["refresh_token"],
        "expires_at": time.time() + int(body.get("expires_in", 3600)) - 60,
    }
    _save_token(token)
    return token


def _wait_for_code(server: HTTPServer, state: str, timeout: float) -> str | None:
    result: dict[str, str] = {}

    class _H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            q = parse_qs(urlparse(self.path).query)
            if q.get("state", [""])[0] == state and q.get("code"):
                result["code"] = q["code"][0]
                msg = "Fatto! Puoi chiudere questa pagina e tornare a Ultron."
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
    while "code" not in result and time.time() < deadline:
        server.handle_request()
    return result.get("code")


def connect(
    open_browser: Callable[[str], Any] = webbrowser.open,
    http: Any = httpx,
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


def _refresh(http: Any) -> str:
    t = _load_token()
    if not t or not t.get("refresh_token"):
        raise GcalError(RECONNECT_TEXT)
    try:
        c = _client()
        data = {
            "grant_type": "refresh_token",
            "refresh_token": t["refresh_token"],
            "client_id": c["client_id"],
        }
        if c.get("client_secret"):
            data["client_secret"] = c["client_secret"]
        r = http.request("POST", c.get("token_uri", TOKEN_URL), data=data, timeout=20)
        ok = r.status_code == 200 and r.json().get("access_token")
    except Exception as e:  # noqa: BLE001
        logger.warning("Rinnovo token Google fallito: %s", type(e).__name__)
        ok = False
        r = None
    if not ok:
        _disconnect()
        raise GcalError(RECONNECT_TEXT)
    body = r.json()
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
    return _refresh(http)


def _call(
    method: str,
    path: str,
    http: Any,
    params: dict[str, Any] | None = None,
    body: dict[str, Any] | None = None,
) -> Any:
    token = _access(http)
    for attempt in (0, 1):
        r = http.request(
            method,
            API + path,
            headers={"Authorization": f"Bearer {token}"},
            params=params,
            json=body,
            timeout=20,
        )
        if r.status_code != 401:
            break
        if attempt == 1:
            _disconnect()
            raise GcalError(RECONNECT_TEXT)
        token = _refresh(http)
    if r.status_code >= 400:
        raise GcalError(f"Google Calendar ha risposto con errore {r.status_code}.")
    if r.status_code == 204 or not getattr(r, "content", b"x"):
        return None
    return r.json()


def calendars() -> list[str]:
    extra = [
        c.strip()
        for c in os.environ.get("ULTRON_CALENDARS", "").split(",")
        if c.strip()
    ]
    return ["primary", *[c for c in extra if c != "primary"]]


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=local_tz())


def _parse(item: dict[str, Any], cal: str) -> Event:
    tz = local_tz()
    s, e = item.get("start", {}), item.get("end", {})
    if "date" in s:
        start = datetime.combine(date.fromisoformat(s["date"]), datetime.min.time(), tz)
        end = datetime.combine(
            date.fromisoformat(e.get("date", s["date"])), datetime.min.time(), tz
        )
        all_day = True
    else:
        start = _aware(datetime.fromisoformat(s["dateTime"])).astimezone(tz)
        end = _aware(
            datetime.fromisoformat(e.get("dateTime", s["dateTime"]))
        ).astimezone(tz)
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


def list_events(start: datetime, end: datetime, http: Any = httpx) -> list[Event]:
    out: list[Event] = []
    for cal in calendars():
        data = _call(
            "GET",
            _cal_path(cal),
            http,
            params={
                "timeMin": _aware(start).isoformat(),
                "timeMax": _aware(end).isoformat(),
                "singleEvents": "true",
                "orderBy": "startTime",
                "maxResults": 250,
            },
        )
        for item in (data or {}).get("items", []):
            if item.get("status") == "cancelled":
                continue
            out.append(_parse(item, cal))
    out.sort(key=lambda ev: ev.start)
    return out


def get_event(event_id: str, calendar_id: str = "primary", http: Any = httpx) -> Event:
    item = _call("GET", f"{_cal_path(calendar_id)}/{quote(event_id, safe='')}", http)
    return _parse(item, calendar_id)


def create_event(
    title: str,
    start: datetime,
    minutes: int = 60,
    location: str = "",
    http: Any = httpx,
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
    http: Any = httpx,
) -> Event:
    body: dict[str, Any] = {}
    if title is not None:
        body["summary"] = title
    if start is not None or minutes is not None:
        cur = get_event(event_id, calendar_id, http)
        new_start = _aware(start) if start is not None else cur.start
        length = (
            timedelta(minutes=minutes) if minutes is not None else cur.end - cur.start
        )
        body["start"] = {"dateTime": new_start.isoformat()}
        body["end"] = {"dateTime": (new_start + length).isoformat()}
    path = f"{_cal_path(calendar_id)}/{quote(event_id, safe='')}"
    return _parse(_call("PATCH", path, http, body=body), calendar_id)


def delete_event(
    event_id: str, calendar_id: str = "primary", http: Any = httpx
) -> None:
    _call("DELETE", f"{_cal_path(calendar_id)}/{quote(event_id, safe='')}", http)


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
