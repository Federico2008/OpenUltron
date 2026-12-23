"""The HUD without a development server.

The desktop app used to run the HUD through Vite's dev server: four extra processes
(~500 MB) for as long as Ultron was open. Now the frontend is built once, again only
when its sources change, and Ultron's own server hands out the files on the HUD's usual
address, so the settings the browser saved for it stay valid.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import os
import shutil
import socket
import subprocess
from pathlib import Path
from typing import Any

from ultron.core.paths import get_config_dir

log = logging.getLogger("ultron.desktop")

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
# Every build has its own folder, named in `current`: files in use can't be replaced on
# Windows, and a page is never served half built.
BUILDS = get_config_dir() / "hud"
CURRENT = BUILDS / "current"
BUILD_TIMEOUT = 150  # seconds
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_API = ("/v1", "/health")  # same as the proxy in vite.config.ts
# Spelled out: on Windows Python asks the registry, where other programs sometimes set
# .js to text/plain, and the browser then refuses to run the page.
_TYPES = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".wasm": "application/wasm",
}


# -- building (desktop app) ---------------------------------------------------------


def fingerprint(frontend: Path) -> str:
    """Changes when anything that goes into the built HUD changes."""
    files = [
        p for p in frontend.iterdir() if p.is_file() and p.suffix != ".tsbuildinfo"
    ]
    for folder in ("src", "public"):
        files += [p for p in (frontend / folder).rglob("*") if p.is_file()]
    h = hashlib.sha256()
    for p in sorted(files):
        h.update(p.relative_to(frontend).as_posix().encode() + b"\0")
        h.update(p.read_bytes())
    for k, v in sorted(os.environ.items()):  # what vite.config.ts bakes into the page
        if k.startswith("VITE_"):
            h.update(f"{k}={v}\0".encode())
    return h.hexdigest()[:16]


def current() -> Path | None:
    """Folder of the finished build, if there is one."""
    try:
        folder = BUILDS / CURRENT.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return folder if (folder / "index.html").is_file() else None


def build(out: Any = subprocess.DEVNULL, run=subprocess.run) -> bool:
    """Make sure a built HUD exists, up to date if possible. False: there is none."""
    try:
        want = fingerprint(FRONTEND)
        have = current()
        if have and have.name == want:
            return True
        node = shutil.which("node")
        # On Windows which("npm") can return a shell script that can't be started.
        npm = (os.name == "nt" and shutil.which("npm.cmd")) or shutil.which("npm")
        if not node or not npm:
            return have is not None
        target = BUILDS / want
        vite = FRONTEND / "node_modules" / "vite" / "bin" / "vite.js"
        # No absolute API address: the page and the API share one origin.
        env = {**os.environ, "VITE_API_URL": "", "ULTRON_DESKTOP_HUD": "1"}

        def step(cmd: list[str]) -> bool:
            opts = {"cwd": FRONTEND, "env": env, "stdout": out, "stderr": out}
            done = run(cmd, timeout=BUILD_TIMEOUT, creationflags=NOWIN, **opts)
            return done.returncode == 0

        def bundle() -> bool:
            shutil.rmtree(target, ignore_errors=True)
            cmd = [node, str(vite), "build", "--outDir", str(target), "--emptyOutDir"]
            return vite.is_file() and step(cmd) and (target / "index.html").is_file()

        log.info("Building the HUD")
        # A failure usually means packages are missing or old after an update.
        if not bundle():
            step([npm, "install", "--no-audit", "--no-fund"])
            if not bundle():
                log.warning("The HUD could not be built (see desktop-services.log)")
                shutil.rmtree(target, ignore_errors=True)
                return have is not None
        tmp = CURRENT.with_suffix(".tmp")
        tmp.write_text(want, encoding="utf-8")
        os.replace(tmp, CURRENT)
        for old in BUILDS.iterdir():
            if old.is_dir() and old.name != want:
                shutil.rmtree(old, ignore_errors=True)
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("HUD build failed: %s", type(exc).__name__)
        return current() is not None


def dev_command(port: int) -> list[str]:
    """Vite's development server for the HUD: live reload while editing it."""
    vite = FRONTEND / "node_modules" / "vite" / "bin" / "vite.js"
    node = shutil.which("node") or "node"
    return [node, str(vite), "--host", "127.0.0.1", "--port", str(port), "--strictPort"]


def dev_env(api_port: int) -> dict[str, str]:
    # No absolute API address in the page: its requests go through Vite's proxy.
    return {"VITE_API_URL": "", "ULTRON_API": f"http://127.0.0.1:{api_port}"}


# -- serving (Ultron's server) ------------------------------------------------------


def make_app(api: Any) -> Any:
    """ASGI app of the HUD's port: the built page, and Ultron's API for everything else.

    The page does not go through the API's security headers: they are made for the API
    and forbid the camera and the frames that Vision mode and the humanoid look need.
    """
    from starlette.responses import FileResponse, PlainTextResponse

    async def hud(scope: dict, receive: Any, send: Any) -> None:
        path = scope.get("path", "/")
        if path.startswith(_API):
            await api(scope, receive, send)
            return
        if scope["type"] != "http":
            await receive()  # the connect message
            await send({"type": "websocket.close", "code": 1008})
            return
        root = current()
        if root is None:
            response: Any = PlainTextResponse("The HUD is not built", status_code=503)
        elif scope["method"] not in ("GET", "HEAD"):
            response = PlainTextResponse("Method not allowed", status_code=405)
        else:
            root = root.resolve()
            file = (root / path.lstrip("/")).resolve()
            if not file.is_relative_to(root) or not file.is_file():
                file = root / "index.html"  # /ultron and the other pages of the app
            hashed = file.parent == root / "assets"  # the name changes with the content
            response = FileResponse(
                file,
                media_type=_TYPES.get(file.suffix.lower()),
                headers={
                    "Cache-Control": "max-age=31536000, immutable"
                    if hashed
                    else "no-cache, no-store, must-revalidate",
                    "X-Content-Type-Options": "nosniff",
                },
            )
        await response(scope, receive, send)

    return hud


_SERVING: dict[int, Any] = {}  # port -> task


async def serve(api: Any, port: int) -> None:
    """Open the HUD's port next to the API, in this process. OSError if it is taken."""
    import asyncio

    import uvicorn

    if port in _SERVING and not _SERVING[port].done():
        return

    class Server(uvicorn.Server):
        def capture_signals(self) -> Any:  # Ctrl+C belongs to the main server
            return contextlib.nullcontext()

    def listener(family: int, host: str) -> socket.socket:
        sock = socket.socket(family)
        try:
            if os.name == "posix":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
        except OSError:
            sock.close()
            raise
        return sock

    socks = [listener(socket.AF_INET, "127.0.0.1")]
    # Windows tries "localhost" as IPv6 first and takes up to 2 s to give up on it.
    with contextlib.suppress(OSError):
        socks.append(listener(socket.AF_INET6, "::1"))
    server = Server(
        uvicorn.Config(
            make_app(api), lifespan="off", log_level="warning", access_log=False
        )
    )
    _SERVING[port] = asyncio.create_task(server.serve(sockets=socks))
