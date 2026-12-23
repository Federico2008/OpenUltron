"""Clicks, keys and typing with the real Windows calls: Italian names of risky buttons,
and no more waiting than needed. Windows only (UI Automation)."""

import time
from types import SimpleNamespace as NS

import pytest

pytest.importorskip("uiautomation")

from ultron.server import desktop_control as d  # noqa: E402


@pytest.mark.parametrize(
    "name",
    [
        "Elimina", "Elimina definitivamente", "Invia", "Paga ora", "Acquista ora",
        "Completa l'ordine", "Procedi all'acquisto", "Pubblica", "Posta", "Svuota",
        "Installa", "Esci", "Consenti", "Accetta tutto", "Chiudi", "Chiudi scheda",
        "Delete", "Send", "Close",
    ],
)  # fmt: skip
def test_buttons_that_need_a_yes(name):
    assert d._RISKY.search(name)


@pytest.mark.parametrize(
    "name",
    [
        "Ordina", "Ordina per prezzo", "Posta in arrivo", "Cancella voce", "Apri",
        "Esci da schermo intero", "Commenti", "Chiudi menu", "Compratori", "Inviati",
        "Cerca", "Pagamenti accettati?", "Prossimo video", "Riproduci",
    ],
)  # fmt: skip
def test_buttons_that_do_not(name):
    assert not d._RISKY.search(name)


@pytest.mark.parametrize(
    "box", ["Cerca", "Barra di ricerca e degli indirizzi", "Filtra"]
)
def test_italian_search_boxes_are_free(box):
    assert d._SEARCH_BOX.search(box)


@pytest.mark.parametrize("button", ["Invia", "Rispondi", "Pubblica", "Posta"])
def test_enter_next_to_an_italian_send_button_asks(monkeypatch, button):
    import uiautomation as auto

    box = NS(ControlTypeName="EditControl", Name="Messaggio")
    monkeypatch.setattr(auto, "GetFocusedControl", lambda: box)
    els = [d._El(button, "Button", 5, 5, False)]
    monkeypatch.setattr(d, "_snapshot", lambda w: els)
    assert button in d._enter_sends(NS(ClassName="Chat", Name="Chat"))


@pytest.fixture
def sent(monkeypatch):
    """What reaches Windows: UTF-16 units of the typed text, and keys pressed."""
    out: list = []

    def send_input(n, keys, size):
        assert size == d.ctypes.sizeof(d._Input)
        down = [k.u.ki.wScan for k in keys[:n] if not k.u.ki.dwFlags & 2]
        assert n == len(down) * 2  # every key goes down and up
        out.append(b"".join(u.to_bytes(2, "little") for u in down).decode("utf-16-le"))

    monkeypatch.setattr(d, "_user32", NS(SendInput=send_input))
    monkeypatch.setattr(d, "press", lambda combo: out.append(f"<{combo}>"))
    return out


def test_typing_is_quick_and_exact(sent):
    text = "Perché sì! 😀 Città & co. " * 20  # 500 characters: 2.5 s, one by one
    start = time.monotonic()
    d.type_text(text)
    assert time.monotonic() - start < 1
    assert "".join(sent) == text


def test_line_breaks_are_keys(sent):
    d.type_text("uno\r\ndue\n\ntre", newline="shift+enter")
    assert sent == ["uno", "<shift+enter>", "due"] + ["<shift+enter>"] * 2 + ["tre"]


def test_focus_waits_only_until_the_window_is_in_front(monkeypatch):
    front = {"hwnd": 1}
    fake = NS(
        IsIconic=lambda h: False,
        GetForegroundWindow=lambda: front["hwnd"],
        GetWindowThreadProcessId=lambda h, p: 0,
        AttachThreadInput=lambda *a: None,
        BringWindowToTop=lambda h: None,
        SetForegroundWindow=lambda h: front.update(hwnd=h),
        SetFocus=lambda h: None,
        keybd_event=lambda *a: None,
    )
    monkeypatch.setattr(d, "_user32", fake)
    start = time.monotonic()
    assert d.focus(2)
    assert time.monotonic() - start < 0.1
    fake.SetForegroundWindow = lambda h: None  # Windows refuses
    assert not d.focus(3)


def test_a_click_that_works_is_reported_at_once(monkeypatch):
    pages = iter([[d._El("Mute", "Button", 5, 5, False)]] * 9)
    before = [d._El("Unmute", "Button", 5, 5, False)]
    monkeypatch.setattr(d, "_window", lambda app: NS(NativeWindowHandle=1, Name="Edge"))
    monkeypatch.setattr(
        d, "_snapshot", lambda w, fresh=False: next(pages) if fresh else before
    )
    monkeypatch.setattr(d, "focus", lambda h: True)
    monkeypatch.setattr(d, "click_at", lambda *a, **k: None)
    monkeypatch.setattr(d, "_dialogs", lambda w: set())
    start = time.monotonic()
    said = d.execute("click", {"name": "Unmute", "at": [5, 5]})
    assert "; the page changed" in said
    assert time.monotonic() - start < 0.4


def test_texts_come_from_the_same_read(monkeypatch):
    monkeypatch.setitem(d._SAID, 9, ["Il display è 42"])
    calc = NS(ClassName="ApplicationFrameWindow", NativeWindowHandle=9)
    assert d._texts(calc) == ["Il display è 42"]
    page = NS(ClassName="Chrome_WidgetWin_1", NativeWindowHandle=9)
    assert d._texts(page) == []
