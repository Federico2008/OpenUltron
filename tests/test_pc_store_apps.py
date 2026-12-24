"""Apps of the Microsoft Store (WhatsApp, Foto...) have no shortcut in the Start Menu
folders: Ultron said they were not on the PC."""

from __future__ import annotations

import pytest

from ultron import win
from ultron.server import pc_control

WHATSAPP = r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"


@pytest.fixture
def pc(monkeypatch):
    """A PC with one Store app. Returns (what was opened, the looks at the Store)."""
    opened, looks = [], []
    apps = {"WhatsApp": WHATSAPP}

    def store_apps():
        looks.append(1)
        return dict(apps)

    monkeypatch.setattr(pc_control, "_MAC", False)
    monkeypatch.setattr(pc_control, "_STORE", {"at": -1e9, "found": {}})
    monkeypatch.setattr(pc_control, "_find_shortcuts", dict)
    monkeypatch.setattr(pc_control, "_running", lambda app: None)
    monkeypatch.setattr(pc_control, "open_path", opened.append)
    monkeypatch.setattr(win, "store_apps", store_apps)
    return opened, looks, apps


def test_a_store_app_is_opened(pc):
    out = pc_control.run("open_app", {"name": "whatsapp"}, "apri whatsapp")
    assert (out, pc[0]) == ("Opened WhatsApp.", [WHATSAPP])


def test_a_store_app_needs_no_model(pc):
    assert pc_control.known_app("whatsapp") and not pc_control.known_app("zork")
    assert len(pc[1]) == 1  # the slow look (~0.7 s) is kept


def test_one_installed_just_now_is_found(pc):
    assert not pc_control.known_app("minecraft launcher")
    pc[2]["Minecraft Launcher"] = r"shell:AppsFolder\Microsoft.X!Minecraft"
    pc_control._STORE["at"] -= 60
    out = pc_control.run("open_app", {"name": "Minecraft"}, "apri minecraft")
    assert out == "Opened Minecraft Launcher."


def test_no_store_is_no_trouble(pc, monkeypatch):
    def broken():
        raise OSError("no shell here")

    monkeypatch.setattr(win, "store_apps", broken)
    out = pc_control.run("open_app", {"name": "zork"}, "apri zork")
    assert out.startswith("I couldn't find an app called zork")
