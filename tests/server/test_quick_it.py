"""Italian answers without the model: weather, calendar, timers and reminders."""

from __future__ import annotations

from datetime import datetime, timedelta

import httpx
import pytest

pytest.importorskip("fastapi")

from ultron.server import assistant_tools, quick_it, ultron_brain  # noqa: E402

NOW = datetime(2026, 12, 23, 15, 0)  # a Wednesday


@pytest.fixture(autouse=True)
def italian(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.delenv("ULTRON_HOME_CITY", raising=False)
    monkeypatch.setattr(assistant_tools, "memory_facts", lambda: [])
    monkeypatch.setattr(ultron_brain, "_PLACES", {})


@pytest.fixture
def clock(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(*NOW.timetuple()[:6])

        @classmethod
        def today(cls):
            return cls.now()

    class Day(quick_it.date):
        @classmethod
        def today(cls):
            return cls(NOW.year, NOW.month, NOW.day)

    for module in (quick_it, assistant_tools):
        monkeypatch.setattr(module, "datetime", Clock)
        monkeypatch.setattr(module, "date", Day)


@pytest.fixture
def reminders(monkeypatch, clock):
    kept: list[tuple[datetime, str]] = []
    monkeypatch.setattr(
        assistant_tools, "add_reminder", lambda when, text: kept.append((when, text))
    )
    return kept


def say(said):
    return ultron_brain._instant("voice", said)


@pytest.fixture
def sky(monkeypatch):
    """The weather service: every place exists but Atlantide."""
    asked: list[str] = []

    def answer(request):
        asked.append(request.url.host.split(".")[0])
        if "geocoding" in request.url.host:
            name = request.url.params["name"]
            place = {"name": name.title(), "latitude": 45.4, "longitude": 11.0}
            return httpx.Response(
                200, json={} if name == "Atlantide" else {"results": [place]}
            )
        week = {
            "time": [f"2026-12-{d}" for d in range(23, 30)],
            "temperature_2m_min": [2, 3, 4, 5, 6, 7, 8],
            "temperature_2m_max": [9, 10, 11, 12, 13, 14, 15],
            "precipitation_probability_max": [10, 80, None, 0, 0, 0, 0],
            "weather_code": [3, 63, 1, 0, 0, 0, 0],
        }
        now = {"temperature_2m": 7.4, "weather_code": 3}
        return httpx.Response(200, json={"current": now, "daily": week})

    client = httpx.Client(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(ultron_brain, "_web", client)
    return asked


def test_weather_now_and_ahead(clock, sky):
    assert say("Ultron, che tempo fa a Verona?") == (
        "A Verona ci sono 7 gradi, coperto. "
        "Oggi tra 2 e 9, probabilità di pioggia 10 per cento."
    )
    assert say("domani piove a Verona?") == (
        "A Verona domani: pioggia, tra 3 e 10 gradi, "
        "probabilità di pioggia 80 per cento."
    )
    # a day by its name, and a place whose name starts with A
    assert say("che tempo farà venerdì ad Ancona").startswith("Ad Ancona venerdì: ")
    assert sky.count("geocoding-api") == 2  # Verona was looked up once


def test_weather_without_a_place_is_at_home(clock, sky, monkeypatch):
    assert say("che tempo fa?") is None  # the model asks where
    monkeypatch.setattr(
        assistant_tools, "memory_facts", lambda: ["Abito a San Bonifacio, vicino a te"]
    )
    assert "A San Bonifacio ci sono 7 gradi" in say("che tempo fa?")
    monkeypatch.setenv("ULTRON_HOME_CITY", "Bari")
    assert "A Bari ci sono 7 gradi" in say("che tempo fa?")


@pytest.mark.parametrize(
    "said",
    [
        "che tempo fa a Verona e poi apri YouTube",
        "che tempo fa a casa",
        "meteo del weekend a Roma",
        "che tempo fa a Roma a dicembre",
        "che tempo fa ad Atlantide",
    ],
)
def test_other_weather_questions_go_to_the_model(clock, sky, said):
    assert say(said) is None


def test_weather_service_down_goes_to_the_model(clock, monkeypatch):
    def down(_request):
        raise httpx.ConnectError("no network")

    client = httpx.Client(transport=httpx.MockTransport(down))
    monkeypatch.setattr(ultron_brain, "_web", client)
    assert say("che tempo fa a Verona?") is None


def test_the_place_of_a_longer_question(sky):
    place = quick_it.weather_place
    assert place("che tempo fa domani a Reggio Calabria e cosa mi metto") == (
        "Reggio Calabria"
    )
    assert place("raccontami una storia a Verona") is None


def test_agenda(clock, monkeypatch):
    days: list[str] = []
    events = [
        {"title": "Pranzo", "when": "Thu 24 Dec 12:00"},
        {"title": "Dentista", "when": "Thu 24 Dec 3:30 PM"},
        {"title": "Vigilia", "when": "Thu 24 Dec"},
        {"note": "Google Calendar è scollegato."},
    ]
    monkeypatch.setattr(
        assistant_tools, "calendar_events", lambda day: days.append(day) or events
    )
    assert say("che impegni ho domani?") == (
        "Domani hai 3 impegni: a mezzogiorno Pranzo; alle 15 e 30 Dentista; "
        "Vigilia, tutto il giorno. Google Calendar è scollegato."
    )
    events[:] = []
    assert say("ho impegni venerdì?") == "Venerdì non hai impegni in calendario."
    assert days == ["2026-12-24", "2026-12-25"]


def test_agenda_not_connected_goes_to_the_model(clock, monkeypatch):
    def not_connected(_day):
        raise RuntimeError("Calendar isn't connected yet")

    monkeypatch.setattr(assistant_tools, "calendar_events", not_connected)
    assert say("che impegni ho oggi") is None


@pytest.mark.parametrize(
    "text,minutes",
    [
        ("10 minuti", 10),
        ("dieci minuti", 10),
        ("90 secondi", 1.5),
        ("un'ora", 60),
        ("un’ora e mezza", 90),
        ("due ore e un quarto", 135),
        ("un'ora e venti", 80),
        ("mezz'ora", 30),
        ("tre quarti d'ora", 45),
        ("un minuto e mezzo", 1.5),
        ("dieci minuti per la pasta", None),
        ("0 minuti", None),
        ("un po'", None),
    ],
)
def test_spans(text, minutes):
    assert quick_it.span(text) == (minutes and pytest.approx(minutes))


def test_timer(reminders):
    assert say("imposta un timer di dieci minuti") == "Timer di dieci minuti avviato."
    assert reminders == [
        (NOW + timedelta(minutes=10), "il timer di dieci minuti è finito")
    ]


@pytest.mark.parametrize(
    "said,when,what",
    [
        ("ricordami tra 20 minuti di uscire", (23, 15, 20), "uscire"),
        ("ricordami di uscire tra mezz'ora", (23, 15, 30), "uscire"),
        ("ricordami di uscire alle 18", (23, 18, 0), "uscire"),
        ("ricordami alle sei di sera di uscire", (23, 18, 0), "uscire"),
        ("ricordami di uscire domani alle 7 e mezza", (24, 7, 30), "uscire"),
        ("ricordami domani alle 8:15 che ho l'esame", (24, 8, 15), "ho l'esame"),
        ("svegliami alle 7", (24, 7, 0), "è ora di svegliarsi"),
        ("metti la sveglia per le sei e un quarto", (24, 6, 15), "è ora di svegliarsi"),
    ],
)
def test_reminders(reminders, said, when, what):
    day, hour, minute = when
    assert say(said)
    assert reminders == [(datetime(2026, 12, day, hour, minute), what)]


@pytest.mark.parametrize(
    "said",
    [
        "ricordami di uscire",  # when?
        "ricordami di uscire alle 7",  # this evening or tomorrow morning?
        "ricordami di prendere la pillola ogni giorno alle 18",
        "ricordami di uscire alle 18 e di tornare alle 20",
        "ricordami di uscire alle 25",
        "svegliami alle 7 e apri YouTube",
    ],
)
def test_unclear_reminders_go_to_the_model(reminders, said):
    assert say(said) is None
    assert reminders == []


def test_waiting_reminders(clock, monkeypatch):
    waiting: list[tuple[int, float, str]] = []
    monkeypatch.setattr(assistant_tools, "waiting_reminders", lambda: waiting)
    assert say("che promemoria ho?") == "Non hai promemoria in attesa."
    waiting.append((1, datetime(2026, 12, 24, 8, 0).timestamp(), "l'esame"))
    assert say("che promemoria ho?") == (
        "Hai un promemoria: domani alle 08:00 l'esame."
    )


@pytest.mark.parametrize(
    "day,ahead",
    [("domani", 1), ("dopodomani", 2), ("ieri", -1), ("venerdì", 2), ("mercoledì", 0)],
)
def test_the_calendar_tool_knows_italian_days(clock, day, ahead):
    assert assistant_tools._day(day) == (NOW + timedelta(ahead)).date()
