"""Ultron PC control (Windows): open/close apps, system status, temp cleanup,
startup apps.

Safety model (OWASP LLM06 "excessive agency"): read-only and low-risk actions
run directly. Anything that closes, deletes or changes settings is only
*prepared* here and returned as {"confirm": ...}; the brain holds it and runs
``execute()`` only after the user's next message is a clear yes. Websites the
user didn't name themselves also need a yes, so injected text can't use the
browser to leak data to an attacker's URL.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Callable, NamedTuple
from urllib.parse import quote_plus, urlparse

import psutil

from ultron.core.utils import open_path

logger = logging.getLogger(__name__)

_MAC = sys.platform == "darwin"

# site -> when open_website last opened it. ponytail: time only; a tab closed
# within 3 minutes is "still open" until then.
_OPENED: dict[str, float] = {}


def in_front(
    opener: Callable[[str], Any], target: str, tab: bool = False, name: str = ""
) -> None:
    """Open something and, without waiting, bring its window in front: Windows leaves
    what a program in the background opens behind the window in use. It may open in a
    window that is there already: a browser's (*tab*), or one with *name* in the title."""
    try:
        from ultron.server.desktop_control import bring_new, shown
    except Exception:  # not on Windows
        opener(target)
        return
    before = shown()
    opener(target)
    threading.Thread(
        target=bring_new, args=(before,), kwargs={"tab": tab, "name": name}, daemon=True
    ).start()


def named_by_user(host: str, said: str) -> bool:
    """Did the user name this site? Only then it opens without a yes. What counts is
    the name its owner registered: "wikipedia" for it.wikipedia.org, but "evil" for
    wikipedia.evil.com."""
    base, said = host.lower().removeprefix("www."), said.lower()
    parts = base.split(".")
    shared = {"co", "com", "org", "net", "gov", "gob", "ac", "edu"}  # as in .co.uk
    at = -3 if len(parts) > 2 and parts[-2] in shared else -2
    name = parts[at] if len(parts) > 1 else base
    if len(name) < 4:
        return bool(re.search(rf"\b{re.escape(name)}\b", said)) if name else False
    return base in said or name in said.replace(" ", "")


def _running(app: str) -> int | None:
    try:
        from ultron.server.desktop_control import app_window
    except Exception:  # not on Windows
        return None
    return app_window(app)


def _switch_to_tab(site: str) -> bool:
    try:
        from ultron.server.desktop_control import switch_to_tab
    except Exception:  # not on Windows
        return False
    return switch_to_tab(site)


def _showing(site: str) -> bool:
    """A window of the user's (not Ultron's) already shows this site, e.g. "GitHub - Edge"."""
    try:
        from ultron.server.desktop_control import _HWNDS, _find_hwnd
    except Exception:  # not on Windows
        return False
    name = site.split(".")[0]
    _HWNDS.pop(name, None)  # the tab may have changed since: look again
    return len(name) > 2 and _find_hwnd(name, name) is not None


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Open/launch an app on the user's PC by name (e.g. Chrome, Edge, Notepad, VS Code, Spotify, Calculator, File Explorer, Settings).",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_website",
            "description": (
                "Open a website in the USER'S OWN everyday browser (Edge/Chrome, where they are signed in), or search "
                "Google when given plain words. To read or click on that page afterwards, use desktop_elements and "
                "desktop_click with app 'Edge' (or 'Chrome'). Never call this again for a site already open."
            ),
            "parameters": {
                "type": "object",
                "properties": {"url_or_search": {"type": "string"}},
                "required": ["url_or_search"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "system_status",
            "description": "Current CPU, RAM and disk usage plus the apps using the most memory/CPU.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_app",
            "description": "Close a running app by name (asks the user to confirm first; unsaved work may be lost).",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clean_temp_files",
            "description": "Free disk space by deleting temporary files older than a day (shows the size and asks the user to confirm first).",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "startup_apps",
            "description": "List apps that start automatically with Windows and whether each is enabled.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_startup_app",
            "description": "Enable or disable an app starting with Windows (asks the user to confirm first).",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "enabled": {"type": "boolean"},
                },
                "required": ["name", "enabled"],
            },
        },
    },
]
NAMES = {t["function"]["name"] for t in TOOLS}

