"""The keys file, cloud-keys.env: one NAME=value a line. Values are never logged."""

from __future__ import annotations

import os
from pathlib import Path

from ultron.core.paths import get_config_dir


def path() -> Path:
    return get_config_dir() / "cloud-keys.env"


_seen: dict[Path, tuple[tuple[int, int], dict[str, str]]] = {}


def read(file: Path | None = None) -> dict[str, str]:
    """What the file says; empty values are left out, the last of two wins.
    It is read again only once it has changed."""
    file = file or path()
    try:
        stat = file.stat()
        mark = (stat.st_mtime_ns, stat.st_size)
        if file in _seen and _seen[file][0] == mark:
            return dict(_seen[file][1])
        text = file.read_text(encoding="utf-8-sig")
    except OSError:
        return {}
    out: dict[str, str] = {}
    for line in text.splitlines():
        name, sep, value = line.strip().partition("=")
        value = value.strip()
        if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if sep and value and not name.startswith("#"):
            out[name.strip()] = value
    _seen[file] = (mark, out)
    return dict(out)


def load() -> bool:
    """Put the file in this process's environment, for it and what it starts."""
    os.environ.update(read())
    return path().is_file()


def get(name: str) -> str:
    """A setting: the environment first, then the file (it may just have changed)."""
    return os.environ.get(name, "").strip() or read().get(name, "")
