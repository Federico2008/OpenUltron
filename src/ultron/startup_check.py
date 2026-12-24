"""Entry point of Ultron: checklist window, then the app (-m ultron.startup_check).

Only the standard library is imported at module level, so that any later failure
(missing package, broken import) can still be logged and shown in a window.
Layout: pure helpers first (tested), then the tkinter window, then main().
"""

from __future__ import annotations

import datetime
import hashlib
import importlib
import logging
import os
import subprocess
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

LOG = Path.home() / ".openjarvis" / "startup.log"

SERVER_PORTS = range(8000, 8010)
HUD_PORTS = range(5173, 5183)
SERVER_TIMEOUT = 90  # seconds
HUD_TIMEOUT = 180  # seconds: normally a few, but after an update it is built first
CLOSE_AFTER_MS = 2000


def _setup_logging(path: Path) -> None:
    """Log to `path` (stdlib only). force=True so it can be reconfigured."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(
            filename=str(path),
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(message)s",
            encoding="utf-8",
            force=True,
        )
    except OSError:
        logging.basicConfig(level=logging.INFO, force=True)


# -- pure helpers ------------------------------------------------------------------

_SYMBOLS = {
    "ok": ("✔", "#1a7f37"),
    "fail": ("✖", "#cf222e"),
    "warn": ("!", "#b08800"),
    "running": ("…", "#0969da"),
    "pending": ("·", "#6e7781"),
}
_SECRET_SUFFIXES = ("_KEY", "_TOKEN", "_SECRET")


def scrub(text: str, env: dict[str, str]) -> str:
    """Replace values of secret-looking env vars (len >= 6) with ***."""
    for name, value in env.items():
        if name.upper().endswith(_SECRET_SUFFIXES) and len(value) >= 6:
            text = text.replace(value, "***")
    return text


def error_report(results, env: dict[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    lines = [
        f"Python {sys.version.split()[0]}",
        f"Progetto: {Path(__file__).resolve().parents[2]}",
        "",
    ]
    for r in results:
        if r.status == "ok":
            continue
        lines.append(f"[{r.status}] {r.title}")
        for label, value in (
            ("Causa", r.why),
            ("Cosa fare", r.todo),
            ("Dettaglio", r.detail),
        ):
            if value:
                lines.append(f"  {label}: {value}")
    return scrub("\n".join(lines), dict(env))


def build_env(environ, keys: dict[str, str], settings: dict) -> dict[str, str]:
    env = {**environ, **keys}
    if settings.get("mic"):
        env["ULTRON_MIC"] = settings["mic"]
    return env


def row_text(result, elapsed: int | None = None) -> tuple[str, str, str]:
    """(symbol, text, colour) of a checklist row."""
    symbol, colour = _SYMBOLS.get(result.status, _SYMBOLS["pending"])
    text = result.title
    if result.status == "running" and elapsed is not None:
        text += f" ({elapsed} s)"
    return symbol, text, colour


def find_pythonw(executable: str) -> str:
    candidate = Path(executable).with_name("pythonw.exe")
    return str(candidate) if candidate.exists() else executable


def launch_ultron(args: list[str], popen=subprocess.Popen):  # noqa: ANN201
    cmd = [find_pythonw(sys.executable), "-m", "ultron.ultron_desktop", *args]
    logging.info("Lancio: %s", cmd)
    return popen(cmd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def stop_launched(app) -> None:  # noqa: ANN001
    """Close what launch_ultron started (a copy that was already open is not in it)."""
    import psutil

    try:
        top = psutil.Process(app.pid)
        for proc in [top, *top.children(recursive=True)]:
            proc.kill()
    except psutil.Error:  # already gone
        pass


def pick_service_log(home: Path) -> Path:
    """What the server and the HUD's build wrote, else server.log."""
    primary = home / "desktop-services.log"
    return primary if primary.exists() else home / "server.log"


def should_withdraw(worker_alive: bool, launched: bool) -> bool:
    """Closing the window before Ultron is launched must not kill the worker."""
    return worker_alive and not launched


def read_keys_plain(path: Path) -> dict[str, str]:
    """Stdlib-only, best effort reader of cloud-keys.env (for scrubbing)."""
    out: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip("\"'")
    except Exception:
        pass
    return out


