"""Give Windows back the memory this process isn't using right now.

Loading leaves a lot behind: import tables, freed model buffers, buffers used once. The
pages go to Windows' standby list, free for other programs; one that is needed again
comes back in microseconds.
"""

from __future__ import annotations

import ctypes
import gc
import logging
import sys
import threading

log = logging.getLogger("ultron.trim")


def release() -> bool:
    """True if Windows took the memory. Does nothing on other systems."""
    gc.collect()
    if sys.platform != "win32":
        return False
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = ctypes.c_void_p
        k32.SetProcessWorkingSetSize.argtypes = [
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_size_t,
        ]
        everything = ctypes.c_size_t(-1).value
        me = k32.GetCurrentProcess()
        return bool(k32.SetProcessWorkingSetSize(me, everything, everything))
    except Exception:
        log.debug("Couldn't release memory", exc_info=True)
        return False


def later(seconds: float) -> None:
    """Once, after the start-up work is over."""
    timer = threading.Timer(seconds, release)
    timer.daemon = True
    timer.start()
