"""Pages keep hidden copies of a field or a button (the phone menu): Ultron waited 30 s
for the first one instead of using the one on the screen."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from ultron.server import browser_control


class _Found:
    """Some elements of a page, as Playwright gives them."""

    def __init__(self, *items):
        self.items = items

    def filter(self, *, visible):
        return _Found(*(i for i in self.items if i.visible == visible))

    def and_(self, other):
        return _Found(*(i for i in self.items if i.writable))

    def count(self):
        return len(self.items)

    @property
    def first(self):
        return self.items[0]


def _element(visible, done, writable=True):
    return SimpleNamespace(
        visible=visible,
        writable=writable,
        get_attribute=lambda name: "search",
        fill=lambda text, timeout: done.append((visible, text)),
    )


@pytest.fixture
def page(monkeypatch):
    """A page whose every search gives what `found` holds."""
    found = {"it": _Found()}
    page = SimpleNamespace(
        **{
            name: lambda *a, **k: found["it"]
            for name in (
                "get_by_label",
                "get_by_placeholder",
                "get_by_role",
                "get_by_text",
                "locator",
            )
        }
    )
    worker = SimpleNamespace(_page=lambda: page)
    monkeypatch.setattr(
        browser_control, "_w", lambda: SimpleNamespace(call=lambda fn: fn(worker))
    )
    return page, found


def test_the_field_on_the_screen_is_filled(page):
    done = []
    frame = _element(True, [], writable=False)  # the search box's frame, same label
    page[1]["it"] = _Found(_element(False, done), frame, _element(True, done))
    out = browser_control.run("browser_type", {"field": "Cerca", "text": "Verona"}, "")
    assert (out, done) == ("Typed into Cerca.", [(True, "Verona")])


def test_only_hidden_ones_are_no_field(page):
    page[1]["it"] = _Found(_element(False, []))
    out = browser_control.run("browser_type", {"field": "Cerca", "text": "Verona"}, "")
    assert out.startswith("I couldn't find a field called Cerca")


def test_the_button_on_the_screen_is_clicked(page):
    hidden, shown = _element(False, []), _element(True, [])
    page[1]["it"] = _Found(hidden, shown)
    assert browser_control._locate(page[0], "Storia") is shown
