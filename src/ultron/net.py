"""One set of internet connections for the whole server.

Opening a connection costs a question 0.1-0.3 s, and every httpx client loads the
list of trusted certificates again (~20 ms and ~1.4 MB). So everything that asks the
internet asks here, and its connection stays open for the next question.
"""

from __future__ import annotations

import threading
from typing import Any

import httpx

_http: httpx.Client | None = None
_lock = threading.Lock()


def client() -> httpx.Client:
    global _http
    with _lock:
        if _http is None:
            _http = httpx.Client(
                # a stalled model hands over to the next one
                timeout=httpx.Timeout(60, connect=5, read=15),
                limits=httpx.Limits(max_keepalive_connections=6, keepalive_expiry=90),
            )
        return _http


class _Web:
    """`httpx` over the shared client, which is made at the first request."""

    def __getattr__(self, name: str) -> Any:
        return getattr(client(), name)


web = _Web()
