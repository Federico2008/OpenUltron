# ruff: noqa: E501
"""Italian instant commands: routing, fillers, compound sentences, English twins, replies."""

from __future__ import annotations

import ast
import pathlib
import re
from datetime import datetime

import pytest

pytest.importorskip("fastapi")

from ultron import lang  # noqa: E402
from ultron.server import instant_it, pc_control, quick_it, ultron_brain  # noqa: E402

SERVER = pathlib.Path(ultron_brain.__file__).parent


@pytest.fixture
def it(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    monkeypatch.delenv("ULTRON_CREATOR", raising=False)


@pytest.fixture
def stubs(monkeypatch):
    """Helpers return a tag, tools record (name, args)."""
    calls: list[tuple[str, dict]] = []

    def run_tool(conv, name, args, said=""):
        calls.append((name, args))
        return f"tool:{name}"

    monkeypatch.setattr(ultron_brain, "_run_tool", run_tool)
    monkeypatch.setattr(pc_control, "_match_processes", lambda name: ["one"])
    for name in ("_pilot", "_vision"):
        monkeypatch.setattr(ultron_brain, name, lambda on, n=name: f"helper:{n}({on})")
    for name in ("_forget_voice", "_voice_setup", "_restart"):
        monkeypatch.setattr(ultron_brain, name, lambda n=name: f"helper:{n}()")
    for name in (
        "weather",
        "agenda",
        "reminders",
        "timer",
        "remind_in",
        "remind_at",
        "wake",
    ):
        monkeypatch.setattr(quick_it, name, lambda *a, n=name: f"quick:{n}")
    return calls


def route_of(calls, said):
    """What an instant command does: (tool, args), a helper tag, or the reply text."""
    calls.clear()
    out = ultron_brain._instant("t", said)
    if calls:
        return calls[0]
    return out


VOL = ("media_control", {"action": "volume_up"})
TABLE = [
    # volume
    ("alza il volume", VOL),
    ("Alza il volume.", VOL),
    ("volume più alto", VOL),
    ("volume piu alto", VOL),
    ("aumenta il volume", VOL),
    ("alza un po' il volume", VOL),
    ("abbassa il volume", ("media_control", {"action": "volume_down"})),
    ("volume più basso", ("media_control", {"action": "volume_down"})),
    ("meno volume", ("media_control", {"action": "volume_down"})),
    (
        "imposta il volume al 40",
        ("media_control", {"action": "set_volume", "level": 40}),
    ),
    ("volume al 40%", ("media_control", {"action": "set_volume", "level": 40})),
    (
        "volume al 40 per cento",
        ("media_control", {"action": "set_volume", "level": 40}),
    ),
    (
        "metti il volume al 30 percento",
        ("media_control", {"action": "set_volume", "level": 30}),
    ),
    ("volume 70", ("media_control", {"action": "set_volume", "level": 70})),
    ("muto", ("media_control", {"action": "mute"})),
    ("togli l'audio", ("media_control", {"action": "mute"})),
    ("togli l’audio", ("media_control", {"action": "mute"})),
    ("riattiva l'audio", ("media_control", {"action": "unmute"})),
    ("togli il muto", ("media_control", {"action": "unmute"})),
    ("attiva l'audio", ("media_control", {"action": "unmute"})),
    ("metti il muto", ("media_control", {"action": "mute"})),
    ("volume a zero", ("media_control", {"action": "set_volume", "level": 0})),
    (
        "metti il volume a metà",
        ("media_control", {"action": "set_volume", "level": 50}),
    ),
    (
        "alza il volume al massimo",
        ("media_control", {"action": "set_volume", "level": 100}),
    ),
    (
        "abbassa il volume al 20",
        ("media_control", {"action": "set_volume", "level": 20}),
    ),
    # media
    ("pausa", ("media_control", {"action": "play_pause"})),
    ("metti in pausa", ("media_control", {"action": "play_pause"})),
    ("metti in pausa la musica", ("media_control", {"action": "play_pause"})),
    ("riprendi", ("media_control", {"action": "play_pause"})),
    ("ferma la musica", ("media_control", {"action": "play_pause"})),
    ("prossima canzone", ("media_control", {"action": "next"})),
    ("passa alla prossima canzone", ("media_control", {"action": "next"})),
    ("canzone successiva", ("media_control", {"action": "next"})),
    ("salta", ("media_control", {"action": "next"})),
    ("canzone precedente", ("media_control", {"action": "previous"})),
    ("torna alla canzone precedente", ("media_control", {"action": "previous"})),
    # browser keys
    ("scorri giù", ("desktop_keys", {"keys": "pagedown", "app": "Edge"})),
    ("scorri giu un po'", ("desktop_keys", {"keys": "pagedown", "app": "Edge"})),
    ("scorri su", ("desktop_keys", {"keys": "pageup", "app": "Edge"})),
    ("scorri la pagina in alto", ("desktop_keys", {"keys": "pageup", "app": "Edge"})),
    ("prossima scheda", ("desktop_keys", {"keys": "ctrl+tab", "app": "Edge"})),
    (
        "passa alla scheda precedente",
        ("desktop_keys", {"keys": "ctrl+shift+tab", "app": "Edge"}),
    ),
    ("torna indietro", ("desktop_keys", {"keys": "alt+left", "app": "Edge"})),
    ("pagina successiva", ("desktop_keys", {"keys": "alt+right", "app": "Edge"})),
    # PC
    ("luminosità al 50", ("set_brightness", {"level": 50})),
    ("luminosita al 50 per cento", ("set_brightness", {"level": 50})),
    ("imposta la luminosità dello schermo al 80%", ("set_brightness", {"level": 80})),
    ("blocca il PC", ("lock_pc", {})),
    ("blocca il computer", ("lock_pc", {})),
    ("apri Chrome", ("open_app", {"name": "chrome"})),
    ("apri la calcolatrice", ("open_app", {"name": "calculator"})),
    ("apri il blocco note", ("open_app", {"name": "notepad"})),
    ("chiudi la calcolatrice", ("close_app", {"name": "calculator"})),
    (
        "cosa c'è sullo schermo",
        ("read_screen", {"question": "Che cosa c'è su questo schermo?"}),
    ),
    (
        "descrivi lo schermo",
        ("read_screen", {"question": "Che cosa c'è su questo schermo?"}),
    ),
    # modes
    ("modalità pilota", "helper:_pilot(True)"),
    ("modalita pilota", "helper:_pilot(True)"),
    ("attiva la modalità pilota", "helper:_pilot(True)"),
    ("esci dalla modalità pilota", "helper:_pilot(False)"),
    ("chiudi la modalità pilota", "helper:_pilot(False)"),
    ("modalità visione", "helper:_vision(True)"),
    ("esci dalla modalità visione", "helper:_vision(False)"),
    ("modalità umanoide", ("sentinel_mode", {"on": True})),
    ("passa alla modalità umanoide", ("sentinel_mode", {"on": True})),
    ("esci dalla modalità umanoide", ("sentinel_mode", {"on": False})),
    ("torna alla sfera", ("sentinel_mode", {"on": False})),
    ("forma umanoide", ("sentinel_mode", {"on": True})),
    ("impara la mia voce", "helper:_voice_setup()"),
    ("dimentica la mia voce", "helper:_forget_voice()"),
    ("riavviati", "helper:_restart()"),
    # health and memory
    ("controlla il mio PC", ("system_check", {})),
    ("controllo del sistema per favore", ("system_check", {})),
    ("cosa occupa la RAM?", ("ram_report", {})),
    ("cosa sta occupando la memoria", ("ram_report", {})),
    ("quanta RAM stai usando?", ("ram_report", {})),
    ("quanta memoria è occupata?", ("ram_report", {})),
    ("quali programmi usano la RAM?", ("ram_report", {})),
    ("rapporto della memoria", ("ram_report", {})),
    # answers that need no model (quick_it)
    ("che tempo fa domani a Verona?", "quick:weather"),
    ("domani piove?", "quick:weather"),
    ("meteo Roma", "quick:weather"),
    ("che impegni ho domani?", "quick:agenda"),
    ("cosa ho in calendario", "quick:agenda"),
    ("che promemoria ho?", "quick:reminders"),
    ("imposta un timer di dieci minuti", "quick:timer"),
    ("ricordami tra mezz'ora di chiamare Marco", "quick:remind_in"),
    ("ricordami di chiamare Marco tra 20 minuti", "quick:remind_in"),
    ("ricordami domani alle 8 di prendere il libro", "quick:remind_at"),
    ("ricordami di prendere il libro alle 18:30", "quick:remind_at"),
    ("svegliami alle sette e mezza", "quick:wake"),
    ("metti una sveglia per le 7", "quick:wake"),
    # sites, when no app has the name
    ("apri YouTube", ("open_website", {"url_or_search": "youtube.com"})),
]


@pytest.mark.parametrize("said,expected", TABLE)
def test_italian_instant_routes(it, stubs, said, expected):
    assert route_of(stubs, said) == expected


def test_time_and_date_replies_are_italian(it, stubs):
    for said in ("che ore sono", "che ora è", "che ora e", "dimmi l'ora"):
        out = route_of(stubs, said)
        assert re.match(r"(Sono le \d|È l'una|È mezz)", out), (said, out)
        assert "AM" not in out and "PM" not in out
    out = route_of(stubs, "che giorno è oggi")
    today = datetime.now()
    assert (
        out
        == f"Oggi è {lang._DAYS[today.weekday()]} {today.day} {lang._MONTHS[today.month - 1]} {today.year}."
    )
    assert route_of(stubs, "che data è oggi") == out


def test_english_patterns_stay_active_and_reply_in_italian(it, stubs):
    assert route_of(stubs, "volume up") == VOL
    out = route_of(stubs, "what time is it")
    assert re.match(r"(Sono le \d|È l'una|È mezz)", out), out
    assert route_of(stubs, "what's the date").startswith("Oggi è ")


def test_english_is_unchanged_without_italian(monkeypatch, stubs):
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    assert route_of(stubs, "alza il volume") is None
    assert route_of(stubs, "volume up") == VOL
    assert ultron_brain._instant("t", "what time is it").startswith("It's")


@pytest.mark.parametrize(
    "said,expected",
    [
        ("ehm, alza il volume per favore", VOL),
        ("Ultron, metti in pausa", ("media_control", {"action": "play_pause"})),
        (
            "allora, per piacere, abbassa il volume",
            ("media_control", {"action": "volume_down"}),
        ),
        ("Ultron, ehm, muto", ("media_control", {"action": "mute"})),
        ("per favore, alza il volume", VOL),
        ("ok Ultron blocca il PC per favore.", ("lock_pc", {})),
        ("alza il volume, grazie", VOL),
        ("alza il volume Ultron", VOL),
    ],
)
def test_fillers(it, stubs, said, expected):
    assert route_of(stubs, said) == expected


@pytest.mark.parametrize(
    "said",
    [
        "alza il volume e poi dimmi che tempo fa a Roma",
        "metti il volume al 40 e apri chrome",
        "apri YouTube e metti lo-fi",
        "apri youtube e metti lofi",
        "apri Chrome e cerca gatti",
        "apri la mia posta",
        "scorri giù fino ai commenti",
        "torna indietro alle issue",
        "che ore sono a Londra",
        "metti in pausa e spegni il PC",
        "manda una mail su Gmail",
        "luminosità al 50 e blocca il PC",
    ],
)
def test_cloud_sentence_is_not_instant(it, stubs, said):
    assert ultron_brain._instant("t", said) is None
    assert stubs == []


@pytest.mark.parametrize(
    "said",
    [
        "la sfera di cristallo", "metti la sfera blu", "compra una sfera",
        "apri la sfera", "l'avatar di Marco", "una sfera di vetro",
        "che cos'è la modalità umanoide?", "raccontami dell'umanoide",
        "mostra l'avatar di Marco",
    ],
)  # fmt: skip
def test_humanoid_needs_an_explicit_form(it, stubs, said):
    assert ultron_brain._instant("t", said) is None
    assert stubs == []


@pytest.mark.parametrize(
    "said,on",
    [
        ("forma umanoide", True), ("mostra l'avatar", True), ("modalità avatar", True),
        ("vai in modalità umanoide", True), ("torna normale", False),
        ("torna in sfera", False), ("disattiva la modalità avatar", False),
    ],
)  # fmt: skip
def test_humanoid_explicit_forms(it, stubs, said, on):
    assert route_of(stubs, said) == ("sentinel_mode", {"on": on})


@pytest.mark.parametrize(
    "said",
    [
        "lo stato del tempo", "il risultato della partita", "com'è lo stato delle strade",
        "qual è la percentuale di IVA", "il rapporto tra due numeri",
        "il test di ieri è finito bene?",
    ],
)  # fmt: skip
def test_status_needs_an_explicit_form(it, stubs, said):
    assert ultron_brain._instant("t", said) is None
    assert stubs == []


def test_trailing_ehm_is_a_filler(it, stubs):
    assert route_of(stubs, "alza il volume, ehm") == VOL


def test_questions_about_the_humanoid_go_to_the_model(it, stubs):
    assert ultron_brain._instant("t", "cos'è la modalità umanoide?") is None
    assert ultron_brain._instant("t", "perché la sfera è blu") is None


# -- the Italian twin of every English pattern ---------------------------------------

EN_SAMPLES = [
    "exit pilot mode", "pilot mode", "exit vision mode", "vision mode",
    "forget my voice", "learn my voice", "restart yourself", "system check please",
    "what's using my RAM", "what time is it", "what's the date",
    "set volume to 40%", "volume up", "volume down", "mute", "pause",
    "scroll down", "scroll up", "next tab", "previous tab", "go back",
    "go forward", "next song", "previous song", "brightness 70", "lock my pc",
    "what's on my screen", "humanoid mode", "back to the orb", "open notepad",
]  # fmt: skip

# Constant (name, args) pairs only: the variable parts of an action are not compared.
_VARIABLE = {"level", "name", "question"}


def action_id(patterns, said):
    """(first matching pattern index, comparable id) of what a rule does, using stubs."""
    text = ultron_brain._FILLER.sub("", said.strip())
    for i, (pat, act) in enumerate(patterns):
        m = pat.fullmatch(text)
        if not m:
            continue
        out = act(m)
        if out is None:
            continue
        if isinstance(out, ultron_brain._Local):
            out = out.run()
        if isinstance(out, tuple):
            name, args = out
            return i, (
                name,
                tuple(sorted((k, v) for k, v in args.items() if k not in _VARIABLE)),
            )
        if out.startswith(("It's", "Sono le", "È l'una", "È mezz")):
            return i, ("time",)
        if out.startswith(("Today is", "Oggi è")):
            return i, ("date",)
        return i, ("text", out)
    return -1, None


def test_every_english_pattern_has_an_italian_twin(it, stubs):
    en = [action_id(ultron_brain._INSTANT, s) for s in EN_SAMPLES]
    assert all(i >= 0 for i, _ in en), [s for s, (i, _) in zip(EN_SAMPLES, en) if i < 0]
    assert {i for i, _ in en} == set(range(len(ultron_brain._INSTANT))), (
        "an English pattern has no sample: add one to EN_SAMPLES"
    )
    en_actions = {a for _, a in en}

    rules = instant_it.patterns(ultron_brain)
    extra = ["che ore sono", "che giorno è oggi"]  # answers, not tool calls
    it_ids = [action_id(rules, said) for said in [s for s, _ in TABLE] + extra]
    assert all(i >= 0 for i, _ in it_ids)
    it_actions = {a for _, a in it_ids}
    assert en_actions <= it_actions, en_actions - it_actions
    # and no Italian pattern is dead (shadowed by an earlier one or never exercised)
    assert {i for i, _ in it_ids} == set(range(len(rules))), set(range(len(rules))) - {
        i for i, _ in it_ids
    }


def test_plain_text_rules_change_nothing_on_the_pc(it, stubs):
    """A rule that answers with bare text skips the WhatsApp yes: it may only tell the
    time or the date, or turn something off. Anything else must be a tool or _Local."""
    free = {
        *("helper:_pilot(False)", "helper:_vision(False)"),
        *("quick:weather", "quick:agenda", "quick:reminders"),  # they only read
    }
    clock = ("It's", "Today is", "Sono le", "È ", "Oggi è")
    for rules, samples in (
        (ultron_brain._INSTANT, EN_SAMPLES),
        (instant_it.patterns(ultron_brain), [s for s, _ in TABLE]),
    ):
        for said in samples:
            for pat, act in rules:
                if m := pat.fullmatch(said):
                    out = act(m)
                    if isinstance(out, str):
                        assert out in free or out.startswith(clock), said
                    break


# -- replies of the tools instant commands call ------------------------------------

TOOL_RESULT_SAMPLES = {
    "It's 3:15 PM.": "Sono le 15 e 15.",
    "It's 1:00 AM.": "È l'una.",
    "It's 12:00 PM.": "È mezzogiorno.",
    "It's 12:05 AM.": "È mezzanotte e 5.",
    "Today is Monday, 21 December 2026.": "Oggi è lunedì 21 dicembre 2026.",
    "Today is Sunday, 05 July 2026.": "Oggi è domenica 5 luglio 2026.",
    "Volume set to about 40%.": "Volume impostato al 40%.",
    "Volume set to about 0%.": "Volume impostato allo 0%.",
    "Volume set to about 80%.": "Volume impostato all'80%.",
    "Volume up 10%.": "Volume alzato del 10%.",
    "Volume down 10%.": "Volume abbassato del 10%.",
    "Done: mute.": "Fatto: audio disattivato.",
    "Done: unmute.": "Fatto: audio riattivato.",
    "Done: play pause.": "Fatto: riproduzione o pausa.",
    "Done: next.": "Fatto: brano successivo.",
    "Done: previous.": "Fatto: brano precedente.",
    "Unknown media action foo.": "Azione multimediale sconosciuta: foo.",
    "Brightness set to 50%.": "Luminosità impostata al 50%.",
    "This screen doesn't allow brightness control.": "Questo schermo non permette di regolare la luminosità.",
    "PC locked.": "PC bloccato.",
    "Done.": "Fatto.",
    "I can't see a window for Edge. Is it open?": "Non vedo nessuna finestra per Edge. È aperta?",
    "Opened calc.": "Ho aperto la calcolatrice.",
    "Opened Spotify.": "Ho aperto Spotify.",
    "chrome was already open; I brought it to the front.": "Avevi già aperto chrome: ora in primo piano.",
    "I couldn't find an app called foo on this PC.": "Non trovo nessuna app chiamata foo su questo PC.",
    "I couldn't make out the screen.": "Non sono riuscito a leggere lo schermo.",
    "Switching to my humanoid form.": "Passo alla mia forma umanoide.",
    "Back to the orb.": "Torno alla sfera.",
    "Pilot mode on. Tell me what to do on your PC. Press Esc twice to stop me.": "Modalità pilota attiva. Dimmi cosa fare sul tuo PC. Premi due volte Esc per fermarmi.",
    "Pilot mode off.": "Modalità pilota disattivata.",
    "Pilot mode needs desktop control, which is off or not on Windows here.": "La modalità pilota richiede il controllo del desktop, che qui è disattivato o non è su Windows.",
    "Vision mode on. Show me anything and ask.": "Modalità visione attiva. Mostrami qualcosa e fammi una domanda.",
    "Vision mode off.": "Modalità visione disattivata.",
    "Done. I'll answer any voice again.": "Fatto. Risponderò di nuovo a qualsiasi voce.",
    "I haven't learned your voice yet, so there's nothing to forget.": "Non ho ancora imparato la tua voce, quindi non c'è nulla da dimenticare.",
    "Opening the voice setup. Read each sentence on screen when you're ready.": "Apro la configurazione della voce. Leggi ogni frase sullo schermo quando sei pronto.",
    "Restarting now. I'll be back in a few seconds.": "Mi riavvio ora. Torno tra pochi secondi.",
}  # fmt: skip


@pytest.mark.parametrize("en,want", TOOL_RESULT_SAMPLES.items())
def test_instant_replies_are_italian(it, en, want):
    assert lang.localize(en) == want


def test_replies_untouched_in_english(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    for en in TOOL_RESULT_SAMPLES:
        assert lang.localize(en) == en


def _literal_regex(node: ast.expr) -> list[str]:
    """Regexes for the string a `return` may produce (f-string holes match anything)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [re.escape(node.value)]
    if isinstance(node, ast.JoinedStr):
        return [
            "".join(
                re.escape(p.value) if isinstance(p, ast.Constant) else ".+?"
                for p in node.values
            )
        ]
    if isinstance(node, ast.IfExp):
        return _literal_regex(node.body) + _literal_regex(node.orelse)
    return []


def _walk_returns(nodes):
    for top in nodes:
        for n in ast.walk(top):
            if isinstance(n, ast.Return) and n.value is not None:
                yield from _literal_regex(n.value)


def _tree(name):
    return ast.parse((SERVER / name).read_text(encoding="utf-8"))


def _branch(tree, tool):
    """Bodies of `if name == "<tool>":` (the tool dispatchers)."""
    for n in ast.walk(tree):
        if (
            isinstance(n, ast.If)
            and isinstance(n.test, ast.Compare)
            and isinstance(n.test.left, ast.Name)
            and n.test.left.id == "name"
            and isinstance(n.test.comparators[0], ast.Constant)
            and n.test.comparators[0].value == tool
        ):
            yield from n.body


def _function(tree, fn):
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == fn:
            yield from n.body


def test_every_fixed_result_of_the_instant_tools_has_a_sample():
    """The literal replies of the tools instant commands reach are all in
    TOOL_RESULT_SAMPLES (so a reworded or new reply fails here until it is translated)."""
    at, pc = _tree("assistant_tools.py"), _tree("pc_control.py")
    brain = _tree("ultron_brain.py")
    scopes = [
        *(_branch(at, t) for t in ("media_control", "set_brightness", "lock_pc")),
        _branch(pc, "open_app"),
        _function(_tree("sentinel_mode.py"), "run"),
        _function(_tree("pilot_mode.py"), "set_on"),
        *(
            _function(brain, f)
            for f in ("_vision", "_forget_voice", "_voice_setup", "_pilot", "_restart")
        ),
    ]
    found = [rx for scope in scopes for rx in _walk_returns(list(scope))]
    assert len(found) >= 20  # the walk really found them
    missing = [
        rx for rx in found if not any(re.fullmatch(rx, s) for s in TOOL_RESULT_SAMPLES)
    ]
    assert not missing, missing


def test_italian_patterns_are_built_once():
    assert instant_it.patterns(ultron_brain) is instant_it.patterns(ultron_brain)
