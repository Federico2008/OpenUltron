# Piano 3 — Italiano come lingua parlata

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Con `ULTRON_LANGUAGE=it` Ultron capisce, risponde e parla in italiano (sfera desktop e HUD), con attesa ridotta sul modello Whisper `small`; con `en` tutto resta com'è oggi.

**Architecture:** Un modulo nuovo `lang.py` (lingua corrente, frasi fisse, nome utente, date italiane, traduzione delle risposte fisse degli strumenti) e uno `stt_fast.py` (scelta dei modelli, beam adattivo, trascrizione anticipata). I file grandi (`ultron_desktop.py`, `server/ultron_brain.py`) ricevono solo agganci brevi. I comandi istantanei italiani vivono in `server/instant_it.py`. L'HUD riceve un'opzione `it-IT`.

**Tech Stack:** faster-whisper (CTranslate2, int8, CPU), Edge TTS, FastAPI, React/TypeScript (vitest), pytest.

**Spec:** `docs/superpowers/specs/2026-12-21-italiano-avvio-whatsapp-mining-design.md` (Parte 3)

## Global Constraints

- Variabile: `ULTRON_LANGUAGE` = `it` | `en`, predefinito `en` nel codice; letta **a ogni chiamata** (`lang.current()`), non una costante all'import, perché `load_env()` la carica dopo alcuni import.
- Modelli con `it`: attivazione `tiny` (multilingue), trascrizione `small` (sovrascrivibile con `ULTRON_DESKTOP_STT`), `language="it"`, `compute_type="int8"`, CPU.
- Voce con `it`: `it-IT-DiegoNeural` (sovrascrivibile con `ULTRON_VOICE`), effetto `ULTRON_FX` invariato.
- Nome: da `ULTRON_CREATOR`, inserito **solo localmente** all'ultimo passaggio; al modello cloud si manda il segnaposto `NOMEUTENTE`. Nome vuoto → il segnaposto e la virgola che lo precede spariscono ("Sì?").
- Tono formale ma per nome: "Sì, Federico?" (non "signore").
- Gli schemi inglesi dei comandi istantanei restano attivi anche con `it`.
- Le descrizioni degli strumenti per il modello restano in inglese.
- Bersagli: WER ≤ **15%** sulle clip del benchmark; ≥ **95%** dei comandi istantanei italiani riconosciuti esattamente; ≤ **2,0 s** dalla fine del parlato all'inizio del pensiero per una frase di ~4 s su questo PC. Se il bersaglio di velocità non si raggiunge: riportare i numeri e proporre `base` per frasi brevi + `small` per frasi lunghe, senza applicarlo.
- Nessun suono nuovo (niente segnali acustici di "ricevuto").

## Review Focus

- **Frase italiana con parole inglesi** ("apri YouTube e metti lo-fi", "manda una mail su Gmail") → trascritta e capita; le parole inglesi restano. Clip dedicate nel benchmark (Task 7) e prompt iniziale con questi nomi (Task 2).
- **Risposta del modello con il segnaposto non sostituito** ("Certo, NOMEUTENTE.") o il nome reale nella cronologia inviata al cloud → mai: il nome compare solo in uscita. Test in Task 4.
- **Conferme a voce con varianti** ("sì sì", "sì, chiudilo", "va bene", "no grazie", "lascia perdere") → riconosciute; "si" senza accento uguale a "sì". Test in Task 4.
- **Comando istantaneo italiano con riempitivi** ("ehm, alza il volume per favore", "Ultron, metti in pausa") → eseguito istantaneamente. Test in Task 5.
- **Allucinazioni di Whisper nel silenzio** ("Sottotitoli creati dalla comunità Amara.org", "Grazie per la visione") → ignorate, non mandate al modello. Test in Task 2.

---

### Task 1: Modulo `lang`

**Files:**
- Create: `src/ultron/lang.py`
- Test: `tests/test_lang.py`

**Interfaces:**
- Produces:

