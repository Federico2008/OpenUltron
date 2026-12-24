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
    monkeypatch.setattr(d, "_plain_box", lambda: 0)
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
    edge = NS(NativeWindowHandle=1, Name="Edge", ClassName="Chrome_WidgetWin_1")
    monkeypatch.setattr(d, "_window", lambda app: edge)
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


# -- what a real Windows PC showed -------------------------------------------------


def test_notepad_gets_the_text_itself_not_the_keys(sent, monkeypatch):
    """Windows 11's Notepad reads its keys late: "così" sent as keys became "ooooo"."""
    monkeypatch.setattr(d, "_plain_box", lambda: 77)
    got = []

    def send(hwnd, message, undo, text, *_wait):
        got.append((hwnd, message, undo, text.value))
        return 1

    d._user32.SendMessageTimeoutW = send
    d.type_text("Perché così: € 😀\nseconda riga")
    assert "".join(text for *_, text in got) == "Perché così: € 😀\r\nseconda riga"
    assert {g[:3] for g in got} == {(77, 0xC2, 1)}  # EM_REPLACESEL, can be undone
    assert sent == []  # no key at all, so nothing can overtake


@pytest.mark.parametrize(
    ("kind", "style", "plain"),
    [
        ("RichEditD2DPT", 0x50000104, True),  # Notepad
        ("Edit", 0x50000004, True),
        ("WindowsForms10.EDIT.app.0.1", 0x50000004, True),
        ("Edit", 0x50000000, False),  # one line: Enter means something else there
        (
            "Edit",
            0x50000804,
            False,
        ),  # read only: this way would write in it all the same
        ("Chrome_RenderWidgetHostHWND", 0x50000004, False),
    ],
)
def test_which_boxes_take_the_text_itself(monkeypatch, kind, style, plain):
    def focused(_thread, info):
        info._obj.focus = 77
        return 1

    fake = NS(
        GetForegroundWindow=lambda: 5,
        GetWindowThreadProcessId=lambda h, p: 1,
        GetGUIThreadInfo=focused,
        GetClassNameW=lambda h, buf, n: setattr(buf, "value", kind),
        GetWindowLongW=lambda h, n: style,
    )
    monkeypatch.setattr(d, "_user32", fake)
    assert d._plain_box() == (77 if plain else 0)


def test_a_click_that_changes_only_a_text_counts(monkeypatch):
    """Calculator: the buttons stay the same, the display goes from 0 to 7."""
    display = iter(["Lo schermo è 0", "Lo schermo è 7"])

    def read(win, fresh=False):
        d._SAID[9] = [next(display)]
        return [d._El("Sette", "Button", 5, 5, False)]

    calc = NS(ClassName="ApplicationFrameWindow", NativeWindowHandle=9, Name="Calc")
    monkeypatch.setitem(d._SAID, 9, [])
    monkeypatch.setattr(d, "_window", lambda app: calc)
    monkeypatch.setattr(d, "_snapshot", read)
    monkeypatch.setattr(d, "focus", lambda h: True)
    monkeypatch.setattr(d, "click_at", lambda *a, **k: None)
    monkeypatch.setattr(d, "_dialogs", lambda w: set())
    said = d.execute("click", {"name": "Sette", "at": [5, 5]})
    assert "; the page changed" in said


@pytest.fixture
def desktop(monkeypatch):
    """Windows on the screen: (handle, title, program, hidden by Windows)."""
    windows = [
        (1, "Esperienza input di Windows", "TextInputHost.exe", True),
        (2, "Calcolatrice", "ApplicationFrameHost.exe", False),
        (3, "Impostazioni", "ApplicationFrameHost.exe", False),
        (4, "Senza titolo - Blocco note", "Notepad.exe", False),
    ]
    windows.insert(1, (6, "tk", "pythonw.exe", False))  # Ultron's orb
    title = {h: t for h, t, _, _ in windows}

    def owner(hwnd, pid):
        if pid is not None:
            pid._obj.value = hwnd
        return hwnd

    fake = NS(
        EnumWindows=lambda each, _: all(each(h, 0) for h in title),
        IsWindow=lambda h: h in title,
        IsWindowVisible=lambda h: True,
        IsIconic=lambda h: False,
        GetForegroundWindow=lambda: 99,
        GetWindowTextLengthW=lambda h: len(title.get(h, "Ultron")),
        GetWindowTextW=lambda h, buf, n: setattr(buf, "value", title.get(h, "Ultron")),
        GetWindowThreadProcessId=owner,
        GetWindowLongW=lambda h, n: 0,
    )
    monkeypatch.setattr(d, "_user32", fake)
    monkeypatch.setattr(d, "_cloaked", lambda h: h == 1)
    monkeypatch.setattr(d, "_automated", lambda pid: False)
    names = {h: p for h, _, p, _ in windows}
    monkeypatch.setattr(d.psutil, "Process", lambda pid: NS(name=lambda: names[pid]))
    monkeypatch.setattr(d, "_HWNDS", {})


