# Piano 4 — WhatsApp (notifiche e comandi) + Google Calendar

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ultron manda promemoria, avvisi del calendario e problemi del PC nella chat WhatsApp "Messaggio a te stesso", accetta comandi (testo e vocali) da quella chat con un SÌ per compito sulle azioni rischiose, e legge/scrive Google Calendar.

**Architecture:** Il bridge Baileys esistente riceve una modalità opzionale "solo chat con sé stessi" (filtro nel bridge, vocali, immagini). Nel server nascono moduli piccoli: `notify.py` (invio con deduplica), `whatsapp_link.py` (processo bridge, filtri, anti-loop, vocali → comandi), `server/remote_guard.py` (SÌ per compito), `gcal_link.py` (OAuth solo calendario + API eventi), `calendar_alerts.py` (riepilogo 21:00 e avvisi 15 min). I file grandi ricevono agganci di poche righe.

**Deviazione dal design (da approvare insieme al piano):** il design diceva di riusare `connectors/gcalendar.py`. Il suo flusso OAuth però passa dalle rotte del server e scrive il token in **tutti** i file di credenziali Google con tutti gli scope. Per avere davvero "solo calendario" senza toccare file condivisi, `gcal_link.py` ha un suo flusso OAuth minimo (desktop, loopback, PKCE) e un suo file di token. Il connettore del framework resta com'è.

