"""Which programs use this PC's memory: ``python -m ultron.ram``, or just ask Ultron.

The numbers are each program's own memory (what Task Manager shows), so shared pieces
of Windows are not counted once per process.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Iterable
from typing import Any, NamedTuple

import psutil

GB = 2**30
_ULTRON = ("ultron.ultron_desktop", "ultron.cli", "ultron.startup_check", "hud-profile")
_CAN_BE_ULTRON = ("python", "msedge", "uv")

# Program (without .exe) -> its name for people.
_NAMES = {
    "msedge": "Microsoft Edge",
    "msedgewebview2": "Edge WebView (dentro altre app)",
    "chrome": "Google Chrome",
    "explorer": "Esplora file e desktop",
    "ollama": "Ollama (modelli locali)",
    "ollama_llama_server": "Ollama (modelli locali)",
    "ollama app": "Ollama (modelli locali)",
    "llama-server": "Ollama (modelli locali)",
    "msmpeng": "Antivirus di Windows",
    "memcompression": "Memoria compressa di Windows",
    "memory compression": "Memoria compressa di Windows",
    "vmmemwsl": "WSL (Linux in Windows)",
    "vmmem": "Macchina virtuale",
    "code": "Visual Studio Code",
    "searchhost": "Ricerca di Windows",
    "svchost": "Servizi di Windows",
    "dwm": "Finestre di Windows",
    "phoneexperiencehost": "Collegamento al telefono",
    "discord": "Discord",
    "steam": "Steam",
    "steamwebhelper": "Steam",
}


class App(NamedTuple):
    name: str
    bytes: int
    processes: int


def _own(p: Any) -> int:
    """The process's own memory; the whole working set when Windows won't tell more."""
    try:
        return p.memory_full_info().uss
    except (psutil.Error, OSError, AttributeError):
        try:
            return p.memory_info().rss
        except (psutil.Error, OSError):
            return 0


def _ours(running: list[Any]) -> set[int]:
    """Ultron's processes and all they started. Windows is slow to say how a program
    was started and by whom: only the few that can be Ultron are asked."""
    ours: set[int] = set()
    for p in running:
        try:
            if p.pid in ours or not p.name().lower().startswith(_CAN_BE_ULTRON):
                continue
            line = " ".join(p.cmdline())
            if any(mark in line for mark in _ULTRON):
                ours |= {p.pid, *(c.pid for c in p.children(recursive=True))}
        except (psutil.Error, OSError):  # it ended, or Windows won't tell
            continue
    return ours


def apps(
    procs: Callable[[], Iterable[Any]] = psutil.process_iter,
) -> list[App]:
    """Every program with its processes together, the heaviest first. What Ultron
    started (the WhatsApp bridge, its window) counts as Ultron."""
    running = list(procs())
    ours = _ours(running)
    total: dict[str, list[int]] = {}
    for p in running:
        try:
            name = (p.name() or "?").removesuffix(".exe").removesuffix(".EXE")
        except (psutil.Error, OSError):
            continue
        if p.pid in ours:
            name = "Ultron"
        else:
            name = _NAMES.get(name.lower(), name)
        slot = total.setdefault(name, [0, 0])
        slot[0] += _own(p)
        slot[1] += 1
    return sorted((App(n, *v) for n, v in total.items()), key=lambda a: -a.bytes)


def size(n: int) -> str:
    return f"{n / GB:.1f} GB".replace(".", ",") if n >= GB else f"{n / 2**20:.0f} MB"


_ADVICE = {
    "Ollama (modelli locali)": (
        "Ollama non serve a Ultron se hai una chiave cloud: chiudilo dall'icona vicino "
        "all'orologio e disattivane l'avvio automatico."
    ),
    "Microsoft Edge": (
        "Edge resta aperto anche a finestre chiuse: in Impostazioni, Sistema e "
        "prestazioni, disattiva «Avvio rapido» e «Continua a eseguire le app in "
        "background»."
    ),
    "Google Chrome": (
        "Chrome resta aperto anche a finestre chiuse: in Impostazioni, Sistema, "
        "disattiva «Continua a eseguire applicazioni in background»."
    ),
    "WSL (Linux in Windows)": "WSL: scrivi «wsl --shutdown» in un terminale.",
}


def spoken(found: list[App] | None = None) -> str:
    """One or two sentences to say aloud."""
    found = apps() if found is None else found
    mem = psutil.virtual_memory()
    top = [a for a in found if a.name != "Ultron"][:4]
    mine = next((a.bytes for a in found if a.name == "Ultron"), 0)
    names = ", ".join(f"{a.name}, {size(a.bytes)}" for a in top)
    return (
        f"Sono in uso {size(mem.total - mem.available)} su {size(mem.total)}. "
        f"I programmi più pesanti sono: {names}. "
        f"Io uso {size(mine)}."
    )


def advice(found: list[App]) -> list[str]:
    """What to do about the programs that can use less."""
    big = {a.name for a in found if a.bytes > 200 * 2**20}
    return [text for name, text in _ADVICE.items() if name in big]


def table() -> dict[str, Any]:
    """The same report for the Ultron window: sizes in bytes."""
    found = apps()
    mem = psutil.virtual_memory()
    shown = [a for i, a in enumerate(found) if i < 12 or a.name == "Ultron"]
    return {
        "used": mem.total - mem.available,
        "total": mem.total,
        "apps": [a._asdict() for a in shown],
        "advice": advice(found),
    }


def report(found: list[App] | None = None, top: int = 15) -> str:
    """The whole table, to read on screen."""
    found = apps() if found is None else found
    mem = psutil.virtual_memory()
    lines = [
        f"RAM in uso: {size(mem.total - mem.available)} su {size(mem.total)}",
        "",
        *(
            f"{size(a.bytes):>8}  {a.name}"
            + (f"  ({a.processes} processi)" if a.processes > 1 else "")
            for a in found[:top]
        ),
    ]
    mine = next((a for a in found if a.name == "Ultron"), None)
    if mine and mine not in found[:top]:
        lines.append(f"{size(mine.bytes):>8}  Ultron")
    if tips := advice(found):
        lines += ["", "Per liberarne:", *(f"- {text}" for text in tips)]
    return "\n".join(lines)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):  # the Windows console may not be UTF-8
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print(report())


if __name__ == "__main__":
    main()
