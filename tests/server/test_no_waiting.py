"""What the brain does at once instead of one thing after the other, and Italian
sentences that used to miss the quick ways (only the English ones were known)."""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace as NS

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ultron.server import (
    assistant_tools,
    browser_control,
    llm,
    pc_control,
    pilot_mode,
    sentinel_mode,
)
from ultron.server import ultron_brain as brain


@pytest.fixture(autouse=True)
def italian(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.setattr(brain, "log_action", lambda *a, **k: None)


# -- what is fetched before the model answers ----------------------------------------


@pytest.fixture
def fetched(monkeypatch):
    calls: list = []

    def run_tool(conv, name, args, said):
        calls.append((name, args))
        return '{"page": ["#4 Link Reel", "#5 Button Accedi"]}'

    monkeypatch.setattr(brain, "_run_tool", run_tool)
    monkeypatch.setattr(brain, "desktop_control_enabled", lambda: True)
    return calls


@pytest.mark.parametrize(
    "said",
    [
        "clicca su Reel",
        "scorri giù",
        "torna indietro",
        "apri il primo risultato",
        "cerca gattini su YouTube",
        "metti mi piace",
        "vai alla pagina successiva",
        "scrivi ciao nella chat",
    ],
)
def test_the_page_is_read_before_the_model_asks(fetched, said):
    assert "page open in the user's Edge" in brain._prefetch("c", said)
    assert fetched == [("desktop_elements", {"app": "Edge"})]


def test_an_item_named_in_italian_is_pointed_out(fetched):
    said = brain._prefetch("c", "clicca su Accedi")
    assert "name these items exactly: #5 Button Accedi" in said


@pytest.mark.parametrize(
    "said",
    [
        "che notizie ci sono sulla Juventus",
        "quanto costa un iPhone 17",
        "chi ha vinto la partita di ieri",
        "dimmi chi è il presidente della Francia",
        "a che ora gioca il Napoli",
        "cerca su internet la ricetta della carbonara",
    ],
)
def test_live_questions_are_searched_at_once(fetched, said):
    assert brain._prefetch("c", said)
    [(name, args)] = fetched
    assert name == "web_search" and "internet" not in args["query"]


def test_weather_elsewhere_is_fetched_at_once(fetched):
    brain._prefetch("c", "com'è il tempo a Napoli domani")
    assert fetched == [("get_weather", {"location": "Napoli"})]


@pytest.mark.parametrize(
    "said",
    [
        "raccontami una barzelletta",
        "scrivi una poesia sul mare",
        "come stai oggi",
        "quanto costa la mia app",
        "che impegni ho domani",
        "spiegami la fotosintesi",
    ],
)
def test_nothing_is_fetched_for_a_chat(fetched, said):
    assert brain._prefetch("c", said) is None and fetched == []


# -- a model that only says it will do it --------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Apro subito YouTube.",
        "Sto cercando i risultati.",
        "Un attimo, controllo.",
        "Ora clicco sul pulsante.",
        "Ci penso io.",
        "Vado ad aprire la pagina.",
    ],
)
def test_an_announcement_is_not_the_deed(text):
    assert brain._ANNOUNCED.search(text)


@pytest.mark.parametrize(
    "text",
    [
        "Roma è la capitale d'Italia.",
        "Ora sono le cinque.",
        "Il museo apre alle nove.",
        "Adesso ci sono venti gradi.",
    ],
)
def test_an_answer_is_no_announcement(text):
    assert not brain._ANNOUNCED.search(text)


@pytest.mark.parametrize(
    "text",
    ["Fatto.", "Ecco fatto!", "Ho aperto YouTube.", "L'ho chiuso.", "Tutto fatto"],
)
def test_done_without_a_tool_is_a_claim(text):
    assert brain._CLAIMED_DONE.match(text)


def test_no_claim_in_an_ordinary_answer():
    assert not brain._CLAIMED_DONE.match("Ho capito, vuoi un consiglio.")
    assert not brain._CLAIMED_DONE.match("Il fatto è che piove.")


# -- several reads in one breath ------------------------------------------------------


def _call(tool: str, /, **args) -> dict:
    return {"function": {"name": tool, "arguments": json.dumps(args)}}


