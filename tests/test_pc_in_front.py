"""What Ultron opens is brought in front of the other windows, and never waited for."""

import threading
from types import SimpleNamespace

import pytest

from tests.desktop_fakes import fake_desktop_control
from ultron.server import assistant_tools, pc_control


@pytest.fixture
def followed(monkeypatch, real_in_front):
    """(what was opened, what bring_new was given), with a desktop that is a fake."""
    out, done = [], threading.Event()

    def bring_new(before, tab=False, name=""):
        out.append((before, tab))
        done.set()

    fake = SimpleNamespace(
        shown=lambda: {1: "Prima"}, bring_new=bring_new, app_window=lambda app: None
    )
    fake_desktop_control(monkeypatch, fake)
    monkeypatch.setattr(pc_control, "open_path", lambda t: out.append(t))
    monkeypatch.setattr(pc_control.webbrowser, "open", lambda u: out.append(u))
    monkeypatch.setattr(pc_control, "_switch_to_tab", lambda s: False)
    monkeypatch.setattr(pc_control, "_showing", lambda s: False)
    monkeypatch.setattr(pc_control, "_OPENED", {})
    return out, done


def test_an_app(followed):
    out, done = followed
    assert pc_control.run("open_app", {"name": "paint"}, "") == "Opened paint."
    assert done.wait(2) and out == ["mspaint", ({1: "Prima"}, False)]


def test_a_site(followed):
    out, done = followed
    pc_control.run("open_website", {"url_or_search": "example.com"}, "apri example.com")
    assert done.wait(2) and out == ["https://example.com", ({1: "Prima"}, True)]


def test_without_a_windows_desktop_it_just_opens(monkeypatch, real_in_front):
    fake_desktop_control(monkeypatch, None)
    out = []
    pc_control.in_front(out.append, "mspaint")
    assert out == ["mspaint"]


def test_a_file_of_the_user(monkeypatch, tmp_path):
    out = []
    monkeypatch.setattr(
        assistant_tools, "in_front", lambda opener, t, name: out.append((t, name))
    )
    file = tmp_path / "nota.txt"
    assert "nota.txt" in assistant_tools.execute("open_file", {"path": str(file)})
    assert out == [(str(file), "nota")]


@pytest.mark.parametrize(
    ("host", "said", "named"),
    [
        ("it.wikipedia.org", "apri Wikipedia", True),
        ("www.youtube.com", "apri you tube", True),
        ("mail.google.com", "apri google", True),
        ("www.bbc.co.uk", "vai sul sito della BBC", True),
        ("x.com", "apri x.com", True),
        # somebody else's site with a known name in front, or two letters found anywhere
        ("wikipedia.evil.com", "apri Wikipedia", False),
        ("it.evil.com", "apri il sito del meteo", False),
        ("x.com", "apri Netflix", False),
        ("evil.com", "", False),
    ],
)
def test_only_a_site_the_user_named_opens_without_asking(host, said, named):
    assert pc_control.named_by_user(host, said) is named