# Never offered for closing: killing these breaks Windows or Ultron itself.
_PROTECTED = {
    "system",
    "registry",
    "smss",
    "csrss",
    "wininit",
    "winlogon",
    "services",
    "lsass",
    "svchost",
    "dwm",
    "explorer",
    "fontdrvhost",
    "sihost",
    "ctfmon",
    "conhost",
    "audiodg",
    "memory compression",
    "python",
    "pythonw",
    "node",
    "uv",
    "ollama",
    "ollama app",
    "llama-server",
    "ultron",
    "msmpeng",
}

_ALIASES = {
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "notepad": "notepad",
    "calculator": "calc",
    "calc": "calc",
    "paint": "mspaint",
    "file explorer": "explorer",
    "explorer": "explorer",
    "files": "explorer",
    "settings": "ms-settings:",
    "task manager": "taskmgr",
    "terminal": "wt",
    "cmd": "cmd",
    "command prompt": "cmd",
    "powershell": "powershell",
    "vs code": "code",
    "vscode": "code",
    "visual studio code": "code",
    "control panel": "control",
}

# Italian names of the apps above (and of processes to close).
ITALIAN = {
    "calcolatrice": "calculator",
    "blocco note": "notepad",
    "blocconote": "notepad",
    "esplora file": "explorer",
    "esplora risorse": "explorer",
    "gestione risorse": "explorer",
    "impostazioni": "settings",
    "gestione attività": "task manager",
    "gestione attivita": "task manager",
    "terminale": "terminal",
    "prompt dei comandi": "cmd",
    "pannello di controllo": "control panel",
    "disegno": "paint",
}


# -- helpers -------------------------------------------------------------------


def _app_dirs() -> list[Path]:
    """Where macOS keeps apps: the Start Menu's equivalent."""
    return [
        Path("/Applications"),
        Path("/System/Applications"),
        Path("/Applications/Utilities"),
        Path.home() / "Applications",
    ]


# Well-known sites, opened without asking the model when no app has that name.
SITES = {  # name -> address
    "youtube": "youtube.com",
    "gmail": "mail.google.com",
    "google": "google.com",
    "google maps": "google.com/maps",
    "instagram": "instagram.com",
    "facebook": "facebook.com",
    "tiktok": "tiktok.com",
    "tik tok": "tiktok.com",
    "twitter": "twitter.com",
    "reddit": "reddit.com",
    "netflix": "netflix.com",
    "twitch": "twitch.tv",
    "spotify": "spotify.com",
    "amazon": "amazon.it",
    "wikipedia": "it.wikipedia.org",
    "github": "github.com",
    "chatgpt": "chatgpt.com",
    "whatsapp web": "web.whatsapp.com",
}
_APPS: dict[str, Any] = {"at": -1e9, "found": {}}  # the last look at the Start Menu
_STORE: dict[str, Any] = {"at": -1e9, "found": {}}  # and at the Store's apps


def _start_menu_shortcuts(newer_than: float = 300) -> dict[str, Path]:
    """What `_find_shortcuts` found in the last *newer_than* seconds, or finds now."""
    if time.monotonic() - _APPS["at"] > newer_than:
        _APPS.update(at=time.monotonic(), found=_find_shortcuts())
    return _APPS["found"]


class _StoreApp(NamedTuple):
    """An app from the Microsoft Store: it has a name and an address, not a file."""

    stem: str
    target: str

    def __str__(self) -> str:
        return self.target


def _store_apps(newer_than: float = 1e8) -> dict[str, _StoreApp]:
    """The Store's apps by name. The look is slow, so it is kept until a name is
    missing."""
    if _MAC:
        return {}
    if time.monotonic() - _STORE["at"] > newer_than:
        from ultron import win

        try:
            found = {n.lower(): _StoreApp(n, t) for n, t in win.store_apps().items()}
        except Exception as exc:  # Windows won't tell: the Start Menu is enough
            logger.info("Store apps not readable: %s", type(exc).__name__)
            found = {}
        _STORE.update(at=time.monotonic(), found=found)
    return _STORE["found"]