```python
def current() -> Literal["it", "en"]          # da ULTRON_LANGUAGE, default "en", valori ignoti → "en"
def user_name() -> str                         # ULTRON_CREATOR.strip()
PLACEHOLDER = "NOMEUTENTE"
def t(key: str) -> str                         # frase fissa nella lingua corrente
def fill_name(text: str) -> str                # sostituisce PLACEHOLDER (e ", PLACEHOLDER" se il nome è vuoto)
def now_text(dt: datetime) -> str              # "lunedì 21 dicembre 2026, 14:05" con it; formato attuale con en
def localize(text: str) -> str                 # con it traduce le risposte fisse inglesi note; con en restituisce text
```

Chiavi di `t()` (it / en): `yes_name` ("Sì, NOMEUTENTE?" / "Yes, sir?"), `online` ("Ultron è attivo." / "Ultron online."), `cancelled` ("Va bene, annullato." / "Okay, cancelled."), `draft_discarded` ("Va bene, ho scartato la bozza." / "Okay, I've discarded that draft."), `done` ("Fatto." / "Done."), `action_disabled` ("Quell'azione è disattivata." / "That action is disabled."). Aggiungere altre chiavi quando un task ne trova di nuove.

- [ ] **Step 1: Scrivere i test**

```python
def test_default_is_english(monkeypatch):
    monkeypatch.delenv("ULTRON_LANGUAGE", raising=False)
    assert lang.current() == "en" and lang.t("yes_name") == "Yes, sir?"

def test_italian_yes_with_name(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it"); monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    assert lang.fill_name(lang.t("yes_name")) == "Sì, Federico?"

def test_italian_yes_without_name(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it"); monkeypatch.setenv("ULTRON_CREATOR", "")
    assert lang.fill_name(lang.t("yes_name")) == "Sì?"
    assert lang.fill_name("Certo NOMEUTENTE, fatto.") == "Certo, fatto."

def test_now_text_italian(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert lang.now_text(datetime(2026, 12, 21, 14, 5)) == "lunedì 21 dicembre 2026, 14:05"

@pytest.mark.parametrize("en,it", [
    ("Okay, cancelled.", "Va bene, annullato."),
    ("Done.", "Fatto."),
    ("I'm about to close chrome.exe (3 processes). Say yes to close it, or cancel.",
     "Sto per chiudere chrome.exe (3 processi). Dimmi sì per confermare, oppure annulla."),
])
def test_localize(monkeypatch, en, it):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert lang.localize(en) == it

def test_localize_unknown_text_unchanged(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert lang.localize("Il meteo è bello.") == "Il meteo è bello."
```

- [ ] **Step 2: Eseguire — FAIL**
- [ ] **Step 3: Implementare.** `localize`: lista ordinata di `(re.Pattern, sostituzione)` con gruppi per le parti variabili. In questo task coprire le frasi dei test; i Task 4 e 5 la estendono con tutte le frasi `"confirm"` e i risultati dei comandi istantanei. Nomi di giorni/mesi da dizionario (non `locale`).
- [ ] **Step 4: Eseguire — PASS**
- [ ] **Step 5: Commit** `git commit -m "lang: lingua corrente, frasi fisse, nome locale, date italiane"`

### Task 2: Ascolto in italiano nella sfera desktop

**Files:**
- Create: `src/ultron/stt_fast.py`
- Modify: `src/ultron/ultron_desktop.py` (modelli ~560-570, `burst_text` ~573, trascrizione ~716-723, `_HALLUCINATION` ~66, `_STOP` ~69, `_ULTRON`/`_WAKE_PREFIX` ~73-74, `_STT_HINTS` ~78, frasi `say("Yes, sir?")` ~710/730 e `say("Ultron online.")` ~1277, `_persona` ~444)
- Test: `tests/test_desktop_it.py`

**Interfaces:**
- Consumes: `lang.current`, `lang.t`, `lang.fill_name`.
- Produces in `stt_fast.py`:

