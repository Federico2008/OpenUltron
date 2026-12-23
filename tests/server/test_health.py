""" "Controllo del sistema" and "cosa occupa la RAM?"."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from ultron import ram  # noqa: E402
from ultron.server import health, ultron_brain  # noqa: E402

STATS = {"cpu": 20.0, "ram_used": 12.0, "ram_total": 16.0, "gpu": None, "reply_ms": 0}


@pytest.fixture
def stats(monkeypatch):
    now = dict(STATS)
    monkeypatch.setattr(ultron_brain, "machine_stats", lambda sample=None: now)
    monkeypatch.setattr(health.psutil, "sensors_battery", lambda: None)
    monkeypatch.setattr(health, "LAST", {})
    monkeypatch.setenv("NVIDIA_API_KEY", "k")
    return now


def test_names_the_weakest_part(stats):
    said = health.run("system_check", {}, "")
    assert "Il punto debole è memoria: 12.0 GB usati su 16.0." in said
    parts = {i["name"]: i["score"] for i in health.LAST["items"]}
    assert parts["Processore"] == 80 and parts["Memoria"] == 25
    assert parts["Cervello"] == 100 and "Velocità" not in parts


def test_all_well(stats, monkeypatch):
    stats.update(ram_used=4.0, reply_ms=1200)
    disk = type("D", (), {"percent": 10.0, "free": 300 * 2**30})
    monkeypatch.setattr(health.psutil, "disk_usage", lambda p: disk)
    assert health.check().endswith("Va tutto bene.")


def test_no_key_is_the_weak_spot(stats, monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY")
    monkeypatch.setenv("ULTRON_LOCAL", "off")
    assert "nessuna chiave cloud" in health.check()


def test_ram_report(monkeypatch):
    monkeypatch.setattr(ram, "spoken", lambda: "Sono in uso 12 GB.")
    assert health.run("ram_report", {}, "") == "Sono in uso 12 GB."


def test_the_brain_offers_both():
    names = {t["function"]["name"] for t in ultron_brain._tools()}
    assert {"system_check", "ram_report"} <= names
