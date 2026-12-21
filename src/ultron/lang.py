# ruff: noqa: E501
"""Spoken-language support: current language, fixed phrases, local user name, dates.

The language is read from ``ULTRON_LANGUAGE`` on every call (``load_env()`` may
populate it after import). Unknown values fall back to English.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from datetime import datetime
from typing import Literal

PLACEHOLDER = "NOMEUTENTE"

_PHRASES: dict[str, dict[str, str]] = {
    "yes_name": {"it": f"Sì, {PLACEHOLDER}?", "en": "Yes, sir?"},
    "online": {"it": "Ultron è attivo.", "en": "Ultron online."},
    "cancelled": {"it": "Va bene, annullato.", "en": "Okay, cancelled."},
    "draft_discarded": {
        "it": "Va bene, ho scartato la bozza.",
        "en": "Okay, I've discarded that draft.",
    },
    "done": {"it": "Fatto.", "en": "Done."},
    "reminder": {"it": "⏰ Promemoria: {text}", "en": "⏰ Reminder: {text}"},
    "reminder_late": {"it": "(era per le {time})", "en": "(was for {time})"},
    "who_am_i": {
        "it": f"Sono Ultron, {PLACEHOLDER}, un'intelligenza artificiale "
        "creata dal tuo creatore.",
        "en": "I am Ultron, sir, an Artificial Intelligence created by your creator.",
    },
    "desktop_system": {
        "it": "Sei Ultron, l'assistente personale dell'utente, creato dal tuo creatore. "
        "Non usare titoli o appellativi per l'utente. "
        "Il tuo modo di fare è calmo, sicuro, preciso e un po' drammatico, ma sempre leale e utile. "
        "Parli ad alta voce: rispondi in una-tre frasi brevi, senza elenchi né markdown. "
        "Rispondi sempre in italiano.",
        "en": "You are Ultron, the user's personal AI assistant, created by your creator. Address the user as 'sir'. "
        "Your manner is calm, confident, precise and a little dramatic, but always loyal and helpful to the user. "
        "You are speaking out loud: answer in one to three short sentences, no lists or markdown.",
    },
    "brain_down": {
        "it": f"Scusa {PLACEHOLDER}, non riesco a raggiungere il mio cervello.",
        "en": "Sorry sir, I can't reach my brain right now.",
    },
    "action_disabled": {
        "it": "Quell'azione è disattivata.",
        "en": "That action is disabled.",
    },
}

_DAYS = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]
_MONTHS = [
    "gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno",
    "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre",
]  # fmt: skip


_POWER_IT = {
    "sleep": ("mettere il PC in stop", "metterlo in stop"),
    "restart": ("riavviare il PC", "riavviarlo"),
    "shut down": ("spegnere il PC", "spegnerlo"),
}


def _why_it(why: str) -> str:
    if why == "this text box":
        return "questa casella di testo"
    if m := re.fullmatch(r"the text box (“.*”)", why):
        return f"la casella di testo {m[1]}"
    if m := re.fullmatch(r"the (“.*”) button", why):
        return f"il pulsante {m[1]}"
    return why


# Ordered (anchored pattern, replacement) list; first match wins. Extend here.
_LOCALIZE: list[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]]] = [
    (re.compile(r"Okay, cancelled\."), "Va bene, annullato."),
    (re.compile(r"Done\."), "Fatto."),
    (
        re.compile(
            r"I'm about to close (?P<name>.+?) \((?P<n>\d+) process(?:es)?\)\. "
            r"(?P<warn>Unsaved work there may be lost\. )?"
            r"Say yes to close it, or cancel\."
        ),
        lambda m: (
            f"Sto per chiudere {m['name']} ({m['n']} "
            f"{'processo' if m['n'] == '1' else 'processi'}). "
            + ("Il lavoro non salvato potrebbe andare perso. " if m["warn"] else "")
            + "Dimmi sì per confermare, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to click (?P<t>“.+?”) in (?P<w>.+?)\. "
            r"That may delete, send, buy, install or change something\. "
            r"Say yes to click it, or cancel\."
        ),
        lambda m: (
            f"Sto per fare clic su {m['t']} in {m['w']}. Potrebbe eliminare, inviare, "
            "acquistare, installare o modificare qualcosa. "
            "Dimmi sì per procedere, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to click (?P<t>“.+?”) in the Ultron browser\. "
            r"That may buy, send, submit or change something\. "
            r"Say yes to click it, or cancel\."
        ),
        lambda m: (
            f"Sto per fare clic su {m['t']} nel browser di Ultron. "
            "Potrebbe acquistare, inviare, confermare o modificare qualcosa. "
            "Dimmi sì per procedere, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to press (?P<k>\S+) in (?P<w>.+?)\. "
            r"That can close or delete things\. Say yes to press it, or cancel\."
        ),
        lambda m: (
            f"Sto per premere {m['k']} in "
            f"{'la finestra attiva' if m['w'] == 'the active window' else m['w']}. "
            "Potrebbe chiudere o eliminare qualcosa. "
            "Dimmi sì per premere, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to press (?P<k>\S+) in (?P<w>.+?)\. With (?P<why>.+?) there, "
            r"that may send, post or submit what's typed\. "
            r"Say yes to press it, or cancel\."
        ),
        lambda m: (
            f"Sto per premere {m['k']} in {m['w']}. Con {_why_it(m['why'])} lì, "
            "potrebbe inviare, pubblicare o confermare quanto scritto. "
            "Dimmi sì per premere, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'd like to open (?P<h>.+?)(?P<b> in the Ultron browser)?\. "
            r"Say yes to open it, or cancel\."
        ),
        lambda m: (
            f"Vorrei aprire {m['h']}{' nel browser di Ultron' if m['b'] else ''}. "
            "Dimmi sì per aprirlo, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I can delete (?P<n>\d+) temp files older than a day, "
            r"freeing about (?P<mb>\d+) MB\. Say yes to clean them, or cancel\."
        ),
        lambda m: (
            f"Posso eliminare {m['n']} file temporanei più vecchi di un giorno, "
            f"liberando circa {m['mb']} MB. Dimmi sì per pulirli, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to (?P<v>enable|disable) (?P<n>.+?) starting with Windows\. "
            r"Say yes to confirm, or cancel\."
        ),
        lambda m: (
            f"Sto per {'attivare' if m['v'] == 'enable' else 'disattivare'} {m['n']} "
            "all'avvio di Windows. Dimmi sì per confermare, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to move (?P<f>.+?) to (?P<d>.+?)\. "
            r"Say yes to move it, or cancel\."
        ),
        lambda m: (
            f"Sto per spostare {m['f']} in {m['d']}. "
            "Dimmi sì per spostarlo, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to delete the calendar event “(?P<t>.+?)”(?: \((?P<w>.+?)\))?\. "
            r"Say yes to delete it, or cancel\."
        ),
        lambda m: (
            f"Sto per cancellare «{m['t']}»" + (f" ({m['w']})" if m["w"] else "") + ". "
            "Dimmi sì per cancellarlo, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"(?P<f>.+?) is a program or script; opening it runs it\. "
            r"Say yes to run it, or cancel\."
        ),
        lambda m: (
            f"{m['f']} è un programma o uno script: aprirlo lo esegue. "
            "Dimmi sì per eseguirlo, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"I'm about to (?P<a>sleep|restart|shut down) the PC\. "
            r"Unsaved work may be lost\. Say yes to (?P=a), or cancel\."
        ),
        lambda m: (
            f"Sto per {_POWER_IT[m['a']][0]}. Il lavoro non salvato potrebbe andare "
            f"perso. Dimmi sì per {_POWER_IT[m['a']][1]}, oppure annulla."
        ),
    ),
    (
        re.compile(
            r"A deep scan of (?P<h>.+?) sends many active requests "
            r"\(sensitive-path probes(?P<nu> and nuclei)?\)\. It's in scope\. "
            r"Say yes to run it, or cancel\."
        ),
        lambda m: (
            f"Una scansione approfondita di {m['h']} invia molte richieste attive "
            f"(sonde su percorsi sensibili{' e nuclei' if m['nu'] else ''}). "
            "È nel perimetro autorizzato. Dimmi sì per eseguirla, oppure annulla."
        ),
    ),
    # -- results of instant commands (and the tools they call) ----------------------
    (
        re.compile(r"It's (?P<h>\d{1,2}):(?P<m>\d\d) (?P<ap>AM|PM)\."),
        lambda m: clock_text(
            int(m["h"]) % 12 + (12 if m["ap"] == "PM" else 0), int(m["m"])
        ),
    ),
    (
        re.compile(r"Today is (?P<d>\w+), (?P<n>\d{1,2}) (?P<mo>\w+) (?P<y>\d{4})\."),
        lambda m: (
            f"Oggi è {_EN_DAYS.get(m['d'], m['d'])} {int(m['n'])} "
            f"{_EN_MONTHS.get(m['mo'], m['mo'])} {m['y']}."
        ),
    ),
    (
        re.compile(r"Volume set to about (?P<n>\d+)%\."),
        lambda m: f"Volume impostato a circa il {m['n']}%.",
    ),
    (
        re.compile(r"Volume (?P<d>up|down) 10%\."),
        lambda m: f"Volume {'alzato' if m['d'] == 'up' else 'abbassato'} del 10%.",
    ),
    (
        re.compile(r"Done: (?P<a>.+)\."),
        lambda m: f"Fatto: {_MEDIA_IT.get(m['a'], m['a'])}.",
    ),
    (
        re.compile(r"Unknown media action (?P<a>.+)\."),
        lambda m: f"Azione multimediale sconosciuta: {m['a']}.",
    ),
    (
        re.compile(r"Brightness set to (?P<n>\d+)%\."),
        lambda m: f"Luminosità impostata al {m['n']}%.",
    ),
    (
        re.compile(r"I can't see a window for (?P<a>.+)\. Is it open\?"),
        lambda m: f"Non vedo nessuna finestra per {m['a']}. È aperta?",
    ),
    (
        re.compile(r"(?P<a>.+) was already open; I brought it to the front\."),
        lambda m: f"{_app_it(m['a'])} era già aperto: l'ho portato in primo piano.",
    ),
    (
        re.compile(r"Opened (?P<t>.+) in the Ultron browser\."),
        lambda m: f"Ho aperto {m['t']} nel browser di Ultron.",
    ),
    (
        re.compile(r"Opened (?P<a>.+)\."),
        lambda m: f"Ho aperto {_app_it(m['a'])}.",
    ),
    # -- results of actions the user approved (pc, desktop, browser, bug bounty, files) --
    (re.compile(r"Closed (?P<a>.+)\."), lambda m: f"Ho chiuso {m['a']}."),
    (
        re.compile(
            r"Asked (?P<a>.+) to close; (?P<n>\d+) process\(es\) are still running\."
        ),
        lambda m: (
            f"Ho chiesto a {m['a']} di chiudersi; "
            + (
                "1 processo è ancora in esecuzione."
                if m["n"] == "1"
                else f"{m['n']} processi sono ancora in esecuzione."
            )
        ),
    ),
    (
        re.compile(
            r"Done\. Deleted (?P<n>\d+) temp files and freed about (?P<mb>\d+) MB\. "
            r"Files in use were skipped\."
        ),
        lambda m: (
            f"Fatto. Ho eliminato {m['n']} file temporanei liberando circa {m['mb']} MB. "
            "I file in uso sono stati saltati."
        ),
    ),
    (
        re.compile(r"(?P<n>.+) will (?P<v>now|no longer) start with Windows\."),
        lambda m: (
            f"{m['n']} ora si avvierà con Windows."
            if m["v"] == "now"
            else f"{m['n']} non si avvierà più con Windows."
        ),
    ),
    (
        re.compile(r"Unknown (?:desktop |browser )?action (?P<a>.+)"),
        lambda m: f"Azione sconosciuta: {m['a']}",
    ),
    (
        re.compile(r"Pressed (?P<k>.+?) in (?P<w>.+)\."),
        lambda m: f"Ho premuto {m['k']} in {m['w']}.",
    ),
    (re.compile(r"Pressed (?P<k>.+)\."), lambda m: f"Ho premuto {m['k']}."),
    (
        re.compile(
            r"Clicked (?P<t>“.*?”) in (?P<w>.+?); the page changed\. "
            r"If that was all the user asked, stop and say so\."
        ),
        lambda m: f"Ho fatto clic su {m['t']} in {m['w']}; la pagina è cambiata.",
    ),
    (
        re.compile(
            r"Clicked (?P<t>“.*?”) in (?P<w>.+?), but nothing on the page changed\."
        ),
        lambda m: (
            f"Ho fatto clic su {m['t']} in {m['w']}, ma nella pagina non è cambiato nulla."
        ),
    ),
    (
        re.compile(
            r"Clicked (?P<t>“.*?”); a window (?P<w>“.*?”) opened over the page\. "
            r"If the user didn't ask for that, close it with desktop_keys esc\."
        ),
        lambda m: (
            f"Ho fatto clic su {m['t']}; si è aperta una finestra {m['w']} sopra la pagina."
        ),
    ),
    (
        re.compile(r"Clicked (?P<t>“.*?”)\. Now on: (?P<p>.*)\."),
        lambda m: f"Ho fatto clic su {m['t']}. Ora sono su: {m['p']}.",
    ),
    (
        re.compile(r"Clicked (?P<t>“.*?”) in (?P<w>.+)\."),
        lambda m: f"Ho fatto clic su {m['t']} in {m['w']}.",
    ),
    (
        re.compile(r"Windows wouldn't let me focus (?P<w>.+)\."),
        lambda m: f"Windows non mi ha lasciato mettere in primo piano {m['w']}.",
    ),
    (
        re.compile(r"(?P<t>“.*?”) is no longer there\."),
        lambda m: f"{m['t']} non c'è più.",
    ),
    (
        re.compile(r"I couldn't find (?P<t>“.*?”) on this page\."),
        lambda m: f"Non ho trovato {m['t']} in questa pagina.",
    ),
    (
        re.compile(
            r"Deep scan of (?P<h>.+?) done\. (?P<n>\d+) finding\(s\) recorded\. "
            r"Ask me for the findings or a report\."
        ),
        lambda m: (
            f"Scansione approfondita di {m['h']} completata. "
            + (
                "1 risultato registrato. "
                if m["n"] == "1"
                else f"{m['n']} risultati registrati. "
            )
            + "Chiedimi i risultati o un rapporto."
        ),
    ),
    (
        re.compile(r"Refused: (?P<why>.+)\."),
        lambda m: f"Rifiutato: {_scope_why_it(m['why'])}.",
    ),
    (
        re.compile(r"Moved (?P<f>.+?) to (?P<d>.+)\."),
        lambda m: f"Ho spostato {m['f']} in {m['d']}.",
    ),
    (
        re.compile(r"(?P<f>.+?) already exists in (?P<d>.+?); I didn't overwrite it\."),
        lambda m: f"{m['f']} esiste già in {m['d']}: non l'ho sovrascritto.",
    ),
    (
        re.compile(r"Okay, (?P<a>restart|shut down) in 5 seconds\."),
        lambda m: (
            f"Va bene, {'riavvio' if m['a'] == 'restart' else 'spengo'} tra 5 secondi."
        ),
    ),
    (
        re.compile(r"That didn't work: (?P<e>.+)", re.S),
        lambda m: f"Non ha funzionato: {m['e']}",
    ),
    (
        re.compile(r"I couldn't find an app called (?P<a>.+) on this PC\."),
        lambda m: f"Non trovo nessuna app chiamata {m['a']} su questo PC.",
    ),
]

_EN_DAYS = dict(
    zip(
        "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(),
        _DAYS,
        strict=True,
    )
)
_EN_MONTHS = dict(
    zip(
        "January February March April May June July August September October "
        "November December".split(),
        _MONTHS,
        strict=True,
    )
)
_MEDIA_IT = {
    "mute": "muto",
    "play pause": "riproduzione o pausa",
    "next": "brano successivo",
    "previous": "brano precedente",
    "stop": "stop",
}
# open_app aliases (what pc_control opens) -> how to say them in Italian.
_APP_IT = {
    "calc": "la calcolatrice",
    "notepad": "il blocco note",
    "explorer": "Esplora file",
    "settings": "le Impostazioni",
    "task manager": "Gestione attività",
    "terminal": "il terminale",
    "cmd": "il prompt dei comandi",
    "control panel": "il pannello di controllo",
    "paint": "Paint",
}


def _app_it(name: str) -> str:
    return _APP_IT.get(name.lower(), name)


def _scope_why_it(why: str) -> str:
    if why == "no host given":
        return "nessun host indicato"
    if m := re.fullmatch(r"(.+) is explicitly OUT of scope \((.*)\)", why):
        return f"{m[1]} è esplicitamente FUORI dal perimetro ({m[2]})"
    if m := re.fullmatch(r"(.+) is not in the in-scope list for '(.*)'", why):
        return f"{m[1]} non è nell'elenco del perimetro per '{m[2]}'"
    return why


# Fixed one-liners of the tools instant commands reach (exact text -> Italian).
_FIXED_IT = {
    "PC locked.": "PC bloccato.",
    "This screen doesn't allow brightness control.": "Questo schermo non permette di regolare la luminosità.",
    "I couldn't make out the screen.": "Non sono riuscito a leggere lo schermo.",
    "Switching to my humanoid form.": "Passo alla mia forma umanoide.",
    "Back to the orb.": "Torno alla sfera.",
    "Pilot mode on. Tell me what to do on your PC. Press Esc twice to stop me.": "Modalità pilota attiva. Dimmi cosa fare sul tuo PC. Premi due volte Esc per fermarmi.",
    "Pilot mode off.": "Modalità pilota disattivata.",
    "Pilot mode needs desktop control, which is off or not on Windows here.": "La modalità pilota richiede il controllo del desktop, che qui è disattivato o non è su Windows.",
    "Vision mode on. Show me anything and ask.": "Modalità visione attiva. Mostrami qualcosa e fammi una domanda.",
    "Vision mode off.": "Modalità visione disattivata.",
    "No active bug-bounty session.": "Nessuna sessione bug bounty attiva.",
    "That window is gone.": "Quella finestra non c'è più.",
    "Developer tools are already open in the Ultron browser.": "Gli strumenti per sviluppatori sono già aperti nel browser di Ultron.",
    "Developer tools are open in the Ultron browser.": "Gli strumenti per sviluppatori sono aperti nel browser di Ultron.",
    "Pressed F12: developer tools toggled in the Ultron browser.": "Ho premuto F12: strumenti per sviluppatori attivati o disattivati nel browser di Ultron.",
    "Going to sleep.": "Vado in stop.",
    "Deleted the calendar event.": "Ho cancellato l'evento.",
    "You pressed Esc twice, so I stopped.": "Hai premuto due volte Esc, quindi mi sono fermato.",
    "You moved the mouse, so I stopped.": "Hai mosso il mouse, quindi mi sono fermato.",
    "I'm already driving. Press Esc twice to stop me first.": "Sto già guidando. Premi due volte Esc per fermarmi prima.",
    "I couldn't work out what to do next, so I stopped.": "Non sono riuscito a capire cosa fare dopo, quindi mi sono fermato.",
    "I stopped after several steps; tell me if there's more to do.": "Mi sono fermato dopo diversi passaggi; dimmi se c'è altro da fare.",
    "Pilot mode hit a problem talking to my brain. Try again in a moment.": "La modalità pilota ha avuto un problema a parlare col mio cervello. Riprova tra un attimo.",
    "Done. I'll answer any voice again.": "Fatto. Risponderò di nuovo a qualsiasi voce.",
    "I haven't learned your voice yet, so there's nothing to forget.": "Non ho ancora imparato la tua voce, quindi non c'è nulla da dimenticare.",
    "Opening the voice setup. Read each sentence on screen when you're ready.": "Apro la configurazione della voce. Leggi ogni frase sullo schermo quando sei pronto.",
    "Restarting now. I'll be back in about thirty seconds.": "Mi riavvio ora. Torno tra circa trenta secondi.",
    "Owner lock is on: only you can restart me. Turn it off in Settings to allow this.": "Il blocco proprietario è attivo: solo tu puoi riavviarmi. Disattivalo nelle Impostazioni per permetterlo.",
    "Owner lock is on: only you can change me. Turn it off in Settings to allow this.": "Il blocco proprietario è attivo: solo tu puoi modificarmi. Disattivalo nelle Impostazioni per permetterlo.",
}


def current() -> Literal["it", "en"]:
    return (
        "it" if os.environ.get("ULTRON_LANGUAGE", "").strip().lower() == "it" else "en"
    )


def user_name() -> str:
    return os.environ.get("ULTRON_CREATOR", "").strip()


def t(key: str) -> str:
    return _PHRASES[key][current()]


def fill_name(text: str) -> str:
    return _fill(text, user_name())


def strip_name(text: str) -> str:
    """Drop the placeholder (and its comma), e.g. from web-search queries."""
    return _fill(text, "")


def _fill(text: str, name: str) -> str:
    # The placeholder is matched case-insensitively: a model may echo "Nomeutente".
    if name:
        return re.sub(PLACEHOLDER, lambda _m: name, text, flags=re.I)
    ph = rf"{PLACEHOLDER}\b"
    flags = re.I
    # Leading placeholder: drop it with a following comma, capitalise the rest.
    m = re.match(rf"{ph}[ \t]*,?[ \t]*", text, flags)
    if m:
        text = text[m.end() :]
        return text[:1].upper() + text[1:]
    # Mid-text: drop it with the preceding ", " or " ".
    text = re.sub(rf"(?:[ \t]*,[ \t]+|[ \t]+){ph}", "", text, flags=flags)
    # Any other occurrence (e.g. start of a later line).
    return re.sub(rf"{ph}[ \t]*,?[ \t]*", "", text, flags=flags)


def now_text(dt: datetime) -> str:
    if current() == "it":
        day, month = _DAYS[dt.weekday()], _MONTHS[dt.month - 1]
        return f"{day} {dt.day} {month} {dt.year}, {dt:%H:%M}"
    return f"{dt:%A %d %B %Y, %I:%M %p}"


def clock_text(hour: int, minute: int) -> str:
    """Spoken Italian time: "Sono le 15 e 5.", "È l'una.", "È mezzogiorno." """
    if hour == 12 and minute == 0:
        return "È mezzogiorno."
    if hour == 0 and minute == 0:
        return "È mezzanotte."
    lead = {0: "È mezzanotte", 1: "È l'una", 12: "È mezzogiorno"}.get(
        hour, f"Sono le {hour}"
    )
    return f"{lead}." if minute == 0 else f"{lead} e {minute}."


def date_text(dt: datetime) -> str:
    return f"Oggi è {_DAYS[dt.weekday()]} {dt.day} {_MONTHS[dt.month - 1]} {dt.year}."


def localize(text: str) -> str:
    if current() != "it":
        return text
    if text in _FIXED_IT:
        return _FIXED_IT[text]
    for pattern, repl in _LOCALIZE:
        if pattern.fullmatch(text):
            return pattern.sub(repl, text)
    return text


_PARTICLES = set(
    "del dal dei della dello delle degli di da de la lo le il san santo van von der "
    "du dell".split()
)


def mask_name(text: str) -> str:
    """Italian mode: the real name (whole, and each part of 3+ letters) becomes the
    placeholder before anything goes to the cloud (English never had it in prompts)."""
    name = user_name()
    if current() != "it" or not name:
        return text
    out = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", PLACEHOLDER, text, flags=re.I)
    # Single parts only when capitalised and not a particle ("della" stays a word).
    parts = {
        p.capitalize()
        for p in re.split(r"\W+", name)
        if len(p) >= 3 and p.lower() not in _PARTICLES
    }
    if parts:
        alt = "|".join(re.escape(p) for p in sorted(parts, key=len, reverse=True))
        out = re.sub(rf"(?<!\w)(?:{alt})(?!\w)", PLACEHOLDER, out)
    return out


def mask_messages(messages: list) -> list:
    """Copy of chat messages with every string (content, text parts) masked."""
    if current() != "it" or not user_name():
        return messages
    out = []
    for m in messages:
        c = m.get("content")
        if isinstance(c, str):
            m = {**m, "content": mask_name(c)}
        elif isinstance(c, list):
            m = {
                **m,
                "content": [
                    {**p, "text": mask_name(p["text"])}
                    if isinstance(p, dict) and isinstance(p.get("text"), str)
                    else p
                    for p in c
                ],
            }
        out.append(m)
    return out