def test_reads_asked_together_run_together(monkeypatch):
    together = threading.Barrier(2, timeout=5)

    def run_tool(conv, name, args, said):
        together.wait()  # breaks if one waits for the other
        return f"{name} {args}"

    monkeypatch.setattr(brain, "_run_tool", run_tool)
    calls = [_call("get_weather", location="Roma"), _call("calendar_events", days=1)]
    jobs = brain._read_together("c", calls, "x")
    assert jobs[0].result(5) == "get_weather {'location': 'Roma'}"
    assert jobs[1].result(5) == "calendar_events {'days': 1}"


def test_actions_and_whatsapp_keep_their_order(monkeypatch):
    monkeypatch.setattr(brain, "_run_tool", lambda *a: pytest.fail("ran"))
    act = [_call("open_app", name="Chrome"), _call("get_weather", location="Roma")]
    assert brain._read_together("c", act, "x") == {}
    reads = [_call("get_weather", location="Roma"), _call("check_email")]
    remote = brain.remote_guard.REMOTE_CONV
    assert brain._read_together(remote, reads, "x") == {}


# -- mail, weather, city, card --------------------------------------------------------


def test_unread_mail_comes_in_one_question(monkeypatch):
    asked: list = []

    class Imap:
        def __init__(self, *a, **k): ...
        def __enter__(self):
            return self

        def __exit__(self, *a): ...
        def login(self, *a): ...
        def select(self, *a, **k): ...
        def search(self, *a):
            return "OK", [b"3 5 8 9"]

        def fetch(self, ids, what):
            asked.append((ids, what))
            mail = b"From: Anna\r\nSubject: Numero %d\r\n\r\nciao"
            rows = [((b"%d (BODY[]<0>" % n), mail % n) for n in (5, 8, 9)]
            return "OK", [x for row in rows for x in (row, b")")]

    monkeypatch.setattr(brain.imaplib, "IMAP4_SSL", Imap)
    monkeypatch.setattr(brain, "_creds", lambda: ("a", "b"))
    got = brain.check_email(3)
    assert got["unread_total"] == 4
    assert [m["subject"] for m in got["messages"]] == [
        "Numero 9",
        "Numero 8",
        "Numero 5",
    ]
    [(ids, what)] = asked
    assert ids == "5,8,9" and "PEEK" in what  # nothing is marked as read


@pytest.fixture
def web(monkeypatch):
    asked: list = []
    days = ["2026-12-23", "2026-12-24", "2026-12-25"]
    daily = {
        "time": days,
        "temperature_2m_min": [1, 2, 3],
        "temperature_2m_max": [11, 12, 13],
        "precipitation_probability_max": [0, 50, 90],
        "weather_code": [0, 3, 63],
    }

    def get(url, params, timeout):
        asked.append(url.split("/")[2])
        if "geocoding" in url:
            place = {"name": "Roma", "country": "Italia", "latitude": 1, "longitude": 2}
            found = {"results": [place]} if params["name"] != "Boh" else {}
            return NS(json=lambda: found)
        return NS(json=lambda: {"current": {"temperature_2m": 9}, "daily": daily})

    monkeypatch.setattr(brain, "_web", NS(get=get))
    monkeypatch.setattr(brain, "_PLACES", {})
    return asked


def test_weather_covers_the_week_and_a_place_is_looked_up_once(web):
    got = brain.get_weather("Roma")
    assert got["tomorrow"]["max_c"] == 12
    assert got["next_days"] == ["Friday 25: 3 to 13 C, rain, rain 90%"]
    brain.get_weather("roma")
    assert web.count("geocoding-api.open-meteo.com") == 1
    assert web.count("api.open-meteo.com") == 2
    assert "Place not found" in brain.get_weather("Boh")["error"]


@pytest.mark.parametrize(
    "fact, city",
    [
        ("Federico abita a Reggio nell'Emilia", "Reggio nell'Emilia"),
        ("vivo a Verona con i miei", "Verona"),
        ("I live in San Francisco", "San Francisco"),
        ("la mia città è Bari", "Bari"),
        ("mi piace vivere a mille all'ora", ""),
    ],
)
def test_the_city_comes_from_what_was_remembered(monkeypatch, fact, city):
    monkeypatch.delenv("ULTRON_HOME_CITY", raising=False)
    monkeypatch.setattr(assistant_tools, "memory_facts", lambda: ["ama il mare", fact])
    assert brain.home_city() == city