def _store_app(key: str) -> _StoreApp | None:
    """The Store app of that name, or whose name contains it (the shortest)."""
    for age in (1e8, 30):
        apps = _store_apps(age)
        named = [n for n in apps if re.search(rf"\b{re.escape(key)}\b", n)]
        if named:
            return apps.get(key) or apps[min(named, key=len)]
    return None


def _shortcut(key: str) -> Path | None:
    """The app of that name, or whose name contains it. One installed just now counts:
    when it isn't there, or isn't there any more, look again."""
    for age in (300, 3):
        lnks = _start_menu_shortcuts(age)
        if key in lnks and not lnks[key].exists():
            continue
        if key in lnks:
            return lnks[key]
        partial = [p for n, p in lnks.items() if key in n]
        if (
            _MAC
        ):  # whole words first, then the shortest name: "codex" -> Codex, not CodexBar
            partial.sort(
                key=lambda p: (
                    not re.search(rf"\b{re.escape(key)}\b", p.stem.lower()),
                    len(p.stem),
                )
            )
        if partial:
            return partial[0]
    return None


def known_app(key: str) -> bool:
    """Is it surely an app of this PC? "open photoshop" names Adobe Photoshop 2026; a
    word that several apps share, or a site, is no sure answer."""
    apps = {**_store_apps(), **_start_menu_shortcuts()}
    if key in _ALIASES or key in apps:
        return True
    named = [n for n in apps if re.search(rf"\b{re.escape(key)}\b", n)]
    return len(named) == 1 and len(key) >= 4 and key not in SITES


def _find_shortcuts() -> dict[str, Path]:
    """App name -> what opens it: Start Menu shortcuts on Windows, installed apps on macOS."""
    if _MAC:
        # One level only: an .app bundle nests its own helper apps.
        found: dict[str, Path] = {}
        for root in _app_dirs():
            for app in root.glob("*.app"):
                found.setdefault(app.stem.lower(), app)
        return found
    roots = [
        Path(os.environ.get("ProgramData", r"C:\ProgramData"))
        / r"Microsoft\Windows\Start Menu\Programs",
        Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
    ]
    found: dict[str, Path] = {}
    for root in roots:
        if root.exists():
            for lnk in root.rglob("*.lnk"):
                found.setdefault(lnk.stem.lower(), lnk)
    return found


def _program_of_window(app: str) -> str:
    """The program behind the open window called *app*, or ""."""
    hwnd = _running(app)
    if not hwnd:
        return ""
    from ultron.server.desktop_control import _program_of

    program = _program_of(hwnd)
    # Older Store apps share one program that draws their windows: it isn't theirs.
    return "" if program == "applicationframehost" else program


def _match_processes(name: str) -> list[psutil.Process]:
    """Running user apps whose exe or friendly name matches *name*."""
    from ultron.server.app_tracker import _NAMES

    want = name.lower().strip().removesuffix(".exe")
    want = ITALIAN.get(want, want)
    exe_targets = {k for k, v in _NAMES.items() if want in v.lower() or want == k}
    exe_targets.add(_ALIASES.get(want, want))
    # An app whose program has another name: "Foto" is Photos.exe. Its window tells.
    if program := _program_of_window(want):
        exe_targets.add(program)
    procs = []
    for p in psutil.process_iter(["name", "username"]):
        exe = (p.info["name"] or "").lower().removesuffix(".exe")
        if exe in _PROTECTED or not p.info.get("username"):
            continue
        if exe in exe_targets or (len(want) >= 4 and want in exe):
            procs.append(p)
    return procs


def _dir_size(path: Path, older_than: float) -> tuple[int, int]:
    size = count = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                st = os.stat(os.path.join(root, f))
                if st.st_mtime < older_than:
                    size += st.st_size
                    count += 1
            except OSError:
                pass
    return size, count


def _temp_dirs() -> list[Path]:
    dirs = [Path(os.environ.get("TEMP", "")), Path(r"C:\Windows\Temp")]
    return [d for d in dict.fromkeys(dirs) if str(d) and d.exists()]


_RUN_KEYS = [
    ("HKCU", r"Software\Microsoft\Windows\CurrentVersion\Run"),
    ("HKLM", r"Software\Microsoft\Windows\CurrentVersion\Run"),
]
_APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"