def server_probe(desktop, is_open=None):
    """Closed ports are skipped: Windows takes a while to say no on each."""
    is_open = is_open or desktop._port_open
    return lambda: any(is_open(p) and desktop._is_ultron(p) for p in SERVER_PORTS)


def hud_probe(desktop, is_open=None):
    is_open = is_open or desktop._port_open
    return lambda: any(is_open(p) and desktop._is_hud(p) for p in HUD_PORTS)


def finish_action(state: str, hidden: bool) -> str:
    """What to do with the window when the checks end.

    "show": user closed it during the checks but a blocking check failed: bring
    it back. "destroy": hidden and fine. "close_later": visible and all ok.
    "keep": visible with warnings/failures: stay open.
    """
    if hidden:
        return "show" if state == "fail" else "destroy"
    return "close_later" if state == "ok" else "keep"


def post_repair_row(original, res):
    """Opening the keys file fixes nothing: the row must not turn green."""
    if original.fix == "open_keys" and res.status == "ok":
        status = original.status if original.status != "ok" else "warn"
        return replace(res, status=status)
    return res


def being_prepared(row) -> bool:  # noqa: ANN001
    """Is this the row of a WhatsApp that npm is still installing?"""
    return row is not None and row.key == "whatsapp" and row.detail == "installing"


def follow_install(check, update, sleep=time.sleep) -> None:  # noqa: ANN001
    """Look again every 3 s, for 10 minutes at most, until there is something to press
    or to say."""
    for _ in range(200):
        sleep(3)
        row = check()
        if not being_prepared(row):
            update(row)
            return


SUMMARY_MAX = 1000  # the server refuses longer messages


def build_summary(results, env: dict[str, str], today) -> tuple[str, str] | None:  # noqa: ANN001
    """(text, dedup key) for the "Ultron started with problems" message, or None.

    One line per warn/fail row (the WhatsApp row is left out: the message goes
    there). Secret values are scrubbed. The key is the day plus a hash of the
    lines, so the same warning is not sent at every start of the day.
    """
    lines = [
        f"• {r.title}: {r.why or r.status}"
        for r in results
        if r.key != "whatsapp" and r.status in ("warn", "fail")
    ]
    if not lines:
        return None
    body = scrub("\n".join(lines), env)
    digest = hashlib.sha1(body.encode("utf-8")).hexdigest()[:10]
    text = ("⚠️ Ultron è partito con dei problemi:\n" + body)[:SUMMARY_MAX]
    return text, f"startup:{today:%Y-%m-%d}:{digest}"


def post_summary(sc, ctx, results, today=datetime.date.today) -> bool:  # noqa: ANN001
    """Send the summary through the local server. Runs on the worker thread, never
    raises; a failure is logged by type only and does not touch the checklist."""
    try:
        if sc.overall(results) == "ok":
            return False
        built = build_summary(
            results, dict(ctx.env), today() if callable(today) else today
        )
        if built is None:
            return False
        port = sc._ultron_port(ctx.http)
        if port is None:
            return False
        text, key = built
        ctx.http.post(
            f"http://127.0.0.1:{port}/v1/ultron/notify",
            json={"text": text, "key": key},
            timeout=20,
        )
        return True
    except Exception as exc:
        logging.warning("Riassunto dell'avvio non inviato: %s", type(exc).__name__)
        return False