```python
@dataclass(frozen=True)
class SttConfig:
    wake_model: str      # "tiny.en" | "tiny"
    stt_model: str       # "base.en" | "small" (o ULTRON_DESKTOP_STT)
    language: str        # "en" | "it"
    hints: str           # initial_prompt
def stt_config() -> SttConfig
def beam_for(seconds: float) -> int        # it: 1 se < 2.5 s, altrimenti 3; en: 5 (invariato)
def cpu_threads() -> int                   # core fisici (psutil.cpu_count(logical=False) or 2)
def warm(model) -> None                    # transcribe di 1 s di silenzio
```

Hints italiani: `"Ultron, WhatsApp, Gmail, calendario, promemoria, YouTube, Chrome, modalità pilota, Spotify, volume, luminosità."`

- [ ] **Step 1: Scrivere i test**

```python
def test_config_it(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it"); monkeypatch.delenv("ULTRON_DESKTOP_STT", raising=False)
    c = stt_fast.stt_config()
    assert (c.wake_model, c.stt_model, c.language) == ("tiny", "small", "it") and "promemoria" in c.hints

def test_config_en_unchanged(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "en")
    assert stt_fast.stt_config()[:3] == ("tiny.en", "base.en", "en")

def test_beam(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert stt_fast.beam_for(1.8) == 1 and stt_fast.beam_for(4.0) == 3

@pytest.mark.parametrize("heard,rest", [("Ehi Ultron, che ore sono?", "che ore sono?"), ("Ok Ultròn apri Chrome", "apri Chrome"), ("Ciao Altron, alza il volume", "alza il volume")])
def test_italian_wake_prefix(heard, rest):
    assert ultron_desktop._WAKE_PREFIX.sub("", heard).strip() == rest

@pytest.mark.parametrize("junk", ["Sottotitoli creati dalla comunità Amara.org", "Grazie per la visione.", "Sottotitoli a cura di QTSS"])
def test_italian_hallucinations(junk):
    assert ultron_desktop._HALLUCINATION.match(junk)

@pytest.mark.parametrize("w", ["basta", "fermati", "zitto", "silenzio", "stop"])
def test_italian_stop(w):
    assert ultron_desktop._STOP.match(w) and not ultron_desktop._STOP.match("basta con la musica rock domani")
```

Aggiungere gli stessi assert al blocco `--check` di `ultron_desktop.py`.

- [ ] **Step 2: Eseguire — FAIL**
- [ ] **Step 3: Implementare `stt_fast.py` e gli agganci**: `Ears` crea i modelli da `stt_config()` con `cpu_threads=cpu_threads()`, chiama `warm()` su entrambi subito dopo il caricamento; `burst_text` e la trascrizione usano `language=cfg.language`, `initial_prompt=cfg.hints`, `beam_size=beam_for(len(audio)/SR)`. Le frasi pronunciate passano da `lang.fill_name(lang.t(...))`. `_persona` (riga ~444) chiama anche `lang.fill_name`.
- [ ] **Step 4: Eseguire — PASS**, poi `uv run python -m ultron.ultron_desktop --check` → `desktop checks ok`.
- [ ] **Step 5: Commit** `git commit -m "Sfera desktop: ascolto in italiano con modelli multilingue"`

### Task 3: Trascrizione anticipata alla prima pausa

**Files:**
- Modify: `src/ultron/stt_fast.py`, `src/ultron/ultron_desktop.py` (ciclo di `_hear` ~694-716)
- Test: `tests/test_stt_fast.py`

**Interfaces:**
- Produces:

```python
class Speculative:
    def __init__(self, transcribe: Callable[[np.ndarray], str], executor: Executor | None = None) -> None
    def on_pause(self, audio: np.ndarray) -> None     # avvia la trascrizione di audio in background
    def on_voice(self) -> None                         # l'utente ha ripreso: invalida il risultato
    def result(self, audio: np.ndarray) -> str         # se l'ultima speculazione copre esattamente `audio`, la usa (attendendo se in corso); altrimenti trascrive da zero
PAUSE_SPECULATE_S = 0.35
```

- [ ] **Step 1: Scrivere i test**