def _startup_entries() -> list[dict[str, Any]]:
    import winreg

    out = []
    for hive_name, key in _RUN_KEYS:
        hive = (
            winreg.HKEY_CURRENT_USER
            if hive_name == "HKCU"
            else winreg.HKEY_LOCAL_MACHINE
        )
        try:
            with winreg.OpenKey(hive, key) as k:
                i = 0
                while True:
                    try:
                        name, _cmd, _ = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    i += 1
                    enabled = True
                    try:  # Task Manager's on/off flag: first byte 0x03 = disabled
                        with winreg.OpenKey(hive, _APPROVED) as a:
                            enabled = winreg.QueryValueEx(a, name)[0][0] != 3
                    except OSError:
                        pass
                    out.append({"name": name, "enabled": enabled, "scope": hive_name})
        except OSError:
            pass
    return out


# -- tools (called by the brain) ------------------------------------------------


def run(name: str, args: dict[str, Any], said: str) -> Any:
    """Run a tool. Returns a result, or {"confirm": text, "action": ..., "args": ...}."""
    if name == "open_app":
        target = str(args.get("name", "")).strip()
        # "the Edge browser", "Calculator app" -> "edge", "calculator"
        key = re.sub(
            r"^(the|my|il|lo|la|l['’]|app|applicazione|programma)\s*\b"
            r"|\s+(browser|app|application|program|applicazione|programma)$",
            "",
            target.lower(),
        ).strip()
        key = ITALIAN.get(key, key)
        # Already open? Bring it forward rather than start one more copy each time.
        if not re.search(r"\b(new|another|nuov[ao]|un'?altr[ao])\b", said, re.I) and (
            hwnd := _running(key)
        ):
            from ultron.server.desktop_control import focus

            focus(hwnd)
            return f"{target} was already open; I brought it to the front."
        if key in _ALIASES and not _MAC:  # the list holds Windows targets
            in_front(open_path, _ALIASES[key])  # a fixed allow-list target
            return f"Opened {target}."
        if hit := _shortcut(key) or _store_app(key):
            in_front(open_path, str(hit))  # noqa: S606 -- a Start Menu shortcut / installed app
            return f"Opened {hit.stem}."
        return f"I couldn't find an app called {target} on this PC."

    if name == "open_website":
        raw = str(args.get("url_or_search", "")).strip()[:300]
        if not raw:
            return "Nothing to open."
        looks_url = "." in raw.split()[0] and " " not in raw
        if not looks_url:
            url = f"https://www.google.com/search?q={quote_plus(raw)}"
            in_front(webbrowser.open, url, tab=True)
            return f"Searching Google for {raw}."
        url = raw if raw.startswith(("http://", "https://")) else f"https://{raw}"
        host = (urlparse(url).hostname or "").lower()
        if urlparse(url).scheme not in ("http", "https") or not host:
            return "That isn't a web address I can open."
        base = host.removeprefix("www.")
        # The site in a tab already (any browser window): switch to it, no new tab.
        # Only for the bare site: "github.com/x/y" may be another page of it.
        if urlparse(url).path in ("", "/") and _switch_to_tab(base):
            return f"{host} was already open; I switched to its tab."
        if time.monotonic() - _OPENED.get(base, -1e9) < 180 or _showing(
            base
        ):  # no duplicate tabs
            return (
                f"{host} is already open in the user's browser. Use desktop_elements and "
                "desktop_click with app 'Edge' to read or click on it."
            )
        if named_by_user(host, said):
            in_front(webbrowser.open, url, tab=True)
            _OPENED[base] = time.monotonic()
            return f"Opened {host}."
        # Not named by the user: could be injected (data exfiltration via URL).
        return {
            "confirm": f"I'd like to open {host}. Say yes to open it, or cancel.",
            "action": "open_url",
            "args": {"url": url},
        }

    if name == "system_status":
        disk = shutil.disk_usage("C:\\")
        mem = psutil.virtual_memory()
        # ponytail: rank by memory only; timing CPU per process took ~10 s on
        # this laptop. Overall CPU % is still reported.
        heavy: dict[str, float] = {}
        for p in psutil.process_iter(["name", "memory_info"]):
            try:
                n = (p.info["name"] or "?").removesuffix(".exe")
                heavy[n] = heavy.get(n, 0.0) + p.info["memory_info"].rss / 2**20
            except (psutil.Error, AttributeError):
                pass
        top = sorted(heavy.items(), key=lambda kv: -kv[1])[:6]
        return {
            "cpu_pct": psutil.cpu_percent(0.3),
            "ram_used_pct": mem.percent,
            "ram_free_gb": round(mem.available / 2**30, 1),
            "disk_c_free_gb": round(disk.free / 2**30, 1),
            "disk_c_used_pct": round(disk.used / disk.total * 100),
            "top_apps_by_memory": [{"app": n, "ram_mb": round(m)} for n, m in top],
        }

    if name == "close_app":
        target = str(args.get("name", "")).strip()
        procs = _match_processes(target)
        if not procs:
            return f"{target} isn't running (or it's a protected system app I won't close)."
        exe = procs[0].info["name"].removesuffix(".exe")
        return {
            "confirm": f"I'm about to close {exe} ({len(procs)} process{'es' if len(procs) > 1 else ''}). "
            "Unsaved work there may be lost. Say yes to close it, or cancel.",
            "action": "close_app",
            "args": {"name": target},
        }

    if name == "clean_temp_files":
        cutoff = time.time() - 86400
        total = count = 0
        for d in _temp_dirs():
            s, c = _dir_size(d, cutoff)
            total, count = total + s, count + c
        if not count:
            return "There are no old temp files to clean."
        return {
            "confirm": f"I can delete {count} temp files older than a day, freeing about {total / 2**20:.0f} MB. "
            "Say yes to clean them, or cancel.",
            "action": "clean_temp",
            "args": {},
        }

    if name == "startup_apps":
        return {"startup_apps": _startup_entries()}

    if name == "set_startup_app":
        target = str(args.get("name", "")).strip().lower()
        enable = bool(args.get("enabled"))
        hit = next(
            (e for e in _startup_entries() if target and target in e["name"].lower()),
            None,
        )
        if hit is None:
            return f"No startup app matches {target}."
        if hit["scope"] == "HKLM":
            return f"{hit['name']} is set for all users; changing it needs administrator rights, so use Task Manager > Startup apps."
        verb = "enable" if enable else "disable"
        return {
            "confirm": f"I'm about to {verb} {hit['name']} starting with Windows. Say yes to confirm, or cancel.",
            "action": "set_startup",
            "args": {"name": hit["name"], "enabled": enable},
        }

    return f"Unknown PC tool {name}"