def run_sequence(
    sc,
    ctx,
    on_update,
    launch,
    server_up,
    hud_up,
    log_tail,
    server_timeout: float = SERVER_TIMEOUT,
    hud_timeout: float = HUD_TIMEOUT,
    first_run: bool = True,
    app=None,
    stop=stop_launched,
):
    """Launch Ultron, then check the rest while it starts.

    app: what main() started already, when no copy was open; stop: closes it. Without
    it, always launch on a first run: ultron_desktop's mutex and --open branch show the
    HUD of an already running copy. On "Riprova" (retry) skip it if a server answers.
    """
    results = []
    if app is None:  # a blocked copy would keep the new one from starting
        results = sc.run_checks(ctx, on_update, pre=sc.BEFORE_LAUNCH)
        if first_run or not server_up():
            app = launch()
    checks = sc.WHILE_STARTING if results else sc.PRE_CHECKS
    with ThreadPoolExecutor(len(checks)) as pool:  # the provider's answer can be slow
        rows = [pool.submit(sc.run_checks, ctx, on_update, pre=[c]) for c in checks]
        if any(r.key == "python" and r.status == "fail" for r in rows[0].result()):
            if app is not None:
                stop(app)  # half of it is missing: it would only sit there
            return results + [r for row in rows for r in row.result()]
        server = sc.wait_service(
            "server", "Server di Ultron", server_up, server_timeout, on_update, log_tail
        )
        if server.status == "ok":
            hud = sc.wait_service(
                "hud", "Interfaccia (HUD)", hud_up, hud_timeout, on_update, lambda: ""
            )
        else:
            hud = type(server)("hud", "Interfaccia (HUD)", "pending")
            on_update(hud)
        results += [r for row in rows for r in row.result()]
    results += [server, hud]
    if server.status == "ok":
        # The bridge lives in the server, so WhatsApp is checked once it is up.
        results += sc.run_checks(ctx, on_update, extra=[sc.check_whatsapp], pre=())
        try:
            post_summary(sc, ctx, results)
        except Exception as exc:
            logging.warning("Riassunto dell'avvio: %s", type(exc).__name__)
    else:
        wa = type(server)("whatsapp", _INITIAL_TITLES["whatsapp"], "pending")
        on_update(wa)
        results.append(wa)
    return results


# -- windows (tkinter only inside these functions) ---------------------------------


def _copy_to_clipboard(root, text: str) -> None:
    root.clipboard_clear()
    root.clipboard_append(text)
    root.update()


def _open_log() -> None:
    try:
        os.startfile(str(LOG))  # type: ignore[attr-defined]  # Windows only
    except Exception:
        logging.exception("Impossibile aprire il log")


def _fatal_window(text: str) -> None:
    """Last resort: plain tkinter window with the error and Apri log / Copia errore."""
    try:
        import tkinter as tk

        root = tk.Tk()
        root.title("Avvio di Ultron")
        tk.Label(
            root,
            text="Ultron non è partito.",
            font=("Segoe UI", 11, "bold"),
            fg="#cf222e",
        ).pack(padx=12, pady=(12, 4), anchor="w")
        box = tk.Text(root, width=90, height=18, font=("Consolas", 9))
        secrets = {
            **os.environ,
            **read_keys_plain(Path.home() / ".openjarvis" / "cloud-keys.env"),
        }
        box.insert("1.0", scrub(text, secrets))
        box.configure(state="disabled")
        box.pack(padx=12, pady=4)
        bar = tk.Frame(root)
        bar.pack(pady=8)
        tk.Button(bar, text="Apri log", command=_open_log).pack(side="left", padx=4)
        tk.Button(
            bar,
            text="Copia errore",
            command=lambda: _copy_to_clipboard(root, scrub(text, secrets)),
        ).pack(side="left", padx=4)
        root.mainloop()
    except Exception:
        logging.exception("Impossibile mostrare la finestra di errore")


ROW_ORDER = [
    "python",
    "keys",
    "provider",
    "ollama",
    "stale",
    "server",
    "hud",
    "mic",
    "whatsapp",
]
_INITIAL_TITLES = {
    "python": "Python e dipendenze",
    "keys": "File delle chiavi",
    "provider": "Chiave del provider valida",
    "ollama": "Modello locale",
    "stale": "Copia di Ultron in esecuzione",
    "server": "Server di Ultron",
    "hud": "Interfaccia (HUD)",
    "mic": "Microfono",
    "whatsapp": "WhatsApp",
}