```python
def test_reuses_speculation_when_no_more_speech():
    calls = []
    s = Speculative(lambda a: calls.append(len(a)) or "ciao", executor=ImmediateExecutor())
    a = np.zeros(16000, np.float32)
    s.on_pause(a)
    assert s.result(a) == "ciao" and calls == [16000]

def test_discards_speculation_after_voice():
    calls = []
    s = Speculative(lambda a: calls.append(len(a)) or str(len(a)), executor=ImmediateExecutor())
    s.on_pause(np.zeros(8000, np.float32)); s.on_voice()
    assert s.result(np.zeros(16000, np.float32)) == "16000" and calls == [8000, 16000]
```

- [ ] **Step 2: Eseguire — FAIL**
- [ ] **Step 3: Implementare** con un `ThreadPoolExecutor(max_workers=1)`; in `_hear`, quando il silenzio supera `PAUSE_SPECULATE_S` (ma non ancora `pause_s`) chiamare `on_pause(frames finora)`; quando torna voce `on_voice()`; a fine frase `result(audio)`. Solo con lingua `it` (con `en` comportamento invariato).
- [ ] **Step 4: Eseguire — PASS**
- [ ] **Step 5: Commit** `git commit -m "Trascrizione anticipata alla prima pausa per ridurre l'attesa"`

### Task 4: Voce, Voice ID, cervello e conferme in italiano

**Files:**
- Modify: `src/ultron/ultron_voice.py` (`VOICE` riga 18 e nota riga 24), `src/ultron/voice_id.py` (`LINES` riga 33), `src/ultron/server/ultron_brain.py` (`_YES` ~97, `_NO` ~103, `_YES_AND` ~104, `_guard_prompt` ~479, data nel prompt ~1540, `_approved` ~867, `_announce`, geocoding `language` ~327), `src/ultron/lang.py` (estendere `localize`)
- Test: `tests/server/test_brain_it.py`

