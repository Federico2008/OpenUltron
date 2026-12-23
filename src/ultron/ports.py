"""Which ports of this PC have a program listening.

Windows is asked for its list: knocking on a closed port takes it up to a second to
say no, and Ultron looks at ten of them.
"""

from __future__ import annotations

import contextlib
import socket
import time

FRESH = 0.05  # seconds the last list is good for: ten questions, one look

_seen: tuple[float, frozenset[int] | None] = (float("-inf"), None)


def listening() -> frozenset[int] | None:
    """The ports in use by a server, None when the system does not tell."""
    import psutil

    try:
        return frozenset(
            c.laddr.port
            for c in psutil.net_connections("tcp")
            if c.status == "LISTEN" and c.laddr
        )
    except (psutil.Error, OSError):
        return None


def is_open(port: int) -> bool:
    global _seen
    if time.monotonic() - _seen[0] > FRESH:
        _seen = (time.monotonic(), listening())
    if _seen[1] is not None:
        return port in _seen[1]
    # "localhost" tries both ::1 and 127.0.0.1, so this sees a server on either.
    with contextlib.suppress(OSError):
        socket.create_connection(("localhost", port), 0.5).close()
        return True
    return False