class ChecklistWindow:
    """Thin tkinter shell. All logic lives in the pure helpers above."""

    def __init__(  # noqa: ANN204
        self, sc, desktop, forwarded_args: list[str], keys_path: Path, app=None
    ):
        import tkinter as tk
        from tkinter import font as tkfont

        self.tk = tk
        self.sc, self.desktop, self.args, self.keys_path = (
            sc,
            desktop,
            forwarded_args,
            keys_path,
        )
        self.results: dict[str, object] = {}
        self.started: dict[str, float] = {}
        self.rows: dict[str, dict] = {}
        self.busy = False
        self.worker_alive = False
        self.app = app  # the process main() started
        self.launched = False
        self.hidden = False
        self.first_run = True
        self.env: dict[str, str] = dict(os.environ)
        self.root = tk.Tk()
        self.root.report_callback_exception = self._log_callback_error
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.title("Avvio di Ultron")
        self.root.resizable(False, False)
        self.root.attributes("-topmost", True)
        base = tkfont.Font(family="Segoe UI", size=10)
        self.base_font = base
        body = tk.Frame(self.root, padx=14, pady=12)
        body.pack(fill="both")
        for key in ROW_ORDER:
            self._make_row(body, key)
        bar = tk.Frame(self.root, pady=8)
        bar.pack()
        for label, cmd in (
            ("Apri log", _open_log),
            ("Copia errore", self._copy_error),
            ("Riprova", self.start),
        ):
            tk.Button(bar, text=label, command=cmd, font=base).pack(side="left", padx=4)
        self._tick()

    def _make_row(self, parent, key: str) -> None:
        tk = self.tk
        frame = tk.Frame(parent)
        frame.pack(fill="x", anchor="w")
        top = tk.Frame(frame)
        top.pack(fill="x")
        sym = tk.Label(top, width=2, font=self.base_font)
        sym.pack(side="left")
        txt = tk.Label(top, anchor="w", font=self.base_font)
        txt.pack(side="left")
        fix = tk.Button(top, font=self.base_font)
        info = tk.Label(
            frame,
            anchor="w",
            justify="left",
            wraplength=420,
            font=("Segoe UI", 9),
            fg="#57606a",
        )
        self.rows[key] = {"sym": sym, "txt": txt, "fix": fix, "info": info}
        self._render(self.sc.CheckResult(key, _INITIAL_TITLES[key], "pending"))

    @staticmethod
    def _log_callback_error(exc, val, tb) -> None:
        logging.error("Errore nella finestra", exc_info=(exc, val, tb))

    def _post(self, fn, *args) -> None:
        """Schedule fn on the Tk thread; safe if the window is already gone."""
        try:
            self.root.after(0, fn, *args)
        except (self.tk.TclError, RuntimeError):
            logging.info("Finestra già chiusa: aggiornamento ignorato")

    def _on_close(self) -> None:
        if should_withdraw(self.worker_alive, self.launched):
            logging.info("Finestra nascosta: Ultron non è ancora partito")
            self.hidden = True
            self.root.withdraw()
        else:
            self.root.destroy()

    def _render_all(self) -> None:
        for r in list(self.results.values()):
            self._render(r)

    # UI updates: always on the Tk thread
    def update_row(self, result) -> None:
        self._post(self._on_update, result)

    def _on_update(self, result) -> None:
        if result.status == "running":
            self.started[result.key] = time.time()
        self.results[result.key] = result
        self._render(result)

    def _render(self, r) -> None:
        row = self.rows.get(r.key)
        if row is None:
            return
        elapsed = None
        if r.key in self.started:
            elapsed = int(time.time() - self.started[r.key])
        symbol, text, colour = row_text(r, elapsed)
        row["sym"].configure(text=symbol, fg=colour)
        row["txt"].configure(text=text)
        info = "\n".join(
            x for x in (r.why, r.todo) if x and r.status in ("warn", "fail")
        )
        if info:
            row["info"].configure(text=info)
            row["info"].pack(fill="x", padx=(28, 0))
        else:
            row["info"].pack_forget()
        if r.fix and r.status in ("warn", "fail") and not self.busy:
            row["fix"].configure(
                text=r.fix_label or "Ripara", command=lambda: self._repair(r)
            )
            row["fix"].pack(side="right", padx=(12, 0))
        else:
            row["fix"].pack_forget()

    def _tick(self) -> None:
        for key, r in list(self.results.items()):
            if getattr(r, "status", "") == "running":
                self._render(r)
        self.root.after(1000, self._tick)

    def _copy_error(self) -> None:
        _copy_to_clipboard(
            self.root, error_report(list(self.results.values()), env=self.env)
        )

    # worker threads
    def start(self) -> None:
        if self.busy:
            return
        self.busy = True
        self.worker_alive = True
        self.launched = self.app is not None
        self.results.clear()
        self.started.clear()
        for key in ROW_ORDER:
            self._render(self.sc.CheckResult(key, _INITIAL_TITLES[key], "pending"))
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self) -> None:
        try:
            settings = self.desktop.load_settings()
            env = build_env(os.environ, self.sc.read_keys(self.keys_path), settings)
            self.env = env
            ctx = self.sc.Context(
                self.keys_path,
                env,
                self.sc.httpx.Client(timeout=5),  # opened once for every question
                self.desktop.pick_mic,
            )
            self.ctx = ctx
            first_run, self.first_run = self.first_run, False
            app, self.app = self.app, None
            results = run_sequence(
                self.sc,
                ctx,
                self.update_row,
                launch=self._launch,
                server_up=server_probe(self.desktop),
                hud_up=hud_probe(self.desktop),
                log_tail=lambda: self.sc.tail(pick_service_log(self.desktop.HOME_DIR)),
                first_run=first_run,
                app=app,
            )
            state = self.sc.overall(results)
            logging.info("Esito checklist: %s", state)
            self._post(self._finished, state)
        except Exception:
            logging.exception("Checklist interrotta")
            report = traceback.format_exc()
            self._post(self._crashed, report)

    def _launch(self):  # noqa: ANN202
        app = launch_ultron(self.args)
        self.launched = True
        return app

    def _crashed(self, report: str) -> None:
        self.busy = False
        self.worker_alive = False
        _fatal_window(scrub(report, self.env))
        if self.hidden:
            self.root.destroy()

    def _finished(self, state: str) -> None:
        self.busy = False
        self.worker_alive = False
        self._render_all()
        if state == "ok":  # else it has something to ask: Ultron's window would hide it
            try:
                self.root.attributes("-topmost", False)
            except self.tk.TclError:
                pass
        if being_prepared(self.results.get("whatsapp")):
            threading.Thread(
                target=follow_install,
                args=(lambda: self.sc.check_whatsapp(self.ctx), self.update_row),
                daemon=True,
            ).start()
        action = finish_action(state, self.hidden)
        if action == "show":
            self.hidden = False
            self.root.deiconify()
            self.root.lift()
        elif action == "destroy":
            self.root.destroy()
        elif action == "close_later":
            self.root.after(CLOSE_AFTER_MS, self.root.destroy)

    def _repair(self, r) -> None:
        row = self.rows[r.key]
        self.busy = True
        self._render_all()  # hides every Ripara button while a repair runs

        def progress(msg: str) -> None:
            self._post(lambda: row["info"].configure(text=msg))
            self._post(lambda: row["info"].pack(fill="x", padx=(28, 0)))

        def work() -> None:
            try:
                res = self.sc.repair(
                    r.fix,
                    self.env,
                    progress,
                    keys_path=self.keys_path,
                    current=r,
                )
            except Exception:
                logging.exception("Riparazione fallita")
                res = self.sc.CheckResult(
                    r.key,
                    r.title,
                    "fail",
                    why="Riparazione fallita",
                    detail=traceback.format_exc(),
                )
            self._post(self._repaired, r, replace(res, key=r.key, title=r.title))

        threading.Thread(target=work, daemon=True).start()

    def _repaired(self, original, res) -> None:
        self.busy = False
        self._on_update(post_repair_row(original, res))
        self._render_all()

    def run(self) -> None:
        self.root.after(10, self.start)
        self.root.mainloop()


# -- main --------------------------------------------------------------------------


def main(argv: list[str]) -> int:
    _setup_logging(LOG)  # before any heavy import, so import failures get logged
    try:
        # With no copy open there is nothing to look at first: Ultron starts now, and
        # the checks run beside it.
        win = importlib.import_module("ultron.win")
        app = None if win.ultron_running() else launch_ultron(list(argv))
        sc = importlib.import_module("ultron.startup_checks")
        desktop = importlib.import_module("ultron.ultron_desktop")
        logging.info("Avvio checklist, argomenti: %s", argv)
        ChecklistWindow(sc, desktop, list(argv), desktop.KEYS, app).run()
        return 0
    except Exception as e:
        logging.exception("Avvio fallito")
        text = traceback.format_exc()
        if isinstance(e, ImportError):
            text = "ImportError: manca un pacchetto o un modulo di Ultron.\n\n" + text
        _fatal_window(text)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
