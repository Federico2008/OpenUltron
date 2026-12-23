"""Which programs use the memory, and giving it back."""

from __future__ import annotations

from types import SimpleNamespace as NS

import psutil
import pytest

from ultron import ram, trim

GB, MB = 2**30, 2**20


class Proc:
    def __init__(self, pid, name, own, cmd=(), parent=0, denied=False):
        self.pid, self._name, self._own = pid, name, own
        self._cmd, self._parent, self._denied = list(cmd), parent, denied

    def name(self):
        return self._name

    def children(self, recursive):
        first = [p for p in PROCS if p._parent == self.pid]
        return first + [c for p in first for c in p.children(recursive)]

    def cmdline(self):
        assert self._name != "Gioco.exe"  # slow to ask, and it cannot be Ultron
        if self._denied:
            raise psutil.AccessDenied(self.pid)
        return self._cmd

    def memory_full_info(self):
        if self._denied:
            raise psutil.AccessDenied(self.pid)
        return NS(uss=self._own)

    def memory_info(self):
        return NS(rss=self._own + 5 * MB)


PROCS = [
    Proc(1, "System", 0),
    Proc(10, "pythonw.exe", 20 * MB, ["pythonw", "-m", "ultron.ultron_desktop"], 1),
    Proc(11, "python.exe", 60 * MB, ["python", "-m", "ultron.cli", "serve"], 10),
    Proc(12, "node.exe", 90 * MB, ["node", "bridge.js"], 11),  # started by the server
    Proc(20, "msedge.exe", 300 * MB, ["msedge"], 1),
    Proc(21, "msedge.exe", 200 * MB, ["msedge", "--type=renderer"], 20),
    Proc(30, "ollama.exe", 100 * MB, [], 1),
    Proc(31, "llama-server.exe", 2700 * MB, [], 30),
    Proc(40, "MsMpEng.exe", 195 * MB, denied=True),
    Proc(50, "Gioco.exe", 4 * GB, [], 1),
]


@pytest.fixture
def pc(monkeypatch):
    memory = NS(total=16 * GB, available=4 * GB)
    monkeypatch.setattr(ram.psutil, "virtual_memory", lambda: memory)
    return ram.apps(lambda: PROCS)


def test_programs_are_grouped_and_what_ultron_starts_is_ultron(pc):
    found = {a.name: (a.bytes, a.processes) for a in pc}
    assert found["Ultron"] == (170 * MB, 3)
    assert found["Microsoft Edge"] == (500 * MB, 2)
    assert found["Ollama (modelli locali)"] == (2800 * MB, 2)
    assert found["Antivirus di Windows"] == (200 * MB, 1)  # the whole working set
    assert pc[0].name == "Gioco"


def test_spoken(pc):
    text = ram.spoken(pc)
    assert text.startswith("Sono in uso 12,0 GB su 16,0 GB.")
    assert "Gioco, 4,0 GB, Ollama (modelli locali), 2,7 GB" in text
    assert text.endswith("Io uso 170 MB.")


def test_report_has_ultron_even_out_of_the_top_and_only_useful_advice(pc):
    text = ram.report(pc, top=2)
    assert "170 MB  Ultron" in text and "(2 processi)" in text
    assert "Ollama non serve a Ultron" in text and "Avvio rapido" in text
    assert "wsl" not in text and "Chrome" not in text


def test_a_process_that_ends_meanwhile_is_skipped():
    class Gone(Proc):
        def name(self):
            raise psutil.NoSuchProcess(self.pid)

        ppid = name

    assert ram.apps(lambda: [Gone(5, "", 1), Proc(6, "a.exe", MB)]) == [("a", MB, 1)]


def test_it_runs_here():
    assert "Ultron" not in ram.spoken().split("Io uso")[0]
    assert ram.apps()


def test_release_never_fails(monkeypatch):
    assert trim.release() in (True, False)
    calls = []
    k32 = NS(
        GetCurrentProcess=lambda: 7,
        SetProcessWorkingSetSize=lambda *a: calls.append(a) or 1,
    )

    class Fn:
        def __init__(self, fn):
            self.fn = fn

        def __call__(self, *a):
            return self.fn(*a)

    k32 = NS(**{k: Fn(v) for k, v in vars(k32).items()})
    monkeypatch.setattr(trim.sys, "platform", "win32")
    monkeypatch.setattr(trim.ctypes, "WinDLL", lambda *a, **k: k32, raising=False)
    assert trim.release() is True
    assert calls[0][0] == 7 and calls[0][1] == calls[0][2] > 2**60  # (SIZE_T)-1
    monkeypatch.setattr(trim.ctypes, "WinDLL", lambda *a, **k: 1 / 0, raising=False)
    assert trim.release() is False


def test_table_for_the_window_keeps_ultron_even_when_small(monkeypatch, pc):
    many = [ram.App(f"app{i}", (30 - i) * GB, 1) for i in range(20)] + [
        ram.App("Ultron", MB, 3)
    ]
    monkeypatch.setattr(ram, "apps", lambda: many)
    table = ram.table()
    assert (table["used"], table["total"]) == (12 * GB, 16 * GB)
    assert len(table["apps"]) == 13
    assert table["apps"][-1] == {"name": "Ultron", "bytes": MB, "processes": 3}


def test_the_window_asks_the_graphics_card_only_now_and_then(monkeypatch):
    pytest.importorskip("fastapi")
    from ultron.server import ultron_brain as brain

    runs = []

    def smi(cmd, **_kw):
        runs.append(cmd)
        return NS(stdout="NVIDIA GeForce RTX 3060, 7, 1024, 12288\n")

    monkeypatch.setattr("shutil.which", lambda _name: "nvidia-smi")
    monkeypatch.setattr("subprocess.run", smi)
    monkeypatch.setattr(brain, "_GPU", {"at": 0.0, "value": None})
    card = {"name": "RTX 3060", "util": 7.0, "vram_used": 1.0, "vram_total": 12.0}
    assert brain._gpu() == card and brain._gpu() == card
    assert len(runs) == 1
