"""How this PC and Ultron are doing: a score for each part, and who uses the memory."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import psutil

from ultron import ram
from ultron.server import llm

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "system_check",
            "description": (
                "Health check of the PC and of Ultron: scores CPU, memory, disk, GPU "
                "and brain, and names the weakest."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ram_report",
            "description": (
                "Which programs use the most memory (RAM) on this PC, and how much "
                "Ultron uses."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
]
NAMES = {"system_check", "ram_report"}

LAST: dict[str, Any] = {}  # the last check, for the HUD


def _gb(used: float, total: float) -> str:
    return f"{used} GB usati su {total}".replace(".", ",")  # read aloud in Italian


def check() -> str:
    """Score the PC and Ultron (0-100 each part) and say the weakest spot."""
    from ultron.server import ultron_brain

    st = ultron_brain.machine_stats(sample=0.2)
    items = [
        ("Processore", 100 - st["cpu"], f"occupato al {st['cpu']:.0f}%"),
        (
            "Memoria",
            100 - 100 * st["ram_used"] / st["ram_total"],
            _gb(st["ram_used"], st["ram_total"]),
        ),
    ]
    if gpu := st.get("gpu"):
        items += [
            ("Scheda video", 100 - gpu["util"], f"occupata al {gpu['util']:.0f}%"),
            (
                "Memoria video",
                100 - 100 * gpu["vram_used"] / gpu["vram_total"],
                _gb(gpu["vram_used"], gpu["vram_total"]),
            ),
        ]
    disk = psutil.disk_usage(Path.home().anchor)
    items.append(("Disco", 100 - disk.percent, f"{disk.free / 2**30:.0f} GB liberi"))
    if (bat := psutil.sensors_battery()) is not None:
        items.append(
            ("Batteria", bat.percent, "in carica" if bat.power_plugged else "")
        )
    first = llm.chosen()
    items.append(
        ("Cervello", 100, llm.PROVIDERS[first].label)
        if first and llm.targets()
        else ("Cervello", 100 if llm.local_on() else 0, "nessuna chiave cloud")
    )
    if ms := st["reply_ms"]:
        speed = max(0, min(100, 100 - (ms - 1500) / 100))
        took = f"{ms / 1000:.1f} s per risposta".replace(".", ",")
        items.append(("Velocità", speed, took))
    scored = [
        {"name": n, "score": round(max(0, min(100, v))), "detail": d}
        for n, v, d in items
    ]
    overall = round(sum(i["score"] for i in scored) / len(scored))
    LAST.update(score=overall, items=scored, at=time.time())
    weak = min(scored, key=lambda i: i["score"])
    return f"Controllo del sistema: {overall} su 100. " + (
        f"Il punto debole è {weak['name'].lower()}: {weak['detail']}."
        if weak["score"] < 60
        else "Va tutto bene."
    )


def run(name: str, args: dict[str, Any], said: str) -> str:
    return check() if name == "system_check" else ram.spoken()
