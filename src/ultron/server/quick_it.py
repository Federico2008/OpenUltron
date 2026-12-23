"""Italian answers that need no model: weather, calendar, reminders and timers.

``instant_it`` recognises the sentence; each function here returns what to say, or None
when it isn't sure what was meant, and then the model answers as usual.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta
from typing import Any

from ultron import lang

logger = logging.getLogger(__name__)

_WEEKDAYS = "luned[iì]|marted[iì]|mercoled[iì]|gioved[iì]|venerd[iì]|sabato|domenica"
DAY = (
    r"(?:oggi|stamattina|stasera|stanotte|domani|domattina|dopodomani"
    rf"|{_WEEKDAYS})(?:\s+(?:mattina|pomeriggio|sera|notte))?"
)


def _day(said: str | None) -> tuple[int, str]:
    """ "domani sera" -> (1, "domani"): how many days ahead, and its name."""
    word = (said or "oggi").lower().split()[0]
    for ahead, names in enumerate(
        (("oggi", "stam", "stas", "stan"), ("doman", "domat"), ("dopod",))
    ):
        if word.startswith(names):
            return ahead, ("oggi", "domani", "dopodomani")[ahead]
    there = next(i for i, d in enumerate(lang._DAYS) if d[:3] == word[:3])
    return (there - date.today().weekday()) % 7, lang._DAYS[there]


def _at(hour: int, minute: int) -> str:
    """ "alle 15 e 30", "all'una", "a mezzogiorno"."""
    spoken = lang.clock_text(hour, minute).rstrip(".").removeprefix("Sono le ")
    for lead, new in (("È l'", "all'"), ("È ", "a ")):
        if spoken.startswith(lead):
            return new + spoken.removeprefix(lead)
    return f"alle {spoken}"


# -- weather -----------------------------------------------------------------------

_SKY = {
    0: "sereno",
    1: "quasi sereno",
    2: "parzialmente nuvoloso",
    3: "coperto",
    45: "nebbia",
    48: "nebbia",
    51: "pioviggine leggera",
    53: "pioviggine",
    55: "pioviggine fitta",
    56: "pioviggine gelata",
    57: "pioviggine gelata",
    61: "pioggia leggera",
    63: "pioggia",
    65: "pioggia forte",
    66: "pioggia gelata",
    67: "pioggia gelata",
    71: "neve leggera",
    73: "neve",
    75: "neve forte",
    77: "nevischio",
    80: "rovesci leggeri",
    81: "rovesci",
    82: "rovesci violenti",
    85: "rovesci di neve",
    86: "rovesci di neve",
    95: "temporale",
    96: "temporale con grandine",
    99: "temporale con grandine",
}
_WEATHER = (
    r"che\s+tempo\s+(?:fa|far[aà]|c['’][eè]|ci\s+sar[aà])|com['’]\s*[eè]\s+il\s+tempo"
    r"|come\s+sar[aà]\s+il\s+tempo|(?:il\s+)?meteo"
    r"|(?:le\s+)?previsioni(?:\s+(?:del\s+tempo|meteo))?"
    r"|quanti\s+gradi\s+(?:ci\s+sono|fanno|ci\s+saranno|fa)"
    r"|(?:che|qual\s+[eè]\s+la)\s+temperatura(?:\s+(?:c['’][eè]|fa))?"
    r"|(?:sta\s+)?piove(?:ndo)?|piover[aà]|nevica|nevicher[aà]|fa\s+(?:freddo|caldo)"
    r"|(?:mi\s+)?(?:serve|devo\s+prendere)\s+l['’]\s*ombrello"
)
_CITY = r"[a-zà-ù][\w'’ .-]{1,40}?"
_NOW = r"(?:\s+(?:adesso|ora|fuori|qui|previsto|prevista|in\s+questo\s+momento))*"
WEATHER = (
    rf"(?:e\s+)?(?:(?P<day0>{DAY})\s+)?(?:{_WEATHER}){_NOW}"
    rf"(?:\s+(?:per\s+|di\s+)?(?P<day>{DAY}))?"
    rf"(?:\s+(?P<to>a|ad|in|di|per|su)\s+(?P<city>{_CITY}))?"
    rf"(?:\s+(?:per\s+|di\s+)?(?P<day2>{DAY}))?{_NOW}"
    rf"|(?:il\s+)?(?:meteo|previsioni)\s+(?P<city3>{_CITY})(?:\s+(?P<day3>{DAY}))?"
)
_ASKS_WEATHER = re.compile(rf"\b(?:{_WEATHER})\b", re.I)
_PLACE = re.compile(rf"\b(?:a|ad|in|di|per|su)\s+({_CITY})(?=$|[?!.,;]|\s+e\s)", re.I)
_TIME_WORDS = re.compile(
    rf"\b(?:per\s+|di\s+)?(?:{DAY}|adesso|ora|per\s+favore|in\s+questo\s+momento"
    r"|(?:questo|nel|il)\s+(?:weekend|fine\s+settimana))\b",
    re.I,
)
# Words that are never (part of) a city: the sentence asks for something more.
_NOT_A_CITY = re.compile(
    r"\b(?:poi|che|dimmi|e|o|ma|se|quando|ancora|casa|giro|vacanza|settimana|mese|qui"
    rf"|media|weekend|genere|solito|inverno|estate|primavera|autunno|{'|'.join(lang._MONTHS)})\b",
    re.I,
)


def _city(name: str | None) -> str | None:
    """The place named, the user's own when none is, None when it can't be one."""
    from ultron.server import ultron_brain

    if not name:
        return ultron_brain.home_city() or None
    return None if _NOT_A_CITY.search(name) else name.strip()


def weather_place(ask: str) -> str | None:
    """Where the question wants the weather, for a sentence that asks for more too."""
    if not _ASKS_WEATHER.search(ask):
        return None
    rest = _TIME_WORDS.sub("", _ASKS_WEATHER.sub("", ask, count=1))
    m = _PLACE.search(rest.strip())
    return _city(m[1] if m else None)


def weather(m: re.Match[str]) -> str | None:
    from ultron.server import ultron_brain

    city = _city(m["city"] or m["city3"])
    if city is None:
        return None
    ahead, name = _day(m["day"] or m["day0"] or m["day2"] or m["day3"])
    try:
        place, wx = ultron_brain.forecast(city)
        day = {k: v[ahead] for k, v in wx["daily"].items()}
        now = wx["current"]
        low, high = (round(day[f"temperature_2m_{k}"]) for k in ("min", "max"))
        rain = day["precipitation_probability_max"] or 0
        degrees = round(now["temperature_2m"])
    except Exception as exc:  # the model may still find it another way
        logger.info("No quick weather: %s", type(exc).__name__)
        return None
    where = f"{'Ad' if place['name'][:1] == 'A' else 'A'} {place['name']}"
    if ahead:
        sky = _SKY.get(day["weather_code"], "tempo incerto")
        return (
            f"{where} {name}: {sky}, tra {low} e {high} gradi, "
            f"probabilità di pioggia {rain} per cento."
        )
    there = "c'è 1 grado" if degrees == 1 else f"ci sono {degrees} gradi"
    sky = _SKY.get(now["weather_code"], "")
    return (
        f"{where} {there}{', ' + sky if sky else ''}. "
        f"Oggi tra {low} e {high}, probabilità di pioggia {rain} per cento."
    )


# -- calendar ----------------------------------------------------------------------

_CALENDAR = r"(?:calendario|agenda|programma)"
AGENDA = (
    r"(?:(?:che|quali)\s+(?:impegni|appuntamenti|eventi|riunioni)\s+(?:ho|ci\s+sono)"
    rf"(?:\s+(?:in|sul|nel|in)\s+{_CALENDAR})?"
    rf"|(?:che\s+)?cosa\s+(?:ho|c['’][eè])\s+(?:in|sul|nel)\s+{_CALENDAR}"
    r"|(?:leggimi|dimmi|mostrami)\s+(?:gli\s+impegni|gli\s+appuntamenti"
    r"|il\s+(?:mio\s+)?calendario|la\s+(?:mia\s+)?agenda)"
    r"|ho\s+(?:impegni|appuntamenti|qualcosa\s+in\s+calendario))"
    rf"(?:\s+(?:per\s+|di\s+)?(?P<day>{DAY}))?"
)


def agenda(day_said: str | None) -> str | None:
    from ultron.server import assistant_tools

    ahead, name = _day(day_said)
    try:
        found = assistant_tools.calendar_events(
            (date.today() + timedelta(ahead)).isoformat()
        )
    except Exception as exc:  # not connected, or no answer: the model explains
        logger.info("No quick calendar: %s", type(exc).__name__)
        return None
    if isinstance(found, str):
        return found  # what is wrong, already in Italian
    notes = [e["note"] for e in found if "note" in e]
    events = [_event(e) for e in found if "title" in e]
    if not events:
        text = f"{name.capitalize()} non hai impegni in calendario."
    else:
        count = "un impegno" if len(events) == 1 else f"{len(events)} impegni"
        text = f"{name.capitalize()} hai {count}: {'; '.join(events)}."
    return " ".join([text, *notes])


def _event(e: dict[str, Any]) -> str:
    clock = re.search(r"(\d{1,2}):(\d\d)(?: ([AP]M))?$", e["when"])
    if not clock:
        return f"{e['title']}, tutto il giorno"
    hour = int(clock[1]) % 12 + 12 * (clock[3] == "PM") if clock[3] else int(clock[1])
    return f"{_at(hour, int(clock[2]))} {e['title']}"


# -- reminders and timers ------------------------------------------------------------

_NUMBERS = {
    w: n
    for n, words in enumerate(
        "zero,un uno una un',due,tre,quattro,cinque,sei,sette,otto,nove,dieci,undici,"
        "dodici,tredici,quattordici,quindici,sedici,diciassette,diciotto,diciannove,"
        "venti,ventuno,ventidue,ventitre ventitré,ventiquattro,venticinque".split(",")
    )
    for w in words.split()
} | {
    "trenta": 30,
    "quaranta": 40,
    "quarantacinque": 45,
    "cinquanta": 50,
    "sessanta": 60,
}
_NUM = r"(?:\d{1,4}|" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + r")"
_SPAN = re.compile(
    rf"(?P<n>{_NUM})\s*(?P<unit>second[oi]|minut[oi]|or[ae])"
    rf"(?:\s+e\s+(?:(?P<half>mezz[ao])|(?P<quarter>un\s+quarto)|(?P<more>{_NUM})"
    r"(?:\s*minut[oi])?))?",
    re.I,
)
_FIXED_SPANS = {"mezz'ora": 30, "mezzora": 30, "un quarto d'ora": 15}
_FIXED_SPANS |= {"tre quarti d'ora": 45}


def _number(text: str) -> int:
    return int(text) if text.isdigit() else _NUMBERS[text.lower()]


def span(text: str) -> float | None:
    """Minutes in "un'ora e mezza", "10 minuti"... None if it is no span of time."""
    text = re.sub(r"\s+", " ", text.strip().lower().replace("’", "'"))
    if text in _FIXED_SPANS:
        return _FIXED_SPANS[text]
    m = _SPAN.fullmatch(text)
    if not m:
        return None
    unit = {"s": 1 / 60, "m": 1, "o": 60}[m["unit"][0].lower()]
    n = float(_number(m["n"]))
    if m["half"]:
        n += 0.5
    elif m["quarter"]:
        n += 0.25
    minutes = n * unit
    if m["more"]:
        minutes += _number(m["more"]) * (1 if unit == 60 else unit / 60)
    return minutes if 0 < minutes <= 60 * 24 * 31 else None


_CLOCK = (
    rf"(?:alle\s+|per\s+le\s+|(?:all|per\s+l)['’]\s*)(?P<h>{_NUM})(?:[:.](?P<m>\d\d)"
    rf"|\s+e\s+(?:(?P<half>mezz[ao])|(?P<quarter>un\s+quarto)|(?P<more>{_NUM})))?"
    r"(?:\s+(?:di|del|della)\s+(?P<part>mattina|mattino|pomeriggio|sera))?"
)
TIMER = (
    r"(?:(?:imposta|metti|mettimi|avvia|crea|attiva|fai\s+partire|fammi)\s+)?(?:un\s+)?"
    r"timer\s+(?:di|da|per)\s+(?P<t>.+)"
)
REMIND_IN = (
    r"ricordami\s+(?:(?:tra|fra)\s+(?P<t>.+?)\s+(?:di|che)\s+(?P<x>.+)"
    r"|(?:di\s+|che\s+)(?P<x2>.+?)\s+(?:tra|fra)\s+(?P<t2>.+))"
)
REMIND_AT = (
    rf"ricordami\s+(?:(?:(?P<day>oggi|domani)\s+)?{_CLOCK}\s+(?:di|che)\s+(?P<x>.+))"
)
REMIND_AT_2 = (
    r"ricordami\s+(?:di\s+|che\s+)(?P<x>.+?)"
    rf"(?:\s+(?P<day>oggi|domani)(?:\s+mattina)?)?\s+{_CLOCK}"
)
WAKE = (
    r"(?:svegliami|(?:imposta|metti|mettimi)\s+(?:la\s+|una\s+)?sveglia(?:\s+per)?)"
    rf"(?:\s+(?P<day>oggi|domani)(?:\s+mattina)?)?\s+{_CLOCK}"
    r"(?:\s+(?P<late>domani)(?:\s+mattina)?)?"
)
REMINDERS = (
    r"(?:che|quali)\s+(?:promemoria|sveglie|timer)\s+(?:ho|ci\s+sono)(?:\s+attiv[ie])?"
    r"|(?:leggimi|dimmi|mostrami)\s+i\s+(?:miei\s+)?promemoria"
    r"|ho\s+(?:dei\s+)?promemoria"
)


# Two reminders in one breath, or one that comes back: more than these rules can do.
_MORE = re.compile(
    rf"\b(?:ogni|tutt[ie]\s+(?:i|gli|le)|alle\s+{_NUM}|(?:tra|fra)\s+{_NUM})\b", re.I
)


def timer(m: re.Match[str]) -> str | None:
    from ultron.server import assistant_tools

    minutes = span(m["t"])
    if minutes is None:
        return None
    what = re.sub(r"\s+", " ", m["t"].strip().lower())
    assistant_tools.add_reminder(
        datetime.now() + timedelta(minutes=minutes), f"il timer di {what} è finito"
    )
    return f"Timer di {what} avviato."


def _remind(when: datetime, text: str) -> str | None:
    from ultron.server import assistant_tools

    if _MORE.search(text):
        return None
    text = re.sub(r"\s+", " ", text).strip(" .,!")[:200]
    assistant_tools.add_reminder(when, text)
    return f"Va bene, {assistant_tools._quando(when)} ti ricordo: {text}."


def remind_in(m: re.Match[str]) -> str | None:
    minutes = span(m["t"] or m["t2"])
    if minutes is None:
        return None
    return _remind(datetime.now() + timedelta(minutes=minutes), m["x"] or m["x2"])


def _clock(m: re.Match[str], tomorrow: bool, morning: bool = False) -> datetime | None:
    """When the clock in the sentence shows that time next. None when it could be this
    evening as well as tomorrow morning: "alle 7", said at 3 pm."""
    hour = _number(m["h"])
    minute = 30 if m["half"] else 15 if m["quarter"] else 0
    if m["m"] or m["more"]:
        minute = _number(m["m"] or m["more"])
    part = (m["part"] or "").lower()
    if part in ("pomeriggio", "sera") and hour < 12:
        hour += 12
    if hour > 23 or minute > 59:
        return None
    now = datetime.now()
    when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if tomorrow:
        return when + timedelta(days=1)
    if when > now:
        return when
    sure = morning or hour >= 12 or part.startswith("mattin")
    return when + timedelta(days=1) if sure else None


def remind_at(m: re.Match[str]) -> str | None:
    when = _clock(m, tomorrow=(m["day"] or "").lower() == "domani")
    return when and _remind(when, m["x"])


def wake(m: re.Match[str]) -> str | None:
    from ultron.server import assistant_tools

    tomorrow = "domani" in ((m["day"] or "") + (m["late"] or "")).lower()
    when = _clock(m, tomorrow, morning=True)
    if when is None:
        return None
    assistant_tools.add_reminder(when, "è ora di svegliarsi")
    return f"Va bene, ti sveglio {assistant_tools._quando(when)}."


def reminders() -> str:
    from ultron.server import assistant_tools

    found = assistant_tools.waiting_reminders()
    if not found:
        return "Non hai promemoria in attesa."
    listed = "; ".join(
        f"{assistant_tools._quando(datetime.fromtimestamp(due))} {text}"
        for _id, due, text in found[:10]
    )
    count = "un promemoria" if len(found) == 1 else f"{len(found)} promemoria"
    return f"Hai {count}: {listed}."
