"""HTTP security headers on every answer of the API."""

from __future__ import annotations

from typing import Any

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(self), geolocation=()",
    # media-src blob: lets the UI play synthesized speech, which arrives as a blob URL.
    "Content-Security-Policy": (
        "default-src 'self' 'unsafe-inline' 'unsafe-eval'; media-src 'self' blob:"
    ),
}
_RAW = [(k.lower().encode(), v.encode()) for k, v in SECURITY_HEADERS.items()]


def security_headers(app: Any) -> Any:
    """ASGI middleware. Plain ASGI, so a streamed answer goes out word by word with
    nothing buffering it in between."""

    async def wrapped(scope: dict, receive: Any, send: Any) -> None:
        async def send_with_headers(message: dict) -> None:
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []), *_RAW]}
            await send(message)

        await app(scope, receive, send_with_headers)

    return wrapped


__all__ = ["SECURITY_HEADERS", "security_headers"]
