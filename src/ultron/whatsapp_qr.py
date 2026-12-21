"""Window with the WhatsApp pairing QR (python -m ultron.whatsapp_qr --port N).

A separate process, so no second Tk lives in a worker thread of the checklist.
It asks the server to prepare the relink, shows the PNG from /v1/whatsapp/qr
(the QR rotates, so it is refreshed every 2 s) and closes shortly after
"connected". Exit code 0 only when WhatsApp got connected.

Pure helpers first (tested, no tkinter); tkinter is imported inside the window.
"""

from __future__ import annotations

import base64
import sys
import time
from dataclasses import dataclass

REFRESH_MS = 2000
CLOSE_MS = 1500
NO_QR_S = 60  # no code at all by then: say so
GIVE_UP_S = 300  # 5 minutes
INSTALL_MAX_S = 600  # the first start also downloads packages: counted apart
QR_TRIES = 3  # codes in a row without an image: something is missing
TARGET_PX = 320  # small codes are enlarged by an integer zoom up to about this

HOW_TO = "Apri WhatsApp > Dispositivi collegati > Collega un dispositivo"
SYNC_COMMAND = (
    "uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser"
)
NO_IMAGE = (
    "Non riesco a mostrare il codice QR: forse manca un componente di Ultron. "
    f"Chiudi Ultron e nella sua cartella esegui:\n{SYNC_COMMAND}\nPoi riavvialo."
)
INSTALLING = "Preparo WhatsApp: la prima volta servono alcuni minuti."


@dataclass(frozen=True)
class View:
    kind: str  # "wait" | "qr" | "connected" | "error" | "giveup"
    text: str
    fetch_qr: bool = False


def decide(status: dict | None, elapsed: float, seen_qr: bool) -> View:
    """What to show next. ``status``: the server's answer (None: no answer)."""
    state = (status or {}).get("state")
    if state == "connected":
        return View("connected", "WhatsApp è collegato. Chiudo la finestra.")
    if state == "error":
        return View(
            "error",
            "Il collegamento a WhatsApp non è riuscito. "
            "Chiudi questa finestra e premi di nuovo Ricollega (QR).",
        )
    if state == "installing":
        return View("wait", INSTALLING)
    if elapsed >= GIVE_UP_S:
        return View(
            "giveup",
            "Tempo scaduto: nessun collegamento in 5 minuti. "
            "Chiudi questa finestra e riprova.",
        )
    if state == "qr" and (status or {}).get("has_qr"):
        return View("qr", f"Scansiona il codice con il telefono.\n{HOW_TO}", True)
    if not seen_qr and elapsed >= NO_QR_S:
        return View(
            "error",
            "Non arriva nessun codice QR da WhatsApp. "
            "Controlla internet, poi chiudi e riprova.",
        )
    if seen_qr:
        return View("wait", "Collegamento in corso…")
    return View("wait", "Preparo il codice QR…")


def png_width(data: bytes) -> int:
    """Width from the PNG header (0 if it is not one)."""
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return 0
    return int.from_bytes(data[16:20], "big")


def zoom_for(width: int) -> int:
    """Integer zoom so a small code reaches about TARGET_PX (1..4)."""
    if width <= 0:
        return 1
    return max(1, min(4, round(TARGET_PX / width)))


class Session:
    def __init__(self, base: str, http, now=time.monotonic) -> None:  # noqa: ANN001
        self.base = base.rstrip("/")
        self.http = http
        self._now = now
        self._opened = self._t0 = now()
        self.seen_qr = False
        self._image = False  # a code is on screen
        self._misses = 0  # images not received, in a row

    def prepare(self) -> View | None:
        """Ask the server for a new pairing. None if it went well."""
        try:
            r = self.http.post(f"{self.base}/v1/whatsapp/relink", json={}, timeout=10)
            if r.status_code < 400:
                return None
            try:
                detail = str(r.json().get("detail") or "")
            except Exception:
                detail = ""
            return View("error", detail or "Ultron non ha accettato la richiesta.")
        except Exception:
            return View(
                "error", "Non riesco a parlare con Ultron. Riavvialo e riprova."
            )

    def step(self) -> tuple[View, bytes | None]:
        status = None
        try:
            r = self.http.get(f"{self.base}/v1/whatsapp/status", timeout=3)
            status = r.json() if r.status_code == 200 else None
        except Exception:
            status = None
        now = self._now()
        if (status or {}).get("state") == "installing":
            if now - self._opened >= INSTALL_MAX_S:
                return View(
                    "giveup",
                    "La preparazione di WhatsApp dura più del previsto. Chiudi questa "
                    "finestra e riprova tra qualche minuto.",
                ), None
            self._t0 = now  # the wait for the code starts after the install
        view = decide(status, now - self._t0, self.seen_qr)
        png = None
        if not view.fetch_qr:
            self._image, self._misses = False, 0
        else:
            self.seen_qr = True
            try:
                r = self.http.get(f"{self.base}/v1/whatsapp/qr", timeout=3)
                if r.status_code == 200:
                    png = r.content
            except Exception:
                png = None
            self._image = self._image or png is not None
            self._misses = 0 if png is not None else self._misses + 1
            if self._misses >= QR_TRIES:
                return View("error", NO_IMAGE), None
            if not self._image:  # never "scan the code" with no code to scan
                view = View("wait", "Preparo il codice QR…")
        return view, png


def _run_window(session: Session) -> str:  # pragma: no cover  (tkinter)
    """Show the window; returns the last view kind."""
    import tkinter as tk

    root = tk.Tk()
    root.title("Collega WhatsApp")
    root.resizable(False, False)
    root.attributes("-topmost", True)
    img_label = tk.Label(root)
    img_label.pack(padx=12, pady=(12, 4))
    text = tk.Label(root, justify="center", wraplength=360, font=("Segoe UI", 10))
    text.pack(padx=12, pady=6)
    tk.Button(root, text="Chiudi", command=root.destroy).pack(pady=(0, 12))
    last = {"kind": "wait", "photo": None}

    def show(view: View, png: bytes | None) -> None:
        last["kind"] = view.kind
        text.configure(
            text=view.text,
            fg="#cf222e" if view.kind in ("error", "giveup") else "black",
        )
        if png:
            photo = tk.PhotoImage(data=base64.b64encode(png))
            zoom = zoom_for(png_width(png))
            if zoom > 1:
                photo = photo.zoom(zoom)
            last["photo"] = photo  # keep a reference
            img_label.configure(image=photo)
        elif view.kind != "qr":
            img_label.configure(image="")

    def tick() -> None:
        view, png = session.step()
        show(view, png)
        if view.kind == "connected":
            root.after(CLOSE_MS, root.destroy)
        elif view.kind in ("error", "giveup"):
            return  # stay open until the user closes it
        else:
            root.after(REFRESH_MS, tick)

    bad = session.prepare()
    if bad is not None:
        show(bad, None)
    else:
        root.after(100, tick)
    root.mainloop()
    return last["kind"]


def main(argv: list[str]) -> int:
    try:
        if "--port" in argv:
            port = int(argv[argv.index("--port") + 1])
        else:
            import httpx

            from ultron.startup_checks import _ultron_port

            found = _ultron_port(httpx)
            if found is None:
                return 1
            port = found
    except (ValueError, IndexError):
        return 1
    import httpx

    session = Session(f"http://127.0.0.1:{port}", httpx)
    return 0 if _run_window(session) == "connected" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