**Tech Stack:** Node 26 + TypeScript + Baileys 7 (bridge), Python 3.13, httpx, faster-whisper, psutil, `qrcode` (nuova dipendenza nell'extra `ultron-desktop`), Google Calendar API v3.

**Spec:** `docs/superpowers/specs/2026-12-21-italiano-avvio-whatsapp-mining-design.md` (Parte 4)

## Global Constraints

- Configurazione (`cloud-keys.env`): `ULTRON_WHATSAPP=on|off` (default `off`), `ULTRON_WHATSAPP_TARGET=self` (in futuro un numero `+39…`), `ULTRON_CALENDARS=` (ID extra separati da virgola).
- Ogni messaggio di Ultron inizia con `🤖 `; i messaggi in arrivo che iniziano con `🤖` vengono ignorati.
- Solo la chat con sé stessi (o, con `TARGET` = numero, solo quel numero) può dare comandi. Gli altri messaggi vengono scartati **nel bridge**, senza log, e mai mandati al modello.
- Ultron scrive solo all'utente stesso. Mai ad altri JID.
- Comandi arretrati più vecchi di **5 minuti** non vengono eseguiti; una sola risposta per ricollegamento: `🤖 Ero spento: non ho eseguito i messaggi delle HH:MM–HH:MM. Ripeti quello che ti serve ancora.` Vale anche per SÌ e STOP.
- Anti-loop: ID dei messaggi inviati, ultimi **200**, salvati in `~/.openjarvis/whatsapp/sent_ids.json`.
- Sessione WhatsApp in `~/.openjarvis/whatsapp/auth/`. Token Google in `~/.openjarvis/ultron_gcal_token.json`, client in `~/.openjarvis/google_client.json`. Mai nella repo, mai nei log.
- Conferma: un SÌ per compito; attesa del SÌ **2 minuti**; permesso del compito **10 minuti** o fino a fine compito/STOP/nuova richiesta. Azioni definitive (le `"confirm"` già esistenti: inviare, cancellare, comprare, installare, spegnere) chiedono sempre un nuovo SÌ.
- Testo della richiesta di SÌ (esatto, a fine messaggio): `Rispondi SÌ per confermare (scade tra 2 minuti).`
- `STOP`, "fermati", "basta" (da soli) fermano Pilot e revocano il permesso.
- Notifiche: promemoria; riepilogo serale **21:00** solo se domani ci sono eventi; avviso **15 minuti** prima degli eventi con orario (non "tutto il giorno"); avvio fallito (se il server è su); Pilot in attesa; batteria **< 15%** non in carica, una volta per scarica; limite del cervello cloud raggiunto, una volta al giorno. Il riassunto del mattino **non** va su WhatsApp.
- Avvisi scaduti: vedi la precisazione nel Task 6 (eventi: finché l'evento non è iniziato; riepilogo: entro le 23:59; promemoria: sempre, con "(era per le HH:MM)" se in ritardo). Deduplica persistente con il kv di `assistant_tools._kv`.
- Calendario: scope `https://www.googleapis.com/auth/calendar.events`; calendari = `primary` + `ULTRON_CALENDARS`; fuso di Windows.
- Le risposte su WhatsApp sono solo testo. Il nome dell'utente si inserisce solo all'invio (`lang.fill_name`), il testo passa da `ultron_safety.redact()`.

## Review Focus

- **Il telefono dell'utente scrive in un gruppo o un amico scrive all'utente** → nessuna reazione, nessun log del contenuto. Test in Task 2 (filtro TS) e Task 3 (doppia verifica Python).
- **Ultron risponde a sé stesso in loop** (i suoi messaggi arrivano anche come "fromMe" nella stessa chat) → ignorati per ID e per prefisso. Test in Task 3.
- **Evento spostato su Google dopo che l'avviso è stato programmato** → l'avviso segue il nuovo orario (la chiave di deduplica include l'orario d'inizio) e non arriva due volte per lo stesso orario. Test in Task 6.
- **SÌ ambiguo** ("sì ma prima dimmi che ore sono", "sì?" come domanda) → "sì?" non approva; "sì, ma…" approva solo se `_YES_AND` lo considera sì con resto, e il resto viene gestito dopo. Test in Task 4.
- **WhatsApp scollegato o sessione scaduta mentre Ultron gira** → le notifiche restano in coda in memoria (max 50, scartate dopo 10 minuti come da regola) e la checklist/impostazioni mostrano "Ricollega (QR)"; nessuna eccezione nello scheduler. Test in Task 3.

---

### Task 1: `notify` con deduplica

**Files:**
- Create: `src/ultron/notify.py`
- Modify: `src/ultron/server/assistant_tools.py` (scheduler ~335: promemoria → `notify`; il brief ~353 resta su `_telegram`)
- Test: `tests/test_notify.py`

**Interfaces:**
- Consumes: `assistant_tools._kv`, `ultron_safety.redact`, `lang.fill_name`.
- Produces:

```python
Sender = Callable[[str], bool]                        # True se inviato
def register(name: str, sender: Sender) -> None       # "whatsapp", "telegram"
def notify(kind: str, text: str, key: str | None = None, *, due: float | None = None, now: Callable[[], float] = time.time) -> bool
# kind: "reminder"|"event"|"summary"|"startup"|"pilot"|"battery"|"brain"
# key: se dato e già presente nel kv come "notified:<key>", non invia; altrimenti lo segna PRIMA di inviare.
# due: orario limite; se dato e now() > due non invia (scaduto). Il chiamante decide il limite (Task 6).
```

Testo finale = `"🤖 " + fill_name(redact(text))`. Telegram viene registrato solo se `TELEGRAM_BOT_TOKEN` è impostato (riusare `_telegram`).

- [ ] **Step 1: Test**

```python
def test_prefix_redact_and_name(monkeypatch, kv):
    sent = []; notify.register("t", lambda s: sent.append(s) or True)
    monkeypatch.setenv("ULTRON_CREATOR", "Federico")
    notify.notify("reminder", "Ciao NOMEUTENTE, chiave sk-or-abcdefabcdefabcdef")
    assert sent[0].startswith("🤖 Ciao Federico") and "sk-or-abc" not in sent[0]

def test_dedup_key(kv):
    sent = []; notify.register("t", lambda s: sent.append(s) or True)
    assert notify.notify("event", "x", key="event:1:100:15min") and not notify.notify("event", "x", key="event:1:100:15min")
    assert len(sent) == 1

def test_expired_not_sent(kv):
    sent = []; notify.register("t", lambda s: sent.append(s) or True)
    assert not notify.notify("event", "x", due=1000, now=lambda: 1001) and sent == []
    assert notify.notify("event", "y", due=1000, now=lambda: 999)

def test_reminder_goes_through_notify(monkeypatch, kv):
    monkeypatch.setenv("ULTRON_LANGUAGE", "it")
    calls = []; monkeypatch.setattr(notify, "notify", lambda kind, text, **k: calls.append((kind, text)) or True)
    add_reminder_due_at(time.time() - 5, "bere")            # helper: INSERT nella tabella reminders
    assistant_tools._scheduler_once()                       # estrarre il corpo del ciclo in una funzione per testarlo
    assert calls == [("reminder", "⏰ Promemoria: bere")]

def test_late_reminder_says_when(monkeypatch, kv):
    ...                                                     # promemoria scaduto da 2 ore → testo termina con "(era per le HH:MM)"
```

Il refactoring `_scheduler_once()` (corpo del `while` di `_scheduler`) fa parte di questo task.

`kv`: fixture che punta il db di `assistant_tools` a `tmp_path`. Il testo del promemoria con `it`: `⏰ Promemoria: {testo}` (via `lang.t("reminder")`, en: `⏰ Reminder: {text}`).

- [ ] **Step 2: Eseguire — FAIL** · **Step 3: Implementare** · **Step 4: PASS**
- [ ] **Step 5: Commit** `git commit -m "notify: invio notifiche con prefisso, offuscamento e deduplica"`

### Task 2: Bridge in modalità "solo chat con sé stessi"

**Files:**
- Create: `src/ultron/channels/whatsapp_baileys_bridge/src/filter.ts`, `src/ultron/channels/whatsapp_baileys_bridge/src/filter.test.ts`
- Modify: `src/ultron/channels/whatsapp_baileys_bridge/src/bridge.ts` (`messages.upsert` ~94-111, `connection.update` ~89-90, gestione comandi ~131), `package.json` (script `test`: `tsc && node --test dist/filter.test.js`), `.gitignore` (`src/ultron/channels/whatsapp_baileys_bridge/dist/`, `node_modules/`)
- Modify: `src/ultron/channels/whatsapp_baileys.py` (costruttore: nuovo parametro `extra_env: dict[str, str] | None = None`, passato a `Popen(env={**os.environ, **extra_env})`; comportamento invariato se `None`)

**Interfaces:**
- Produces (protocollo, attivo solo con env `ULTRON_SELF_CHAT=1`; senza, il bridge si comporta come oggi):
  - `{"type":"status","status":"connected","self_ids":["393…@s.whatsapp.net","…@lid"]}`
  - `{"type":"message","kind":"text","jid":…,"text":…,"message_id":…,"ts":<epoch s>,"from_me":true}`
  - `{"type":"message","kind":"audio","jid":…,"path":"<file .ogg temporaneo>","message_id":…,"ts":…,"from_me":true}`
  - comando in ingresso `{"type":"send_image","jid":…,"path":…,"caption":…}`; l'evento `{"type":"sent","message_id":…}` dopo ogni invio (testo o immagine).
- `filter.ts`: `export function normalizeJid(jid: string): string` (toglie `:device`), `export function isSelfChat(remoteJid: string, selfIds: string[]): boolean`.

- [ ] **Step 1: Test TS (`filter.test.ts`, `node:test`)**: `isSelfChat("393331234567@s.whatsapp.net", ["393331234567:12@s.whatsapp.net"]) === true`; con un altro numero `false`; con un gruppo `…@g.us` `false`; con l'ID `@lid` dell'account `true`.
- [ ] **Step 2: Eseguire — FAIL**: `cd src/ultron/channels/whatsapp_baileys_bridge && npm install && npm test`
- [ ] **Step 3: Implementare.** In modalità self-chat: scartare (senza log) ogni messaggio con `!isSelfChat(remoteJid, selfIds)`; accettare anche `fromMe`; i vocali (`audioMessage`) si scaricano con `downloadMediaMessage` in `os.tmpdir()`; `send` ed `send_image` emettono `sent` con l'ID restituito da `sock.sendMessage`. Prima di inviare, il bridge rifiuta ogni `jid` che non sia in `selfIds` o uguale a `ULTRON_TARGET_JID` (se impostato) con `{"type":"error","message":"Destinatario non consentito"}`.
- [ ] **Step 4: Eseguire — PASS**, poi `npm run build`.
- [ ] **Step 5: Test Python** in `tests/channels/test_whatsapp_baileys_env.py`: con `extra_env={"ULTRON_SELF_CHAT":"1"}` `Popen` riceve l'env con quella variabile (Popen finto); senza, nessun cambiamento.
- [ ] **Step 6: Commit** `git commit -m "Bridge WhatsApp: modalità solo chat con sé stessi, vocali e immagini"`

### Task 3: `whatsapp_link` — processo, filtri, anti-loop, coda

**Files:**
- Create: `src/ultron/whatsapp_link.py`
- Modify: `src/ultron/server/app.py` (~492, dopo `assistant_tools.start()`: `whatsapp_link.start()` se `ULTRON_WHATSAPP=on`), `src/ultron/server/ultron_brain.py` (rotte locali in `ultron_router`, protette da `_local_only`: `GET /v1/whatsapp/status`, `GET /v1/whatsapp/qr`), `pyproject.toml` (`qrcode>=7` nell'extra `ultron-desktop`)
- Test: `tests/test_whatsapp_link.py`

**Interfaces:**
- Consumes: `WhatsAppBaileysChannel(extra_env=…)` (Task 2), `notify.register` (Task 1), `stt_fast.stt_config` e `lang` (Piano 3).
- Produces:

```python
class Link:
    def __init__(self, channel_factory: Callable[..., Any], handler: Callable[[str], str], transcribe: Callable[[str], str], now=time.time, home: Path = get_config_dir()) -> None
    def start(self) -> None
    def status(self) -> dict          # {"state": "off"|"connecting"|"qr"|"connected"|"error", "qr": str|None}
    def send(self, text: str) -> bool # usato da notify; in coda se scollegato (max 50)
    def send_image(self, path: Path, caption: str) -> bool
    def on_event(self, event: dict) -> None   # entrata dal bridge (pubblica per i test)
def start() -> None                   # crea il Link globale con handler=remote.handle (Task 4) e registra notify("whatsapp")
def link() -> Link | None
```

Regole in `on_event` (nell'ordine): ignora se `jid` non è della chat dell'utente (`is_owner_chat`: in `self` = uno di `self_ids`; con `TARGET` numero = quel numero) · ignora se `message_id` è in `sent_ids` · ignora se il testo inizia con `🤖` · se `now - ts > 300` accumula nell'intervallo "arretrati" e, alla prima occasione dopo la raffica (nessun nuovo arretrato per 3 s), manda una sola volta il messaggio "Ero spento…" · vocali: `transcribe(path)`, poi cancella il file · altrimenti `handler(text)` in un thread, risposta con `send`.

- [ ] **Step 1: Test** (bridge e handler finti):

```python
def test_other_chat_ignored(link_env): link_env.event(jid="39999@s.whatsapp.net", text="spegni il pc"); assert link_env.handled == []
def test_own_message_by_id_ignored(link_env):
    link_env.link.send("ciao"); link_env.bridge_says({"type": "sent", "message_id": "M1"})
    link_env.event(message_id="M1", text="ciao"); assert link_env.handled == []
def test_robot_prefix_ignored(link_env): link_env.event(text="🤖 Promemoria"); assert link_env.handled == []
def test_command_answered(link_env): link_env.event(text="che ore sono"); assert link_env.handled == ["che ore sono"] and link_env.sent[-1].startswith("🤖")
def test_backlog_not_executed_single_notice(link_env):
    for m in range(3): link_env.event(text="blocca il pc", ts=link_env.now - 3600 + m * 60)
    link_env.flush_backlog()
    assert link_env.handled == [] and sum("Ero spento" in s for s in link_env.sent) == 1
def test_voice_note_transcribed_and_file_removed(link_env, tmp_path):
    f = tmp_path / "v.ogg"; f.write_bytes(b"x"); link_env.event(kind="audio", path=str(f))
    assert link_env.handled == ["<trascritto>"] and not f.exists()
def test_sent_ids_persisted_and_capped(link_env):
    for i in range(250): link_env.link.on_event({"type": "sent", "message_id": f"m{i}"})
    ids = json.loads((link_env.home / "whatsapp" / "sent_ids.json").read_text())
    assert len(ids) == 200 and ids[-1] == "m249"
def test_queue_when_disconnected(link_env):
    link_env.disconnect(); assert link_env.link.send("🤖 x") is True and link_env.bridge_writes == []
    link_env.connect(); assert link_env.bridge_writes[-1]["text"] == "🤖 x"
def test_queue_capped_at_50(link_env):
    link_env.disconnect()
    for i in range(60): link_env.link.send(f"🤖 {i}")
    link_env.connect(); assert len(link_env.bridge_writes) == 50 and link_env.bridge_writes[0]["text"] == "🤖 10"
```

- [ ] **Step 2: Eseguire — FAIL** · **Step 3: Implementare** · **Step 4: PASS**
- [ ] **Step 5: Commit** `git commit -m "WhatsApp: collegamento, filtro della chat, anti-loop, vocali e coda"`

### Task 4: Comandi da WhatsApp con un SÌ per compito

**Files:**
- Create: `src/ultron/server/remote_guard.py`
- Modify: `src/ultron/server/ultron_brain.py` (`_run_tool_raw` ~679: prima riga utile chiama `remote_guard.gate(conv, name, args)`; `reply` ~1784: all'inizio, se `remote_guard.is_remote(conv)`, chiama `remote_guard.before_reply(conv, last)` che può rispondere direttamente o restituire il messaggio da elaborare), `src/ultron/server/pilot_mode.py` (`request_stop(reason: str) -> None` e controllo del flag nel ciclo di `_Stop`)
- Test: `tests/server/test_remote_guard.py`

**Interfaces:**
- Produces:

```python
REMOTE_CONV = "whatsapp"
RISKY: frozenset[str]   # pilot (qualsiasi azione che avvia un run), desktop_click, desktop_type, desktop_keys, desktop_point,
                        # browser_open, browser_click, browser_type, browser_key, browser_devtools, open_file, move_file,
                        # close_app, clean_temp_files, set_startup_app, power, self_dev, bugbounty_scan,
                        # add_calendar_event, update_calendar_event, delete_calendar_event, draft_email
def is_remote(conv: str) -> bool
def gate(conv: str, name: str, args: dict) -> str | None
#   None = esegui. Stringa = risultato per il modello (azione trattenuta).
#   Se conv remota, name in RISKY e nessun permesso attivo: salva il piano in sospeso (richiesta originale, ts)
#   e restituisce: "HELD: remote request. Do NOT run tools now. In one or two short lines tell the user the whole plan you will carry out, in Italian."
def before_reply(conv: str, last: str, now=time.time) -> tuple[str | None, str]
#   (risposta_diretta, messaggio_da_elaborare)
#   - STOP/fermati/basta → pilot_mode.request_stop("Fermato da WhatsApp"), revoca il permesso, risposta "🤖 Fermato." 
#   - piano in sospeso e _YES (non "sì?") entro 120 s → attiva permesso 600 s, messaggio_da_elaborare = richiesta originale + nota di sistema "The user approved the plan; carry it out now."
#   - piano in sospeso e _NO → "Va bene, annullato."
#   - piano in sospeso e altro testo → scarta il piano, elabora il testo normalmente
#   - permesso attivo e nuova richiesta (non sì/no) → revoca il permesso, elabora normalmente
def finish_reply(conv: str, text: str) -> str
#   se è stato appena trattenuto un piano: aggiunge "\n\nRispondi SÌ per confermare (scade tra 2 minuti)."
```

Le conferme `"confirm"` già esistenti (azioni definitive) continuano a passare dai draft `_DRAFTS` anche durante un permesso attivo.

- [ ] **Step 1: Test**

```python
def test_risky_tool_is_held_without_permission(): assert remote_guard.gate("whatsapp", "close_app", {"name": "chrome"}).startswith("HELD")
def test_local_conversation_not_affected(): assert remote_guard.gate("voice", "close_app", {}) is None
def test_safe_tool_runs(): assert remote_guard.gate("whatsapp", "get_weather", {}) is None
def test_yes_approves_and_replays(clock):
    remote_guard.gate("whatsapp", "browser_open", {}); remote_guard.remember_request("whatsapp", "apri gmail e rispondi a marco")
    direct, msg = remote_guard.before_reply("whatsapp", "sì", now=clock)
    assert direct is None and "apri gmail e rispondi a marco" in msg
    assert remote_guard.gate("whatsapp", "browser_click", {}) is None
def test_question_si_does_not_approve(clock):
    hold(clock); remote_guard.before_reply("whatsapp", "sì?", now=clock)
    assert remote_guard.gate("whatsapp", "browser_click", {}).startswith("HELD")
def test_yes_after_2_minutes_expired(clock):
    hold(clock); remote_guard.before_reply("whatsapp", "sì", now=lambda: clock() + 121)
    assert remote_guard.gate("whatsapp", "browser_click", {}).startswith("HELD")
def test_permission_expires_after_10_minutes(clock):
    hold(clock); remote_guard.before_reply("whatsapp", "sì", now=clock)
    assert remote_guard.gate("whatsapp", "browser_click", {}, now=lambda: clock() + 601).startswith("HELD")
def test_new_request_revokes_permission(clock):
    hold(clock); remote_guard.before_reply("whatsapp", "sì", now=clock)
    remote_guard.before_reply("whatsapp", "che tempo fa?", now=clock)
    assert remote_guard.gate("whatsapp", "browser_click", {}).startswith("HELD")
def test_stop_stops_pilot(monkeypatch):
    called = []; monkeypatch.setattr(pilot_mode, "request_stop", called.append)
    direct, _ = remote_guard.before_reply("whatsapp", "STOP")
    assert called and direct == "🤖 Fermato."
def test_finish_reply_appends_exact_question(): ...
def test_definitive_action_still_needs_its_own_yes(brain_with_fake_tools): # con permesso attivo, power → draft "confirm" creato, non eseguito
```

`remember_request(conv, text)` è chiamata da `before_reply` con il messaggio corrente; nei test si chiama direttamente. `gate` accetta anche `now=` (default `time.time`). `hold(clock)` nel test = `gate("whatsapp","browser_open",{},now=clock)` + `remember_request("whatsapp","apri gmail")`.

- [ ] **Step 2: FAIL** · **Step 3: Implementare** (nota di sistema per la conversazione remota, aggiunta in `reply`: "L'utente scrive da WhatsApp e non è necessariamente davanti al PC.") · **Step 4: PASS** + `uv run pytest tests/server -q`
- [ ] **Step 5: Pilot da remoto**: quando un run parte da conversazione remota, a fine compito e quando Pilot chiede conferma, `whatsapp_link.link().send_image(screenshot_finestra, didascalia)`; nessuno screenshot se la finestra attiva contiene un campo password (riusare il rilevamento `CachedIsPassword` di `desktop_control.py` ~633). Se Pilot supera `ROUNDS`, la domanda "continuo?" va su WhatsApp. Test con funzioni finte: run remoto → `send_image` chiamato; campo password → non chiamato.
- [ ] **Step 6: Commit** `git commit -m "WhatsApp: un SÌ per compito, STOP e Pilot da remoto"`

### Task 5: `gcal_link` — Google Calendar in lettura e scrittura

**Files:**
- Create: `src/ultron/gcal_link.py`, `docs/user-guide/google-calendar-it.md`
- Modify: `src/ultron/server/assistant_tools.py` (`calendar_events` ~416: usa `gcal_link` se collegato, altrimenti ICS; `add_calendar_event` ~698: crea davvero; nuovi strumenti `update_calendar_event`, `delete_calendar_event` nelle definizioni `_fn(...)` e in `run`)
- Test: `tests/test_gcal_link.py`, `tests/server/test_calendar_tools.py`

**Interfaces:**
- Produces:

```python
SCOPE = "https://www.googleapis.com/auth/calendar.events"
CLIENT = get_config_dir() / "google_client.json"
TOKEN = get_config_dir() / "ultron_gcal_token.json"
def connected() -> bool
def connect(open_browser=webbrowser.open) -> None           # OAuth desktop: loopback 127.0.0.1:<porta libera>, PKCE S256, access_type=offline
def calendars() -> list[str]                                 # ["primary", *ULTRON_CALENDARS]
def list_events(start: datetime, end: datetime, http=httpx) -> list[Event]
def create_event(title: str, start: datetime, minutes: int = 60, location: str = "", http=httpx) -> Event
def update_event(event_id: str, *, title: str | None = None, start: datetime | None = None, minutes: int | None = None, calendar_id: str = "primary", http=httpx) -> Event
def delete_event(event_id: str, calendar_id: str = "primary", http=httpx) -> None
@dataclass
class Event: id: str; calendar_id: str; title: str; start: datetime; end: datetime; all_day: bool; location: str
```

CLI: `uv run python -m ultron.gcal_link connect` (consenso nel browser). Token rinnovato automaticamente con il refresh token; 401 dopo il rinnovo → `connected()` diventa falso e la checklist/risposta dice "Ricollega Google Calendar".

Strumenti: `delete_calendar_event` restituisce sempre `{"confirm": "Sto per cancellare «{titolo}» del {quando}. …", "action": …, "args": …}` (anche a voce). `add_calendar_event` risponde `"Ho aggiunto «{titolo}» {quando}."` in italiano via `lang`.

- [ ] **Step 1: Test** con `http` finto: URL di consenso contiene solo `SCOPE` e `code_challenge_method=S256`; `list_events` interroga ogni calendario di `calendars()` con `singleEvents=true&orderBy=startTime` e distingue `date` (tutto il giorno) da `dateTime`; refresh su 401 e retry una volta; `delete_calendar_event` produce un `confirm` e non chiama l'API finché non c'è il sì; senza collegamento `calendar_events` usa ancora l'ICS (test esistenti invariati).
- [ ] **Step 2: FAIL** · **Step 3: Implementare** (+ guida italiana: progetto Google Cloud, abilita Calendar API, schermata di consenso "Esterno" in modalità test con il proprio account tra i tester, client OAuth "App desktop", scarica JSON in `google_client.json`, esegui il comando `connect`) · **Step 4: PASS**
- [ ] **Step 5: Commit** `git commit -m "Google Calendar: accesso solo al calendario, lettura e scrittura eventi"`

### Task 6: Avvisi del calendario

**Files:**
- Create: `src/ultron/calendar_alerts.py`
- Modify: `src/ultron/server/assistant_tools.py` (`_scheduler`: ogni 5 minuti chiama `calendar_alerts.tick(datetime.now())`, dentro il `try` già esistente)
- Test: `tests/test_calendar_alerts.py`

**Interfaces:**
- Consumes: `gcal_link.list_events`, `Event` (Task 5), `notify.notify` (Task 1).
- Produces: `def tick(now: datetime, events: Callable[[datetime, datetime], list[Event]] = gcal_link.list_events, send: Callable[..., bool] = notify.notify) -> None`

Regole: riepilogo se `now` è tra 21:00 e 23:59 e domani ci sono eventi → chiave `summary:<data di domani>`, testo `📅 Domani: 08:00 Matematica (aula 3) · 10:00 Storia · 15:30 Palestra` (eventi "tutto il giorno" all'inizio come `Tutto il giorno: Gita`). Riepilogo con `due` = 23:59:59 di oggi. Avviso per ogni evento con orario e `0 < inizio - now ≤ 15 min` → chiave `event:<id>:<inizio ISO>:15min`, `due = inizio`, testo `⏳ Tra {minuti} min: {titolo}` + `, {luogo}` se c'è. Calendario non collegato → `tick` non fa nulla.

Precisazione sulla regola dei 10 minuti **[scelta del piano]**: per gli avvisi degli eventi conta l'evento, non l'orario dell'avviso. Si manda finché l'evento non è iniziato (`due=None`), quindi un PC acceso alle 9:58 avvisa ancora "Tra 2 min". La regola "scaduto da più di 10 minuti → scartato" vale per il riepilogo serale (dopo le 23:59 non parte più). Per i promemoria: un promemoria scattato mentre il PC era spento arriva lo stesso, in ritardo, con "(era per le HH:MM)", perché perderlo in silenzio sarebbe peggio.

- [ ] **Step 1: Test**: nessun evento domani → nessun riepilogo; riepilogo inviato una sola volta anche con due `tick` alle 21:00 e 21:05; evento alle 10:00 → avviso con `tick` alle 9:47 ("Tra 13 min"), nessun avviso alle 9:40; stesso evento spostato alle 10:30 → nuovo avviso alle 10:17 (chiave diversa), nessun secondo avviso per le 10:00; evento "tutto il giorno" → nessun avviso a 15 min; `tick` alle 9:58 per un evento delle 10:00 mai avvisato → avviso "Tra 2 min"; `tick` alle 10:01 → nessun avviso (evento iniziato).
- [ ] **Step 2: FAIL** · **Step 3: Implementare** · **Step 4: PASS**
- [ ] **Step 5: Commit** `git commit -m "Avvisi del calendario: riepilogo alle 21 e 15 minuti prima"`

### Task 7: Altre notifiche e controllo nella checklist

**Files:**
- Modify: `src/ultron/server/assistant_tools.py` (`_scheduler`: batteria), `src/ultron/server/ultron_brain.py` (nei due punti di ricaduta sul modello locale ~570 e ~650: se l'eccezione è un `HTTPStatusError` 402/429 → `notify("brain", "☁️ Limite di {provider} raggiunto: uso il modello locale.", key=f"brain:{data}")`), `src/ultron/startup_checks.py` (nuovo `check_whatsapp(ctx)`), `src/ultron/startup_check.py` (passa `extra=[check_whatsapp]` a `run_checks`; dopo l'attesa dei servizi, se `overall != "ok"` e il server risponde, `POST /v1/ultron/notify` con il riassunto), `src/ultron/server/ultron_brain.py` (rotta `POST /v1/ultron/notify` con `_local_only`)
- Create: finestra QR in `src/ultron/whatsapp_qr.py` (tkinter + `qrcode`), aperta dal pulsante "Ricollega (QR)"
- Test: `tests/test_notifications_misc.py`, aggiunte a `tests/test_startup_checks.py`

**Interfaces:**
- Consumes: `notify.notify`, `Link.status` via `GET /v1/whatsapp/status`, `CheckResult`.
- Produces: `def battery_tick(sensors=psutil.sensors_battery, send=notify.notify) -> None` (chiave `battery:<id scarica>`, dove l'id cambia quando la batteria torna in carica); `check_whatsapp(ctx) -> CheckResult` (titolo "WhatsApp"; `ULTRON_WHATSAPP` off → `ok` "Spento"; `qr`/sessione scaduta → `warn` con `fix="relink_whatsapp"`, `fix_label="Ricollega (QR)"`).

Il controllo WhatsApp gira **dopo** che il server è su (il bridge vive nel server): `run_checks(..., extra=[check_whatsapp])` va chiamato in una seconda fase dopo `wait_service("server")`.

- [ ] **Step 1: Test**: batteria 14% scollegata → una notifica; seconda lettura 13% → nessuna; ricarica e nuova scarica → nuova notifica; 402 dal provider → una notifica al giorno; `check_whatsapp` con stato `qr` → `warn` + `relink_whatsapp`; con `off` → `ok`.
- [ ] **Step 2: FAIL** · **Step 3: Implementare** · **Step 4: PASS**
- [ ] **Step 5: Commit** `git commit -m "Notifiche di batteria, limite del cervello, avvio; WhatsApp nella checklist"`

### Task 8: Guida, configurazione e prova reale

**Files:**
- Create: `docs/user-guide/whatsapp-it.md` (collegamento QR, rischio di blocco con Baileys, notifiche silenziose nella chat con sé stessi, come passare a un secondo numero, comandi d'esempio, STOP)
- Modify: `README.md` (rimando alle due guide), file delle chiavi dell'utente (aggiungere `ULTRON_WHATSAPP=on`, `ULTRON_WHATSAPP_TARGET=self` solo con il suo consenso)

- [ ] **Step 1: Suite**: `uv run pytest -q` e `npm test` nel bridge → PASS.
- [ ] **Step 2: Installazione del bridge**: `cd src/ultron/channels/whatsapp_baileys_bridge && npm install && npm run build`.
- [ ] **Step 3: Prova reale con l'utente** (richiede il suo telefono): collegamento QR · "ricordami tra 2 minuti di bere" → promemoria in chat · "cosa ho domani?" · "chiudi la calcolatrice" → piano + SÌ → eseguito · "crea un evento domani alle 18 Palestra" → SÌ → compare su Google Calendar · un amico scrive all'utente → Ultron non reagisce · STOP durante un Pilot remoto.
- [ ] **Step 4: Commit** `git commit -m "Guide italiane per WhatsApp e Google Calendar"`
