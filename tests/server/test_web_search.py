"""Web search and news: real engines, each asked once, nothing sent anywhere here."""

from __future__ import annotations

import sys
import threading
import types

import httpx
import pytest

from ultron import net
from ultron.server import assistant_tools
from ultron.server import ultron_brain as brain

RSS = """<?xml version="1.0" encoding="UTF-8"?><rss><channel>
<item><title>Tregua di Natale - ANSA</title><link>https://news.google.com/a</link>
<pubDate>Thu, 24 Dec 2026 00:04:00 GMT</pubDate><source url="x">ANSA</source></item>
<item><title>Seconda - Sky TG24</title><link>https://news.google.com/b</link>
<pubDate>Wed, 23 Dec 2026 18:10:04 GMT</pubDate><source url="x">Sky TG24</source></item>
</channel></rss>"""


@pytest.fixture
def engines(monkeypatch):
    """ddgs with canned answers: engine -> what each request to it gives."""
    asked, answers, lock = [], {}, threading.Lock()

    class DDGS:
        def text(self, query, *, max_results, backend, region):
            with lock:
                asked.append((backend, region))
                left = answers.get(backend, [])
                found = left.pop(0) if left else None
            if not found:
                raise RuntimeError("No results found.")
            return found

    monkeypatch.setitem(sys.modules, "ddgs", types.SimpleNamespace(DDGS=DDGS))
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    return asked, answers


@pytest.fixture
def feed(monkeypatch):
    """Google News as a canned page. Returns the addresses that were read."""
    seen, page = [], {"text": RSS}

    def get(url, **kw):
        seen.append(url)
        return httpx.Response(200, text=page["text"], request=httpx.Request("GET", url))

    monkeypatch.setattr(net, "web", types.SimpleNamespace(get=get), raising=False)
    return seen, page


def test_every_engine_exists_in_the_installed_library():
    """ddgs turns a name it doesn't know into "all of them": too many requests."""
    from ddgs.engines import ENGINES

    assert set(brain._SEARCH_ENGINES) <= set(ENGINES["text"])


def test_each_engine_is_asked_once_and_in_italian(engines):
    asked, answers = engines
    answers["yahoo"] = [[{"title": "Uno", "href": "https://a.it", "body": "testo"}]]
    assert brain.web_search("carbonara") == [
        {"title": "Uno", "link": "https://a.it", "snippet": "testo"}
    ]
    assert len(asked) == len(set(asked)) and {r for _, r in asked} == {"it-it"}


def test_when_all_fail_they_are_asked_once_more(engines):
    asked, answers = engines
    answers["yahoo"] = [None, [{"title": "Uno", "href": "https://a.it", "body": ""}]]
    assert brain.web_search("carbonara")[0]["title"] == "Uno"
    assert len(asked) <= 2 * len(brain._SEARCH_ENGINES)


def test_half_a_link_is_not_passed_on(engines):
    _, answers = engines
    answers["brave"] = [[{"title": "Uno", "href": "/go/v1/Aa", "body": "testo"}]]
    assert brain.web_search("carbonara") == [{"title": "Uno", "snippet": "testo"}]


@pytest.mark.parametrize(
    ("query", "address"),
    [
        ("Che notizie ci sono oggi in Italia?", "/rss?"),
        ("notizie oggi Italia", "/rss?"),
        ("ultime notizie", "/rss?"),
        ("che notizie ci sono sulla Juventus", "/rss/search?q=Juventus&"),
    ],
)
def test_news_comes_from_the_newspapers(engines, feed, query, address):
    seen, _ = feed
    found = brain.web_search(query)
    assert [f["title"] for f in found] == ["Tregua di Natale", "Seconda"]
    assert found[0]["source"] == "ANSA" and "24 Dec 2026" in found[0]["date"]
    assert address in seen[0] and engines[0] == []


def test_without_the_newspapers_the_web_is_searched(engines, feed):
    feed[1]["text"] = "<html>not a feed"
    engines[1]["yahoo"] = [[{"title": "Uno", "href": "https://a.it", "body": ""}]]
    assert brain.web_search("notizie sulla Juventus")[0]["title"] == "Uno"


def test_the_morning_brief_reads_the_same_news(monkeypatch, feed):
    monkeypatch.setattr(brain, "check_email", lambda n: [])
    monkeypatch.setattr(assistant_tools, "calendar_events", lambda day: [])
    monkeypatch.setattr(brain, "get_weather", lambda city: {})
    news = assistant_tools._brief("Roma")["news"]
    assert [n["title"] for n in news] == ["Tregua di Natale", "Seconda"]
