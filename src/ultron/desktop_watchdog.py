"""Runs the desktop app in a child process and starts it again if it crashes.

Its own small module: this process stays open as long as Ultron does, so it must not
import what the app needs (numpy, httpx, ...).
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import time

from ultron import trim
from ultron.core.paths import get_config_dir

log = logging.getLogger("ultron.desktop")


def setup_logging() -> None:
    home = get_config_dir()
    home.mkdir(exist_ok=True)
    logging.basicConfig(
        filename=home / "desktop.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def watchdog() -> None:
    """Run the app in a child process and start it again if it crashes.

    The audio and tray libraries are native code; a crash there (Windows heap
    corruption) can't be caught in Python. Quit from the tray exits with 0 and ends
    this too.
    """
    # numpy's OpenBLAS reserves memory for every core as soon as it is imported. Ultron
    # does no large matrix maths with it; the voice models have their own threads.
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    args = [a for a in sys.argv[1:] if a != "--child"]
    crashes: list[float] = []
    trim.release()  # from here on this process only waits
    while True:
        rc = subprocess.call(
            [sys.executable, "-m", "ultron.ultron_desktop", "--child", *args]
        )
        if rc == 0:
            return
        now = time.time()
        crashes = [t for t in crashes if now - t < 300] + [now]
        log.error("Ultron desktop exited with code %#x; restarting", rc & 0xFFFFFFFF)
        if len(crashes) > 5:  # crashing over and over: stop instead of looping forever
            log.error("Ultron desktop keeps crashing; giving up")
            return
        args = [a for a in args if a != "--open"]  # the window is the user's to open
        time.sleep(3 if len(crashes) > 1 else 0.3)  # the first may be a restart asked