def execute(action: str, args: dict[str, Any]) -> str:
    """Run a user-approved action prepared by run()."""
    if action == "open_url":
        in_front(webbrowser.open, args["url"], tab=True)
        return f"Opened {urlparse(args['url']).hostname}."

    if action == "close_app":
        procs = _match_processes(args["name"])
        for p in procs:
            try:
                p.terminate()
            except psutil.Error:
                pass
        _gone, alive = psutil.wait_procs(procs, timeout=5)
        return (
            f"Closed {args['name']}."
            if not alive
            else f"Asked {args['name']} to close; {len(alive)} process(es) are still running."
        )

    if action == "clean_temp":
        cutoff = time.time() - 86400
        freed = deleted = 0
        for d in _temp_dirs():
            for root, _dirs, files in os.walk(d):
                for f in files:
                    path = os.path.join(root, f)
                    try:
                        st = os.stat(path)
                        if st.st_mtime < cutoff:
                            os.remove(path)
                            freed += st.st_size
                            deleted += 1
                    except OSError:
                        pass  # in use or protected: skip
        return f"Done. Deleted {deleted} temp files and freed about {freed / 2**20:.0f} MB. Files in use were skipped."

    if action == "set_startup":
        import winreg

        flag = (b"\x02" if args["enabled"] else b"\x03") + b"\x00" * 11
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _APPROVED) as k:
            winreg.SetValueEx(k, args["name"], 0, winreg.REG_BINARY, flag)
        return f"{args['name']} will {'now' if args['enabled'] else 'no longer'} start with Windows."

    return f"Unknown action {action}"
