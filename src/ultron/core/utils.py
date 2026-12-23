"""Small cross-platform helpers."""

from __future__ import annotations

import os
import platform
import subprocess


def open_path(target: str) -> None:
    """Open a file, app or URL with the system's default handler.

    :func:`os.startfile` exists on Windows only. Elsewhere the desktop's
    ``open`` (macOS) or ``xdg-open`` (Linux) command does the same job. Raises
    :class:`OSError` or :class:`subprocess.CalledProcessError` when the system
    refuses, so callers never report something as opened that was not. No
    timeout: ``xdg-open`` may outstay the handler it started, and killing the
    wait would report a failure after the file was already opened.
    """
    system = platform.system()
    if system == "Windows":
        os.startfile(target)  # type: ignore[attr-defined]  # noqa: S606
        return
    subprocess.run(["xdg-open" if system != "Darwin" else "open", target], check=True)
