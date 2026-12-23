"""Only this PC may talk to Ultron: every request addressed from elsewhere is refused.

The server listens on 127.0.0.1, but a web page can still reach it by pointing a
name of its own at this PC (DNS rebinding), and a tunnel can relay requests to it.
"""

from __future__ import annotations

from typing import Any

LOCAL_HOSTS = {"127.0.0.1", "localhost", "[::1]"}


def host_of(header: str | None) -> str:
    """Host header without its port ("[::1]:8001" -> "[::1]")."""
    host = (header or "").lower()
    return host[: host.find("]") + 1] if host.startswith("[") else host.split(":")[0]


def is_local(headers: Any) -> bool:
    """Addressed to this PC and not relayed (a tunnel marks what it forwards).
    *headers*: any mapping with a lowercase ``get``."""
    return (
        host_of(headers.get("host")) in LOCAL_HOSTS
        and not headers.get("x-forwarded-for")
        and not headers.get("tailscale-user-login")
    )


def guard(app: Any) -> Any:
    """ASGI middleware for the whole server, whatever the route."""

    async def guarded(scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            raw = scope["headers"]
            if not is_local({k.decode("latin-1"): v.decode("latin-1") for k, v in raw}):
                from starlette.responses import JSONResponse

                refusal = JSONResponse({"detail": "Only from this PC"}, status_code=403)
                await refusal(scope, receive, send)
                return
        await app(scope, receive, send)

    return guarded