**Interfaces:**
- Consumes: `lang.*`.
- Produces: `voice_id.lines() -> list[str]` (sostituisce l'uso diretto di `LINES`; `LINES` resta per compatibilità = versione inglese); `ultron_voice.default_voice() -> str`.

Frasi Voice ID italiane (3, ~3-4 s ciascuna, con "Ultron"):
"Ultron, che tempo fa oggi in città?", "Ultron, apri la posta e leggimi l'ultimo messaggio.", "Ultron, imposta un timer di dieci minuti e ricordami di fare stretching."

Riga aggiunta al prompt di guardia con `it` (testo esatto):
"Rispondi sempre in italiano, con frasi brevi adatte a essere lette ad alta voce. Tono formale ma cordiale. Quando ti rivolgi all'utente usa la parola NOMEUTENTE al posto del suo nome: verrà sostituita sul suo PC. Non usare mai 'signore'."

- [ ] **Step 1: Scrivere i test**

```python
@pytest.mark.parametrize("s", ["sì", "si", "Sì sì", "certo", "vai", "conferma", "confermo", "fallo", "procedi", "va bene", "ok", "sì, chiudilo"])
def test_italian_yes(s): assert ultron_brain._YES.match(s)

@pytest.mark.parametrize("s", ["no", "no grazie", "annulla", "lascia stare", "lascia perdere", "fermati", "non farlo"])
def test_italian_no(s): assert ultron_brain._NO.match(s)

def test_si_and_rest():
    m = ultron_brain._YES_AND.match("sì, e poi apri Chrome")
    assert m and m.group(m.lastindex).strip().startswith("e poi apri Chrome")

def test_guard_prompt_italian(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert "Rispondi sempre in italiano" in ultron_brain._guard_prompt()

def test_name_never_in_cloud_messages(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it"); monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    sent = capture_cloud_requests(monkeypatch, reply_text="Certo, NOMEUTENTE.")   # helper che sostituisce la chiamata HTTP del cervello
    text, _ = ultron_brain.reply("t", [{"role": "user", "content": "ciao"}])
    assert "Federico" not in json.dumps(sent)
    assert lang.fill_name(text) == "Certo, Federico."

def test_default_voice(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it"); monkeypatch.delenv("ULTRON_VOICE", raising=False)
    assert ultron_voice.default_voice() == "it-IT-DiegoNeural"

def test_confirm_templates_are_localized(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    for en in CONFIRM_SAMPLES:          # una frase d'esempio per OGNI "confirm": in pc_control, assistant_tools, desktop_control, browser_control, bugbounty
        assert lang.localize(en) != en, en
```

`CONFIRM_SAMPLES`: costruirla nel test leggendo ogni f-string `"confirm":` nei file elencati (righe trovate con `rg '"confirm":' src/ultron/server`) e riempiendo le variabili con valori d'esempio.

- [ ] **Step 2: Eseguire — FAIL**
- [ ] **Step 3: Implementare.** In `ultron_voice.py` sostituire la costante con `default_voice()` letta al momento della sintesi; verificare la nota a riga 24 (trucco di pronuncia con voce hindi) e applicarla solo con `en`. In `ultron_brain.py`: regex con le alternative italiane (accento facoltativo: `s[iì]`); prompt di guardia con la riga sopra quando `current()=="it"`; data con `lang.now_text`; testi di `_approved` da `lang.t`; `_announce` e il testo `say` del draft passano da `lang.localize`; geocoding `language=lang.current()`. Estendere `localize` finché `test_confirm_templates_are_localized` passa.
- [ ] **Step 4: Eseguire — PASS** e la suite `uv run pytest tests/server -q`.
- [ ] **Step 5: Commit** `git commit -m "Cervello, voce e Voice ID in italiano; nome solo in locale"`

### Task 5: Comandi istantanei italiani

**Files:**
- Create: `src/ultron/server/instant_it.py`
- Modify: `src/ultron/server/ultron_brain.py` (`_instant` ~1299: lista usata = `instant_it.patterns(...) + _INSTANT` se `lang.current()=="it"`; il risultato restituito passa da `lang.localize`), `_FILLER` ~909 (aggiungere "ehm", "allora", "per favore", "per piacere", "Ultron,"), autotest ~2436
- Modify: `src/ultron/lang.py` (risultati fissi degli strumenti chiamati dai comandi istantanei: `media_control`, `set_brightness`, `lock_pc`, `open_app`, `desktop_keys`, `pilot_mode.set_on`, vision/sentinel/voice; trovarli con `rg 'return f?"' src/ultron/server/{pc_control,assistant_tools,pilot_mode,vision_mode,sentinel_mode}.py`)
- Test: `tests/server/test_instant_it.py`

**Interfaces:**
- Produces: `def patterns(b: ModuleType) -> list[tuple[re.Pattern[str], Callable]]` — riceve il modulo `ultron_brain` per riusarne gli helper (`_pilot`, `_vision`, `_forget_voice`, `_voice_setup`, `_restart`, ecc.) senza import circolari.

Ogni schema inglese di `_INSTANT` ha almeno un equivalente italiano con la **stessa azione**. Tabella minima del test (frase → azione attesa, come nell'autotest esistente che usa strumenti finti):

| Frase | Azione |
|---|---|
| "alza il volume" / "volume più alto" | media_control volume_up |
| "abbassa il volume" | media_control volume_down |
| "muto" / "togli l'audio" | media_control mute |
| "pausa" / "metti in pausa" / "riprendi" | media_control play_pause |
| "prossima canzone" / "canzone precedente" | media_control next / previous |
| "che ore sono" / "che giorno è oggi" | ora / data |
| "luminosità al 50" / "luminosità al 50 per cento" | set_brightness 50 |
| "blocca il PC" | lock_pc |
| "apri Chrome" / "apri la calcolatrice" | open_app chrome / calc |
| "modalità pilota" / "esci dalla modalità pilota" | `_pilot(True/False)` |
| "modalità visione" / "esci dalla modalità visione" | `_vision(True/False)` |
| "modalità umanoide" / "torna alla sfera" | sentinel on/off |
| "impara la mia voce" / "dimentica la mia voce" | `_voice_setup` / `_forget_voice` |
| "riavviati" | `_restart` |
| "scorri giù" / "scorri su" / "prossima scheda" | come gli equivalenti inglesi |

- [ ] **Step 1: Scrivere i test**

```python
@pytest.mark.parametrize("said,expected", TABLE)            # la tabella sopra, più ogni altro schema inglese trovato
def test_italian_instant_routes(monkeypatch, said, expected):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert route_of(said) == expected                          # helper: _instant con _run_tool finto che registra (name, args)

def test_fillers(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert route_of("ehm, alza il volume per favore") == ("media_control", {"action": "volume_up"})

def test_cloud_sentence_is_not_instant(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    assert ultron_brain._instant("t", "alza il volume e poi dimmi che tempo fa a Roma") is None

def test_every_english_pattern_has_an_italian_twin():
    en_actions = {action_id(a) for _, a in ultron_brain._INSTANT}
    it_actions = {action_id(a) for _, a in instant_it.patterns(ultron_brain)}
    assert en_actions <= it_actions

def test_instant_replies_are_italian(monkeypatch):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    for en in TOOL_RESULT_SAMPLES: assert lang.localize(en) != en, en
```

`action_id` normalizza una lambda/funzione in una chiave confrontabile (es. nome della funzione chiamata + argomenti costanti): definirlo nel test chiamando ogni azione con uno stub dei helper e registrando cosa viene invocato.

- [ ] **Step 2: Eseguire — FAIL**
- [ ] **Step 3: Implementare** `instant_it.py` e gli agganci; estendere `localize`.
- [ ] **Step 4: Eseguire — PASS**, più `uv run python -c "import ultron.server.ultron_brain as b; b._selftest()"` se l'autotest esistente ha un punto d'ingresso (altrimenti eseguire il blocco come fa il file).
- [ ] **Step 5: Commit** `git commit -m "Comandi istantanei in italiano con risposte tradotte"`

### Task 6: HUD in italiano

**Files:**
- Modify: `frontend/src/pages/UltronPage.tsx` (tipo `lang` ~60, default ~79, `systemPrompt` ~136-158, `r.lang` ~611, voce ~777-781, select ~1826-1830, eventuale sostituzione del nome ~167), `src/ultron/server/api_routes.py` (`speech_health` ~1088: aggiungere `"language": lang.current()`; `transcribe_speech` ~1050: se `language` manca usare `lang.current()`)
- Test: `frontend/src/pages/UltronPage.lang.test.ts` (vitest), `tests/server/test_speech_lang.py`

**Interfaces:**
- Produces: impostazione HUD `lang: 'en-IN' | 'en-GB' | 'en-US' | 'hi-IN' | 'it-IT'`; funzione esportata `systemPrompt(s)`; funzione esportata `fillName(text, name)` che sostituisce `NOMEUTENTE`.

Comportamento: alla prima apertura, se `/v1/speech/health` restituisce `language: "it"` e l'utente non ha mai scelto una lingua, l'impostazione diventa `it-IT`. Con `it-IT`: riconoscimento browser `it-IT`; modalità Whisper invia `language=it`; `systemPrompt` usa la stessa riga italiana del Task 4 (con `NOMEUTENTE`) e risposte in italiano; la voce browser preferisce una voce `it-IT`; il testo ricevuto passa da `fillName(text, settings.callMe || '')` prima di essere mostrato e pronunciato. Opzione nel menu: "Italiano (Ultron risponde in italiano)".

- [ ] **Step 1: Scrivere i test** (vitest: `systemPrompt({...lang:'it-IT'})` contiene "Rispondi sempre in italiano" e non contiene "Reply in English"; `fillName('Certo, NOMEUTENTE.', 'Federico') === 'Certo, Federico.'`; `fillName('Certo, NOMEUTENTE.', '') === 'Certo.'`. pytest: health contiene `language` = "it" con env `it`; transcribe senza `language` passa "it" al motore — con motore finto).
- [ ] **Step 2: Eseguire — FAIL** (`cd frontend && npx vitest run src/pages/UltronPage.lang.test.ts`; `uv run pytest tests/server/test_speech_lang.py -v`)
- [ ] **Step 3: Implementare** (se `systemPrompt`/`fillName` non sono esportabili senza rompere il componente, spostarli in `frontend/src/lib/ultron-lang.ts`).
- [ ] **Step 4: Eseguire — PASS**, più `cd frontend && npm run build` senza errori.
- [ ] **Step 5: Commit** `git commit -m "HUD: opzione italiano per ascolto, risposte e voce"`

### Task 7: Benchmark e taratura

**Files:**
- Create: `scripts/bench_stt_it.py`
- Modify (solo valori): `src/ultron/stt_fast.py` (`beam_for`, `PAUSE_SPECULATE_S`), `_DEFAULTS["pause_s"]` in `ultron_desktop.py` se la taratura lo giustifica

**Interfaces:**
- Consumes: `stt_fast.stt_config`, `beam_for`, `Speculative`, `edge_tts`.
- Produces: `uv run python scripts/bench_stt_it.py [--out DIR]` stampa una tabella per clip (testo atteso, trascritto, WER, ms) e il riepilogo: WER medio, % comandi istantanei esatti (passando il trascritto a `ultron_brain._instant` con strumenti finti), latenza mediana per clip di 3,5–4,5 s.

Clip (≥ 20, generate con Edge TTS in voci `it-IT-DiegoNeural`, `it-IT-IsabellaNeural`, `it-IT-GiuseppeMultilingualNeural`, convertite a 16 kHz mono, salvate in una cartella temporanea, mai committate): almeno 8 comandi istantanei della tabella del Task 5, 6 frasi da cervello ("Ultron, che tempo fa a Milano domani?", "ricordami di chiamare la mamma alle sette", "cosa ho in calendario giovedì?", "apri YouTube e metti musica lo-fi", "manda una mail su Gmail a Marco", "modalità pilota, apri la calcolatrice e fai dodici più trenta"), 3 frasi con nomi propri, 3 silenzi/rumore (devono dare testo vuoto o allucinazione filtrata). WER calcolato con una distanza di Levenshtein sulle parole minuscole senza punteggiatura (niente dipendenze nuove). Latenza = tempo di `Speculative.result` simulando la pausa: chiamare `on_pause` sull'audio completo, attendere `pause_s - PAUSE_SPECULATE_S`, poi misurare `result`.

- [ ] **Step 1: Scrivere lo script**
- [ ] **Step 2: Eseguirlo** (serve internet per Edge TTS). Run: `uv run python scripts/bench_stt_it.py`
Expected: WER ≤ 15%, comandi ≥ 95%, latenza ≤ 2,0 s.
- [ ] **Step 3: Tarare** `beam_for` (provare 1/3 vs 2/5), `PAUSE_SPECULATE_S` (0,25–0,5), `pause_s` (minimo che non tronca le frasi). Se il beam ridotto peggiora il WER di oltre 5 punti rispetto a 5, tornare a 5 per le frasi lunghe.
- [ ] **Step 4: Se i bersagli non si raggiungono**: fermarsi e riportare la tabella con la proposta `base` per frasi brevi + `small` per lunghe, senza applicarla.
- [ ] **Step 5: Commit** `git commit -m "Benchmark della trascrizione italiana e taratura"`

### Task 8: Configurazione dell'utente e verifica finale

**Files:**
- Modify: `~/.openjarvis/cloud-keys.env` dell'utente (fuori repo; aggiungere `ULTRON_LANGUAGE=it` e, se l'utente lo conferma, `ULTRON_CREATOR=Federico` — non scrivere il nome senza conferma), `README.md` (sezione breve "Italiano": variabile, voce, modelli)

- [ ] **Step 1: Aggiungere le righe al file delle chiavi** (con conferma dell'utente per il nome).
- [ ] **Step 2: Suite completa**: `uv run pytest -q` e `cd frontend && npx vitest run` → PASS.
- [ ] **Step 3: Prova manuale dell'utente** (quando può usare l'audio): "Ultron, che ore sono?", "alza il volume", "che tempo fa a Milano?", "modalità pilota" / "esci dalla modalità pilota", "chiudi la calcolatrice" → conferma "sì".
- [ ] **Step 4: Commit** `git commit -m "Documentazione dell'italiano"`
