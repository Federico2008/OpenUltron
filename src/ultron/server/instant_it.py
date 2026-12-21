# ruff: noqa: E501
"""Italian instant commands: the twin of ``ultron_brain._INSTANT``.

``patterns(b)`` takes the ultron_brain module so the actions reuse its helpers
(``_pilot``, ``_vision``, ``_restart`` ...) without a circular import. Like the English
list, every pattern is matched against the *whole* sentence (after the filler words are
stripped), so a compound request ("alza il volume e poi dimmi che tempo fa") never
matches and goes to the cloud model. The English list stays active next to this one.

Written to survive what Whisper writes: accents optional ("e"/"è", "piu"/"più",
"giu"/"giù"), "%" / "per cento" / "percento", optional articles.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Callable
from datetime import datetime
from types import ModuleType
from typing import Any

from ultron import lang

Rule = tuple[re.Pattern[str], Callable[[re.Match[str]], Any]]

_A = r"['’]"  # apostrophe, straight or typographic
_ART = r"(?:(?:il|lo|la|i|gli|le|un|una)\s+|l" + _A + r"\s*)?"
_PCT = r"\s*(?:%|per\s*cento|percento)?"
_N = r"(?P<n>\d{1,3})" + _PCT
_POCO = r"(?:\s+un\s+po" + _A + r"?)?"
_NOUN = r"(?:canzone|brano|traccia|video|pezzo)"
_NEXT = r"(?:prossim[ao]|successiv[ao])"
_PREV = r"(?:precedente|di\s+prima|scorsa)"
_THIS = r"(?:questa|questo|la|il|quella|quel)"
_PC = r"(?:pc|computer|portatile|laptop|schermo|sistema)"

# Italian app names -> the alias pc_control knows (open_app).
_APPS = {
    "calcolatrice": "calc",
    "blocco note": "notepad",
    "blocconote": "notepad",
    "esplora file": "explorer",
    "esplora risorse": "explorer",
    "gestione risorse": "explorer",
    "impostazioni": "settings",
    "gestione attività": "task manager",
    "gestione attivita": "task manager",
    "terminale": "terminal",
    "prompt dei comandi": "cmd",
    "pannello di controllo": "control panel",
    "disegno": "paint",
    "paint": "paint",
}


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.I | re.S)


def _time_text(dt: datetime) -> str:
    return lang.clock_text(dt.hour, dt.minute)


def _scroll(m: re.Match[str]) -> tuple[str, dict[str, Any]]:
    down = re.search(r"gi[uù]|basso|scendi", m[0], re.I)
    return ("desktop_keys", {"keys": "pagedown" if down else "pageup", "app": "Edge"})


def _tab(m: re.Match[str]) -> tuple[str, dict[str, Any]]:
    word = (m["w"] or m["w2"]).lower()
    nxt = word.startswith(("pross", "success"))
    return (
        "desktop_keys",
        {"keys": "ctrl+tab" if nxt else "ctrl+shift+tab", "app": "Edge"},
    )


def _history(m: re.Match[str]) -> tuple[str, dict[str, Any]]:
    back = re.search(r"indietro|precedente", m[0], re.I)
    return (
        "desktop_keys",
        {"keys": "alt+left" if back else "alt+right", "app": "Edge"},
    )


def _open_app(m: re.Match[str]) -> tuple[str, dict[str, Any]]:
    key = re.sub(
        r"^(?:app|applicazione|programma)\s+(?:di\s+)?|\s+(?:app|applicazione|programma)$",
        "",
        m["n"].lower().strip(),
    ).strip()
    return ("open_app", {"name": _APPS.get(key, key)})


def _status(m: re.Match[str]) -> tuple[str, dict[str, Any]] | None:
    from ultron.server import self_dev

    if not self_dev.activity():
        return None  # nothing of Ultron's running: "stato" means something else
    report = re.search(
        r"\b(mostra\w*|apri|fammi\s+vedere|show|open)\b.*\b(rapporto|report)\b",
        m[0],
        re.I,
    )
    return ("self_dev", {"action": "report" if report else "status"})


@functools.lru_cache(maxsize=4)
def patterns(b: ModuleType) -> list[Rule]:
    """The Italian rules, in priority order; actions look helpers up on ``b`` at call time.

    Built once per module (cached): do not mutate the returned list."""
    off_verb = (
        r"(?:esci|uscire|chiudi|termina|ferma|finisci|disattiva|spegni|abbandona)"
    )
    on_verb = (
        r"(?:(?:apri|attiva|avvia|inizia)|entra\s+(?:in|nella)|passa\s+(?:a|alla|in)"
        r"|vai\s+(?:in|alla)|metti(?:ti)?\s+in)"
    )
    from_art = r"(?:(?:dal|dalla|dallo|il|la|lo)\s+)?"
    mode = r"(?:(?:la|il)\s+)?modalit[aà]\s+"
    mute_obj = r"(?:l" + _A + r"audio|il\s+suono)"

    def rule(pattern: str, action: Callable[[re.Match[str]], Any]) -> Rule:
        return (_rx(pattern), action)

    return [
        rule(
            rf"{off_verb}\s+{from_art}(?:modalit[aà]\s+)?(?:del\s+)?pilota",
            lambda m: b._pilot(False),
        ),
        rule(
            rf"(?:{on_verb}\s+)?{mode}pilota",
            lambda m: b._Local("pilot_on", lambda: b._pilot(True)),
        ),
        rule(
            rf"{off_verb}\s+{from_art}modalit[aà]\s+(?:visione|telecamera|video|fotocamera)",
            lambda m: b._vision(False),
        ),
        rule(
            rf"(?:{on_verb}\s+)?{mode}(?:visione|telecamera|video|fotocamera)",
            lambda m: b._Local("vision_on", lambda: b._vision(True)),
        ),
        rule(
            r"(?:dimentica|cancella|resetta|elimina|azzera)\s+(?:la\s+)?mia\s+voce",
            lambda m: b._Local("forget_voice", lambda: b._forget_voice()),
        ),
        rule(
            r"(?:impara|memorizza|registra|ricorda|allena|configura|imposta)\s+"
            r"(?:a\s+riconoscere\s+)?(?:la\s+)?mia\s+voce",
            lambda m: b._Local("voice_setup", lambda: b._voice_setup()),
        ),
        rule(
            r"riavviati|riavvia\s+(?:ultron|te\s+stess[oa])|ricaricati"
            r"|ricarica\s+te\s+stess[oa]",
            lambda m: b._Local("restart", lambda: b._restart()),
        ),
        rule(  # "quali test eseguiresti su te stesso?": describe them, don't start them
            r"(?!.*\b(avanzamento|progress\w*|stato|risultat\w*|rapporto|report|percentuale)\b)"
            r"(?=.*\b(quali|quale|cosa|elenca|elenco|spiega|descrivi)\b)"
            r"(?=.*\b(test|regressione|controlli)\b).{5,300}",
            lambda m: ("self_dev", {"action": "list"}),
        ),
        rule(  # "controllo del sistema", "controlla il mio PC", "diagnostica il computer"
            r"(?:(?:fammi|fai|esegui|avvia|lancia)\s+(?:un|una|il|la|lo)?\s*)?"
            r"(?:(?:controllo|diagnostica|scansione|analisi|verifica|check)\s+(?:del\s+|dello\s+)?"
            r"(?:mio\s+|tuo\s+)?(?:sistema|pc|computer|portatile|laptop|hardware)"
            r"|(?:controlla|verifica|analizza|diagnostica|scansiona|testa)\s+"
            r"(?:il\s+|la\s+|lo\s+)?(?:mio\s+|mia\s+|tuo\s+)?"
            r"(?:sistema|pc|computer|portatile|laptop|hardware)(?:\s+(?:intero|completo))?"
            r"|(?:salute|stato)\s+del\s+(?:mio\s+)?(?:pc|computer|sistema))"
            r"(?:\s+(?:per\s+favore|ora|adesso|per\s+me))?",
            lambda m: ("self_dev", {"action": "syscheck"}),
        ),
        rule(  # "a che punto siamo?", "il test è finito?", "mostrami il rapporto"
            r"a\s+che\s+punto\s+(?:sei|siamo|[eè]\s+(?:il\s+lavoro|l"
            + _A
            + r"aggiornamento|il\s+test))"
            r"|(?:qual\s+[eè]\s+)?lo\s+stato\s+(?:del\s+lavoro|dell"
            + _A
            + r"aggiornamento"
            r"|di\s+self.?dev|del\s+test|dei\s+test)"
            r"|come\s+va\s+(?:il\s+lavoro|l" + _A + r"aggiornamento)"
            r"|(?:il\s+)?test\s+[eè]\s+(?:finito|terminato)"
            r"|(?:qual\s+[eè]\s+)?l" + _A + r"avanzamento(?:\s+del\s+(?:lavoro|test))?"
            r"|(?:mostra\w*|apri|fammi\s+vedere)\s+(?:il\s+)?(?:rapporto|report)"
            r"(?:\s+del\s+(?:lavoro|test))?"
            r"(?:\s+(?:per\s+favore|ora|adesso))?\??",
            _status,
        ),
        rule(  # "esegui un test su te stesso"
            r"(?=.*\b(test|regressione|collaudo|autotest)\b)"
            r"(?=.*\b(te\s+stess[oa]|su\s+di\s+te|il\s+tuo\s+codice|tuo\s+codice)\b).{5,300}",
            lambda m: ("self_dev", {"action": "test"}),
        ),
        rule(  # "Ultron, voglio questa funzione dentro di te: ..."
            r"(?=.*\b(dentro\s+di\s+te|dentro\s+te|in\s+te\s+stess[oa]|(?:a|su|per)\s+te\s+stess[oa]"
            r"|il\s+tuo\s+codice|migliorati|modificati|(?:la\s+)?(?:tua\s+)?(?:app\s+desktop"
            r"|interfaccia|hud))\b)"
            r"(?=.*\b(voglio|aggiungi|aggiungere|costruisci|crea|dammi|implementa"
            r"|funzionalit[aà]|cambia|modifica)\b).{10,500}",
            lambda m: ("self_dev", {"action": "start", "request": m.group(0)}),
        ),
        rule(
            # not plain "vai"/"procedi": those answer other questions while a plan waits
            r"(?:s[iì],?\s+)?(?:vai\s+con(?:\s+il)?\s+codice|vai\s+col\s+codice|costruiscilo"
            r"|(?:inizia|comincia)\s+a\s+programmare)"
            r"(?:\s+pure)?",
            lambda m: b._self_dev_go(m),
        ),
        rule(
            r"(?:s[iì],?\s+)?(?:applica|installa|integra|unisci)(?:lo|la)"
            r"(?:\s+(?:ora|adesso))?"
            r"|(?:s[iì],?\s+)?(?:applica|installa|integra|unisci)\s+(?:la\s+modifica|le\s+modifiche"
            r"|quella\s+modifica|il\s+cambiamento)(?:\s+(?:ora|adesso))?",
            lambda m: ("self_dev", {"action": "apply"}),
        ),
        rule(
            r"(?:ferma|annulla|interrompi|stoppa)\s+(?:la\s+programmazione|il\s+codice"
            r"|la\s+modifica(?:\s+(?:del|al)\s+codice)?|il\s+self.?dev|lo\s+sviluppo)",
            lambda m: ("self_dev", {"action": "stop"}),
        ),
        rule(
            r"come\s+(?:va|sta\s+andando|procede)\s+(?:la\s+programmazione|il\s+codice"
            r"|la\s+modifica|il\s+self.?dev|lo\s+sviluppo)\??",
            lambda m: ("self_dev", {"action": "status"}),
        ),
        rule(
            r"(?:che|quale)\s+or[ae]\s+(?:sono|[eè])(?:\s+(?:adesso|ora))?"
            r"|che\s+ora|(?:(?:mi\s+)?(?:dici|dimmi)\s+|qual\s+[eè]\s+)l"
            + _A
            + r"ora(?:\s+esatta)?"
            r"|l" + _A + r"ora(?:\s+esatta)?",
            lambda m: _time_text(datetime.now()),
        ),
        rule(
            r"che\s+(?:giorno|data)\s+[eè](?:\s+oggi)?|qual\s+[eè]\s+la\s+data(?:\s+di\s+oggi)?"
            r"|la\s+data(?:\s+di\s+oggi)?|che\s+giorno\s+della\s+settimana\s+[eè]\s+oggi"
            r"|quanti\s+ne\s+abbiamo(?:\s+oggi)?",
            lambda m: lang.date_text(datetime.now()),
        ),
        rule(
            rf"(?:(?:imposta|metti|porta|regola)\s+)?(?:il\s+)?volume\s+(?:(?:a|al|su|allo)\s*)?{_N}",
            lambda m: ("media_control", {"action": "set_volume", "level": int(m["n"])}),
        ),
        rule(
            rf"(?:alza|aumenta|incrementa|innalza){_POCO}\s+(?:il\s+)?volume{_POCO}"
            r"|(?:il\s+)?volume\s+(?:pi[uù]\s+alto|su)|pi[uù]\s+volume"
            r"|metti\s+(?:il\s+)?volume\s+pi[uù]\s+alto",
            lambda m: ("media_control", {"action": "volume_up"}),
        ),
        rule(
            rf"(?:abbassa|diminuisci|riduci|calma){_POCO}\s+(?:il\s+)?volume{_POCO}"
            r"|(?:il\s+)?volume\s+(?:pi[uù]\s+basso|gi[uù])|meno\s+volume"
            r"|metti\s+(?:il\s+)?volume\s+pi[uù]\s+basso",
            lambda m: ("media_control", {"action": "volume_down"}),
        ),
        rule(
            r"muto|muta|silenzia(?:\s+(?:il\s+)?(?:pc|computer|audio|suono))?"
            rf"|(?:attiva|disattiva|metti|togli|togliere|riattiva)\s+(?:il\s+)?(?:muto|silenzioso)"
            rf"|(?:togli|spegni|disattiva|attiva|riattiva|ripristina)\s+{mute_obj}",
            lambda m: ("media_control", {"action": "mute"}),
        ),
        rule(  # The media key also pauses a web video with sound.
            r"(?:(?:pausa|metti\s+(?:in\s+)?pausa|riprendi|riproduci|play|pause)"
            r"(?:\s+(?:la|il|lo)\s+(?:musica|canzone|brano|video|reel|riproduzione|film))?"
            r"(?:\s+(?:ancora|di\s+nuovo))?"
            r"|(?:continua|fai\s+partire|ferma|stoppa|interrompi)\s+(?:la|il|lo)\s+"
            r"(?:musica|canzone|brano|video|reel|riproduzione|film))",
            lambda m: ("media_control", {"action": "play_pause"}),
        ),
        rule(  # A plain scroll needs no model round; "scorri fino ai commenti" goes to the cloud.
            r"(?:(?:scorri|vai|spostati)(?:\s+la\s+pagina)?\s+"
            r"(?:gi[uù]|su|in\s+basso|in\s+alto|verso\s+il\s+basso|verso\s+l"
            + _A
            + r"alto)"
            r"|scendi|sali|pagina\s+(?:gi[uù]|su))"
            r"(?:\s+un\s+po" + _A + r"?|\s+un\s+pochino|\s+ancora|\s+di\s+pi[uù])?",
            _scroll,
        ),
        rule(
            r"(?:(?:passa|vai|cambia|spostati)\s+(?:alla|sulla|a)\s+)?(?:la\s+)?"
            r"(?:(?P<w>prossima|successiva|precedente)\s+(?:scheda|tab)"
            r"|(?:scheda|tab)\s+(?P<w2>successiva|precedente|prossima))",
            _tab,
        ),
        rule(
            r"(?:vai|torna)\s+indietro(?:\s+(?:di\s+)?una\s+pagina)?|vai\s+avanti"
            r"|(?:avanti|indietro)\s+di\s+una\s+pagina|pagina\s+(?:precedente|successiva)"
            r"|torna\s+alla\s+pagina\s+precedente",
            _history,
        ),
        rule(
            rf"(?:(?:passa|vai|salta)\s+(?:alla|al)\s+|metti\s+)?(?:la\s+|il\s+)?"
            rf"(?:{_NEXT}\s+{_NOUN}|{_NOUN}\s+{_NEXT})"
            rf"|(?:passa|vai|salta)\s+(?:alla|al)\s+{_NEXT}"
            rf"|salta(?:\s+{_THIS}\s+{_NOUN})?",
            lambda m: ("media_control", {"action": "next"}),
        ),
        rule(
            rf"(?:(?:torna|vai|passa|ritorna)\s+(?:alla|al)\s+|metti\s+)?(?:la\s+|il\s+)?"
            rf"(?:(?:{_NOUN})\s+{_PREV}|{_PREV}\s+{_NOUN})"
            rf"|(?:torna|vai|ritorna)\s+(?:alla|al)\s+{_PREV}",
            lambda m: ("media_control", {"action": "previous"}),
        ),
        rule(
            r"(?:(?:imposta|metti|porta|regola)\s+)?(?:la\s+)?luminosit[aà]"
            rf"(?:\s+dello\s+schermo)?(?:\s+(?:a|al|su|allo))?\s+{_N}",
            lambda m: ("set_brightness", {"level": int(m["n"])}),
        ),
        rule(
            rf"blocca\s+(?:il\s+|lo\s+|la\s+)?(?:mio\s+|mia\s+)?{_PC}"
            r"|blocco\s+(?:del\s+)?(?:pc|computer|schermo)|metti\s+in\s+blocco\s+(?:il\s+)?(?:pc|computer)",
            lambda m: ("lock_pc", {}),
        ),
        rule(
            r"(?:(?:cosa|che\s+cosa)\s+(?:c"
            + _A
            + r"[eè]|vedi)\s+(?:sul|sullo)\s+(?:mio\s+)?schermo"
            r"|(?:descrivi|leggi|guarda|controlla|analizza)\s+(?:il\s+|lo\s+)?(?:mio\s+|questo\s+)?schermo"
            r"|(?:cosa|che\s+cosa)\s+sto\s+(?:guardando|vedendo))"
            r"(?:\s+(?:adesso|ora|in\s+questo\s+momento))?",
            lambda m: ("read_screen", {"question": "Che cosa c'è su questo schermo?"}),
        ),
        rule(  # explicit whole-sentence forms only ("la sfera di cristallo" is not a command)
            r"(?:esci|uscire|chiudi|disattiva|spegni|ferma|termina)\s+(?:dalla\s+|la\s+)?"
            r"modalit[aà]\s+(?:umanoide|avatar|sentinella|ologramma)"
            r"|(?:disattiva|nascondi|chiudi)\s+l" + _A + r"(?:avatar|ologramma)"
            r"|torna\s+(?:alla|in|a)\s+(?:sfera|modalit[aà]\s+sfera)|torna\s+normale"
            r"|(?:rimetti|rimettimi)\s+la\s+sfera",
            lambda m: ("sentinel_mode", {"on": False}),
        ),
        rule(
            r"(?:(?:attiva|avvia|apri|passa\s+(?:a|alla|in)|vai\s+(?:in|alla)"
            r"|entra\s+(?:in|nella)|metti(?:ti)?\s+in)\s+)?(?:la\s+)?modalit[aà]\s+"
            r"(?:umanoide|avatar|sentinella|ologramma)"
            r"|(?:mostra|mostrami|attiva)\s+l" + _A + r"(?:avatar|ologramma)"
            r"|(?:(?:passa|cambia)\s+(?:a|alla|in)\s+)?(?:la\s+)?(?:forma|versione)\s+"
            r"(?:umanoide|umana)",
            lambda m: ("sentinel_mode", {"on": True}),
        ),
        rule(
            r"(?:apri|avvia|lancia|esegui)\s+"
            + _ART
            + r"(?P<n>[a-z0-9][a-z0-9 àèéìòù]{1,30})",
            _open_app,
        ),
    ]