@pytest.mark.parametrize(
    ("said", "hwnd"),
    [
        ("calculator", 2),
        ("Calcolatrice", 2),
        ("Settings", 3),
        ("impostazioni", 3),
        ("blocco note", 4),
        ("paint", None),
    ],
)
def test_an_open_app_is_found_in_both_languages(desktop, said, hwnd):
    """ "Apri la calcolatrice" started a second one: Ultron looked for "calculator"."""
    assert d.app_window(said) == hwnd


def test_the_window_behind_ultron_is_one_that_can_be_seen(desktop):
    assert d._front() == 2


# -- what Ultron opens comes in front ----------------------------------------------


@pytest.fixture
def screen(monkeypatch):
    """The windows over time: each look at the screen shows the next step."""
    state = NS(steps=[], front=[10], focused=[])

    def shown():
        return state.steps.pop(0) if len(state.steps) > 1 else state.steps[0]

    monkeypatch.setattr(d, "shown", shown)
    monkeypatch.setattr(d, "_program_of", lambda h: {20: "chrome"}.get(h, "other"))
    fake = NS(
        GetForegroundWindow=lambda: (
            state.front.pop(0) if len(state.front) > 1 else state.front[0]
        )
    )
    monkeypatch.setattr(d, "_user32", fake)
    monkeypatch.setattr(d, "focus", state.focused.append)
    monkeypatch.setattr(d.time, "sleep", lambda s: None)
    return state


BEFORE = {10: "Impostazioni", 20: "Posta - Google Chrome", 30: "◐ Claude Code"}


def test_an_app_that_opens_behind_is_brought_forward(screen):
    """Windows left Calculator and Paint behind the window in use, 3 times out of 5."""
    screen.steps = [BEFORE, {**BEFORE, 30: "◑ Claude Code"}, {**BEFORE, 40: "Paint"}]
    d.bring_new(BEFORE)
    assert screen.focused == [40]


def test_a_site_opened_in_a_browser_behind_is_brought_forward(screen):
    screen.steps = [BEFORE, {**BEFORE, 20: "Wikipedia - Google Chrome"}]
    d.bring_new(BEFORE, tab=True)
    assert screen.focused == [20]


def test_a_file_in_a_window_that_was_there_is_brought_forward(screen):
    """Notepad opens a file as one more tab: only its title changes."""
    before = {**BEFORE, 50: "appunti.txt - Blocco note"}
    screen.steps = [before, {**before, 30: "◑ Claude", 50: "Nota.txt - Blocco note"}]
    d.bring_new(before, name="nota")
    assert screen.focused == [50]


def test_a_file_that_was_open_already_is_brought_forward(screen):
    before = {**BEFORE, 50: "Nota.txt - Blocco note"}
    screen.steps = [before]
    d.bring_new(before, name="nota")
    assert screen.focused == [50]


def test_a_browser_that_only_changes_its_title_is_not_the_app(screen):
    screen.steps = [{**BEFORE, 20: "Un'altra canzone - Google Chrome"}]
    d.bring_new(BEFORE, seconds=0.05)
    assert screen.focused == []


def test_nothing_is_taken_from_who_went_elsewhere(screen):
    """The app came by itself, or the user clicked another window: leave it so."""
    screen.front = [10, 30]
    screen.steps = [BEFORE, {**BEFORE, 40: "Paint"}]
    d.bring_new(BEFORE)
    assert screen.focused == []