def test_the_window_never_waits_for_the_graphics_card(monkeypatch):
    gate = threading.Event()
    monkeypatch.setattr(brain, "_GPU", {"at": 0.0, "value": {"util": 1.0}})

    def ask():
        gate.wait(5)
        brain._GPU["value"] = {"util": 2.0}

    monkeypatch.setattr(brain, "_ask_gpu", ask)
    assert brain._gpu() == {"util": 1.0}  # the answer before, at once
    gate.set()
    for thread in threading.enumerate():
        if thread.name == "ultron-gpu":
            thread.join(5)
    assert brain._gpu() == {"util": 2.0}


# -- a question is about to come ------------------------------------------------------


def test_the_line_to_the_model_opens_while_the_user_speaks(monkeypatch):
    app = FastAPI()
    app.include_router(brain.ultron_router)
    client = TestClient(app)
    warmed: list = []
    monkeypatch.setattr(llm, "warm", lambda: warmed.append(1))
    monkeypatch.setattr(sentinel_mode, "set_presence", lambda state: None)
    assert client.post("/v1/ultron/presence", json={"state": "idle"}).json()["ok"]
    assert not warmed
    client.post("/v1/ultron/presence", json={"state": "hearing"})
    client.post("/v1/ultron/warm")
    assert len(warmed) == 2


# -- names in Italian -----------------------------------------------------------------


@pytest.mark.parametrize(
    "button, risky",
    [
        ("Elimina", True),
        ("Invia", True),
        ("Paga ora", True),
        ("Acquista", True),
        ("Completa l'ordine", True),
        ("Posta", True),
        ("Iscriviti", True),
        ("Ordina per prezzo", False),
        ("Posta in arrivo", False),
        ("Esci da schermo intero", False),
        ("Cancella voce", False),
        ("Avanti", False),
    ],
)
def test_risky_web_buttons_ask_in_italian_too(button, risky):
    assert bool(browser_control._RISKY_CLICK.search(button)) is risky


@pytest.mark.parametrize(
    "field, secret",
    [
        ("Password", True),
        ("Parola d'ordine", True),
        ("Codice di verifica", True),
        ("Codice di sicurezza", True),
        ("Numero della carta", True),
        ("PIN", True),
        ("Codice postale", False),
        ("Codice sconto", False),
        ("Nome", False),
        ("Shopping", False),
    ],
)
def test_secret_fields_are_known_in_italian_too(field, secret):
    assert bool(browser_control.SECRET_FIELD.search(field)) is secret


@pytest.mark.parametrize(
    "said, first, rest",
    [
        ("apri YouTube e cerca gattini", "YouTube", "cerca gattini"),
        ("apri il Blocco note", "Blocco note", None),
        ("vai su Amazon, poi cerca un mouse", "Amazon", "cerca un mouse"),
        ("apri Chrome, vai su Amazon", "Chrome", "vai su Amazon"),
        ("Per favore avvia l'Esplora file.", "Esplora file", None),
    ],
)
def test_pilot_opens_the_first_thing_without_a_model(said, first, rest):
    m = pilot_mode._OPEN_FIRST.match(said)
    assert (m[1], m[2]) == (first, rest)


def test_a_known_site_opens_unless_an_app_has_its_name(monkeypatch, tmp_path):
    apps = {n: tmp_path / f"{n}.lnk" for n in ("spotify", "adobe photoshop 2026")}
    for path in apps.values():
        path.touch()
    monkeypatch.setattr(pc_control, "_find_shortcuts", lambda: apps)
    assert pc_control.known_app("spotify") and pc_control.known_app("photoshop")
    assert not pc_control.known_app("youtube") and "youtube" in pc_control.SITES
    assert not pc_control.known_app("qualcosa")


def test_an_app_installed_or_removed_just_now_is_noticed(monkeypatch, tmp_path):
    old, new = tmp_path / "vecchia.lnk", tmp_path / "nuova.lnk"
    old.touch()
    looks = [{"vecchia": old}]
    monkeypatch.setattr(pc_control, "_find_shortcuts", lambda: looks[-1])
    assert pc_control._shortcut("vecchia") == old
    old.unlink()
    new.touch()
    looks.append({"nuova": new})
    pc_control._APPS["at"] -= 5  # a few seconds later
    assert pc_control._shortcut("nuova") == new
    assert pc_control._shortcut("vecchia") is None
