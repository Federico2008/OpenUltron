# Design: italiano parlato, avvio chiaro, WhatsApp + Google Calendar, rimozione del mining

Data: 2026-12-21 · Branch: `feature/italiano-whatsapp-avvio` · Stato: bozza da approvare

Quattro progetti indipendenti sul fork locale di OpenUltron, da costruire in quest'ordine:

1. Rimozione del mining di criptovalute (piccolo)
2. Avvio chiaro con checklist (medio)
3. Italiano come lingua parlata (medio-grande)
4. Notifiche e comandi via WhatsApp + Google Calendar in lettura/scrittura (grande)

Le decisioni prese dall'utente sono segnate **[utente]**; quelle prese dal progettista sono segnate **[scelta]** e si possono correggere.

---

## Perché

L'utente è italiano, usa Ultron su un portatile Windows senza GPU dedicata (Intel Iris Xe, inferenza solo CPU), con OpenRouter come cervello cloud e `qwen3.5:2b` su Ollama come riserva. Al primo tentativo `Start Ultron.cmd` non è partito e non ha lasciato traccia (nessun `desktop.log`): un errore invisibile. Vuole:

- parlare con Ultron in italiano;
- capire subito perché l'avvio fallisce e, quando si può, che si ripari da solo;
- ricevere promemoria/avvisi sul telefono via WhatsApp (non Telegram) e poter comandare Ultron da lì;
- che il codice di mining di criptovalute sparisca dal progetto.

## Obiettivi

- Conversazione vocale interamente in italiano: attivazione, trascrizione, risposte, voce, comandi istantanei, conferme.
- Ogni avvio mostra cosa sta succedendo; ogni fallimento ha una causa leggibile in italiano e un rimedio.
- Notifiche WhatsApp affidabili (nessun doppione, nessuna perdita al riavvio) e comandi da WhatsApp sicuri.
- Il mining non esiste più nel codice, e un test se ne accorge se un aggiornamento lo reintroduce.

## Non obiettivi

- Tradurre l'interfaccia grafica dell'HUD (pulsanti, impostazioni): si traduce solo ciò che si **sente** e ciò che arriva su WhatsApp.
- Riconoscimento automatico della lingua / modalità bilingue **[utente: solo italiano]**.
- Strumenti per lo studio (Pomodoro, flashcard, orario lezioni) **[utente: esclusi]**.
- Rimuovere Telegram: il codice resta, spento se `TELEGRAM_BOT_TOKEN` è vuoto **[scelta]**.
- Pilot su macOS/Linux, installer con un clic.

## Anti-obiettivi (sarebbe un fallimento anche se "funziona")

- La finestra di avvio o le notifiche emettono suoni: l'utente spesso è in classe.
- Ultron legge, salva o manda al modello AI messaggi WhatsApp di chat diverse da "Messaggio a te stesso".
- Ultron scrive su WhatsApp a qualcuno che non sia l'utente stesso.
- Un'azione rischiosa parte da WhatsApp senza un "SÌ" esplicito e recente.
- La risposta vocale in italiano diventa così lenta da far preferire l'inglese.
- Il riparatore automatico tocca il file delle chiavi o scarica gigabyte senza chiedere.

## Vincoli

- Windows 10/11, Python 3.13 in `.venv` (uv), Node 26, nessuna GPU utilizzabile per Whisper.
- Il progetto riceve aggiornamenti da OpenUltron/OpenJarvis: preferire **moduli nuovi e piccoli** e modifiche minime ai file grandi (`ultron_brain.py` 2470 righe, `ultron_desktop.py` 1365 righe) per ridurre i conflitti di merge.
- Segreti (chiavi, sessione WhatsApp, token Google) solo in `~/.openjarvis/`, mai nella repo, mai nei log (il modulo `server/ultron_safety.py` già offusca i valori noti: le nuove variabili segrete vanno aggiunte alla sua lista).
- Il nome dell'utente (`ULTRON_CREATOR`) non deve mai arrivare al modello cloud: va sostituito solo all'ultimo passaggio (voce, invio WhatsApp), come già fa `TelegramChannel.send`.

---

## Approcci considerati

### WhatsApp (l'unica parte con alternative reali)

| Approccio | Pro | Contro |
|---|---|---|
| **Bridge Baileys già nella repo** (`channels/whatsapp_baileys_bridge`, Node, collegamento via QR) | Già presente e mantenuto a monte; leggero; Node già installato; bidirezionale | Non ufficiale (rischio blocco account); va esteso per vocali e filtro della chat |
| whatsapp-web.js (Chrome nascosto) | Più robusto ai cambi di WhatsApp | ~300 MB di RAM in più su un portatile; dipendenza nuova |
| neonize (Python, whatsmeow) | Niente Node | Da integrare da zero, ignora quanto già esiste |
| API Cloud ufficiale Meta (`channels/whatsapp.py`) | Nessun rischio di blocco | Account Business, numero dedicato, modelli approvati per i messaggi spontanei, a pagamento dopo la quota gratuita |

**Scelto: bridge Baileys [utente ha approvato].**

### Altre parti

Una sola strada sensata in ciascuna: estendere il codice esistente (Whisper/faster-whisper, Edge TTS, `gcalendar.py` + `google_auth.py`, scheduler di `assistant_tools.py`, conferme `_DRAFTS` del cervello). Riscriverle o sostituire librerie non porterebbe benefici all'utente.

---

## Parte 1 — Rimozione del mining

**Decisione [utente]:** rimozione completa + test di guardia.

### Da rimuovere

- Pacchetto `src/ultron/mining/` (inclusi `pools/`).
- Comandi `src/ultron/cli/mine_cmd.py`, `src/ultron/cli/pearl_cmd.py` e la loro registrazione in `src/ultron/cli/__init__.py` (`mine`, `pearl`); voci correlate in `cli/hints.py`.
- Riferimenti in `core/config.py` (sezione di configurazione mining), `core/registry.py`, `core/types.py`, `engine/_discovery.py`, `telemetry/store.py` (campi/metriche mining), `cli/eval_cmd.py`, `evals/cli.py`, `evals/core/config.py`.
- Extra in `pyproject.toml`: `mining-pearl-vllm`, `mining-pearl-cpu` e qualunque altro extra/gruppo Pearl; rigenerare `uv.lock`.
- Script `scripts/mining/`, `scripts/pearl/`.
- Documentazione: `docs/user-guide/mining*.md`, `docs/user-guide/pearl.md`, `docs/development/mining*.md`, `docs/development/pearl-model-enablement.md`, `docs/design/2026-05-05-*pearl*`; voci in `mkdocs.yml`, `docs/user-guide/cli.md`, `docs/user-guide/evaluations.md`, `REVIEW.md`, `CODE_OF_CONDUCT.md` se citano il mining.
- `.github/ISSUE_TEMPLATE/pearl_model_validation.yml`.
- Test: `tests/mining/`, `tests/pearl/`, `tests/cli/test_mine_cmd.py`, `tests/cli/test_pearl_cmd.py`; aggiornare i test che citano il mining (`tests/conftest.py`, `tests/core/test_config.py`, `tests/core/test_registry.py`, `tests/engine/test_discovery.py`, `tests/telemetry/test_store.py`, `tests/cli/test_hints.py`, `tests/cli/test_config_utf8.py`, `tests/evals/test_use_case_benchmarks.py`, e gli altri che emergono).

### Da NON toccare

- `evals/datasets/research_mining.py`, `evals/scorers/research_mining.py` e le config `use_case_*.toml` che li citano: "research mining" qui significa estrarre informazioni da documenti, non criptovalute. Il costruttore verifica caso per caso: se un file cita sia "research_mining" sia Pearl, si rimuove solo la parte Pearl.

### Test di guardia (`tests/test_no_crypto_mining.py`)

Fallisce se:
- `import ultron.mining` riesce;
- la CLI `ultron` espone un comando `mine` o `pearl`;
- `pyproject.toml` contiene extra o dipendenze con `pearl` / `mining-pearl`;
- un file sotto `src/` contiene (senza distinzione di maiuscole) `pearl`, `prl1q`, `prl1p`, `pearld`, `miner` fuori da una lista esplicita di eccezioni (i file `research_mining`). `miner` va cercato come parola intera, così `TrainingDataMiner` in `src/ultron/learning/` (che non c'entra con le criptovalute) non fa scattare il test.

Il messaggio d'errore dice in italiano: "Un aggiornamento ha reintrodotto codice di mining: vedi docs/superpowers/specs/...".

### Fatto quando

`uv run pytest` passa, `ultron --help` non mostra `mine`/`pearl`, il test di guardia passa e fallisce se si ripristina a mano un file di mining.

---

## Parte 2 — Avvio chiaro con checklist

**Decisioni [utente]:** finestrella con checklist che si chiude da sola se tutto va bene; in caso di errore resta aperta con causa in italiano, rimedio, pulsanti *Apri log*, *Copia errore*, *Riprova*. Ripara da sola le cose sicure, chiede per il resto, non tocca mai le chiavi.

### Come funziona oggi

`Start Ultron.cmd` lancia `.venv\Scripts\pythonw.exe -m ultron.ultron_desktop --open` (nessuna console). `main()` configura il log solo dopo gli import; un errore prima (venv mancante, import rotto) non lascia traccia. `ensure_services()` aspetta fino a 180 s OmniRoute e il server senza dire nulla.

### Cosa vede l'utente

```
┌─ Avvio di Ultron ──────────────────────┐
│ ✔ Python e dipendenze                  │
│ ✔ File delle chiavi                    │
│ ✔ Chiave OpenRouter valida             │
│ ✔ Ollama e modello locale              │
│ … Server di Ultron (12 s)              │
│ · Interfaccia (HUD)                    │
│ · Microfono                            │
│ · WhatsApp                             │
│                                        │
│ [Apri log] [Copia errore] [Riprova]    │
└────────────────────────────────────────┘
```

Tutto verde → la finestra si chiude dopo 2 s **[scelta]** e compaiono sfera e HUD come oggi. Errore → la riga diventa ✖, sotto compare una riga in italiano "Perché" e una "Cosa fare", più un pulsante *Ripara* quando esiste una riparazione che richiede consenso. Nessun suono, mai.

### Componenti

- **`Start Ultron.cmd`**: prima di tutto verifica che `.venv\Scripts\pythonw.exe` esista; se manca mostra una finestra di messaggio Windows (via `powershell -NoProfile -Command [System.Windows.MessageBox]...` o `mshta`) con "Ultron non è installato completamente: esegui `uv sync ...`". Poi lancia `pythonw -m ultron.startup_check --open`.
- **`src/ultron/startup_check.py`** (nuovo, tkinter come la sfera):
  - Prima riga del modulo: configura un log `~/.openjarvis/startup.log` usando solo la libreria standard, e avvolge tutto in un `try` che, su qualunque eccezione (anche `ImportError`), mostra la finestra con l'errore. Così nessun fallimento resta invisibile.
  - Esegue i controlli in un thread, aggiorna la finestra, poi avvia `ultron_desktop` (stesso processo o processo figlio, a scelta del costruttore, purché il mutex "una sola copia" e il watchdog esistenti continuino a funzionare).
- **`ultron_desktop.py`**: modifiche minime: `ensure_services()` riporta i suoi progressi a una callback opzionale invece di dormire in silenzio; nessun cambiamento di comportamento se lanciato direttamente.

### Controlli e riparazioni

| Controllo | Errore → messaggio | Riparazione |
|---|---|---|
| Python + import di `ultron` | "Mancano dei pacchetti di Python" + nome del modulo | Nessuna automatica: mostra il comando `uv sync ...` da copiare |
| File `cloud-keys.env` | assente / provider senza chiave | Nessuna: dice quale riga compilare e apre il file nel Blocco note solo col pulsante |
| Chiave del provider | OpenRouter: `GET /api/v1/key` (timeout 5 s); altri provider: una chiamata `models` leggera | Nessuna. 401 → "chiave sbagliata o revocata"; 402/429 → "credito o limite esaurito: userò il modello locale"; rete assente → avviso giallo, non errore |
| Ollama | non risponde su 11434 | **Automatica**: avvia `ollama serve` nascosto se `ollama.exe` è installato |
| Modello locale | `OMNIROUTE_LOCAL_FALLBACK` non presente | **Con consenso**: pulsante "Scarica (2,7 GB)" con barra di avanzamento |
| Copia di Ultron bloccata | mutex `Local\UltronDesktop` preso ma `/v1/speech/health` non risponde entro 10 s | **Automatica**: termina solo processi `pythonw/python` il cui comando contiene `ultron.ultron_desktop` |
| Porte 8000/5173 occupate | già gestito da `_pick_port` | **Automatica** (esistente): mostra "uso la porta 8001" come info |
| Server di Ultron | non sale entro 90 s **[scelta, oggi 180]** | Mostra le ultime 15 righe di `server.log` sotto "Copia errore" |
| HUD (Vite) | non sale | Come sopra, con il log di Vite |
| Microfono | nessun dispositivo di input (`pick_mic`) | Nessuna: "Collega o abilita un microfono"; Ultron parte comunque (HUD e WhatsApp funzionano) |
| WhatsApp (se attivo) | bridge non connesso / sessione scaduta | Con consenso: pulsante "Ricollega (QR)" |
| OmniRoute | solo se configurato, come oggi | Automatica (esistente) |

Gli errori bloccanti sono solo: Python/import, server che non sale. Tutto il resto è avviso: Ultron parte comunque **[scelta]**.

Se WhatsApp è collegato e l'avvio fallisce dopo che il bridge è salito, la checklist manda anche il messaggio d'errore su WhatsApp (Parte 4) **[scelta]**.

### Fatto quando

- Venv rinominato per prova → finestra di Windows con il messaggio, nessun silenzio.
- Modulo con errore di sintassi simulato → finestra checklist con l'eccezione e `startup.log` scritto.
- Ollama spento → riacceso da solo, riga verde.
- Chiave OpenRouter sbagliata → ✖ con "chiave sbagliata", Ultron parte comunque sul modello locale.
- Test unitari per ogni controllo con dipendenze finte (rete, processi, porte), senza aprire finestre.

---

## Parte 3 — Italiano come lingua parlata

**Decisioni [utente]:** solo italiano, con impostazione; modello di trascrizione `small` con attesa ridotta il più possibile; voce Diego con effetto metallico, tono formale, si rivolge all'utente col nome ("Sì, Federico?").

### Impostazione

`ULTRON_LANGUAGE=it` in `cloud-keys.env` (valori `it` | `en`; predefinito `en` nel codice per restare compatibili con gli aggiornamenti, ma `it` nell'installazione dell'utente). Un modulo nuovo `src/ultron/lang.py` espone `LANG` e un piccolo dizionario di frasi fisse `t("yes_sir")` in it/en, così i file grandi cambiano poco.

### Cosa cambia, pezzo per pezzo

| Pezzo | Oggi | Con `it` |
|---|---|---|
| Parola di attivazione | Whisper `tiny.en`, `language="en"`, hotword "Ultron" | Whisper `tiny` multilingue, `language="it"`, hotword "Ultron". `_WAKE_PREFIX` accetta anche "ehi / ok / ciao Ultron" e le storpiature italiane frequenti ("Ultròn", "Altron", "Ultrón", "Ultra") — da tarare con i test audio sotto |
| Trascrizione | `base.en`, `language="en"` | `small` (sovrascrivibile con `ULTRON_DESKTOP_STT`), `language="it"`; `_STT_HINTS` in italiano con i nomi propri usati (Ultron, Gmail, WhatsApp, calendario, promemoria, YouTube, Chrome) |
| Allucinazioni Whisper | lista inglese ("Thank you.") | aggiunte quelle italiane tipiche: "Sottotitoli creati dalla comunità Amara.org", "Grazie per la visione", "Sottotitoli a cura di…" |
| Stop | "stop" | anche "basta", "fermati", "zitto", "silenzio" |
| Voce | Edge TTS `en-US-ChristopherNeural` + effetto | `it-IT-DiegoNeural` + stesso effetto (`ULTRON_FX` invariato). Verificare la nota a `ultron_voice.py:24` (trucco di pronuncia con voce hindi) e disattivarlo per l'italiano se non serve |
| Frasi fisse | "Yes, sir?" ecc. | "Sì, Federico?" ecc., col nome da `ULTRON_CREATOR` sostituito localmente; se vuoto, "Sì?" |
| Cervello | prompt di sistema in inglese | aggiunta al prompt di guardia: "Rispondi sempre in italiano, con frasi brevi adatte a essere lette ad alta voce. Rivolgiti all'utente con tono formale ma chiamandolo per nome (il nome viene inserito localmente: usa la parola segnaposto)." La sostituzione del nome riusa il meccanismo esistente (`created by my creator` → nome reale all'ultimo passaggio) |
| Data/ora nel prompt | `%A %d %B` in inglese | nomi di giorni e mesi in italiano (dizionario, non `locale`, per non dipendere dalle impostazioni di Windows) |
| Conferme | `_YES` / `_NO` / `_YES_AND` in inglese/hindi | aggiunti "sì/si, certo, vai, conferma, confermo, fallo, procedi, ok" e "no, annulla, lascia stare, lascia perdere, fermati, non farlo" |
| Comandi istantanei | 58 schemi inglesi in `_INSTANT` | per ognuno un equivalente italiano (es. "alza/abbassa il volume", "muto", "pausa", "riprendi", "prossima/precedente", "che ore sono", "che giorno è", "luminosità al 50", "blocca il PC", "apri Chrome", "modalità pilota", "esci dalla modalità pilota", "modalità visione", "modalità umanoide", "torna alla sfera", "scorri giù/su", "prossima scheda"). Gli schemi inglesi restano (costo zero) **[scelta]** |
| Meteo | geocoding `language="en"` | `language="it"` |
| Voice ID | 3 frasi inglesi in `voice_id.LINES` | 3 frasi italiane di lunghezza simile, che contengono "Ultron" |
| Pilot | conferme vocali in inglese | stesse liste `_YES/_NO` italiane; i messaggi di stato di Pilot passano da `lang.t()` |

Le descrizioni degli strumenti per il modello restano in inglese (il modello le capisce comunque, e tradurle crea conflitti con gli aggiornamenti) **[scelta]**.

### Ridurre l'attesa con `small` su CPU **[scelta, tecnica]**

Precisione minima: **WER ≤ 15%** sulle clip del benchmark e **≥ 95%** dei comandi istantanei riconosciuti esattamente **[scelta]**.

Obiettivo di velocità: per una frase di ~4 s, **≤ 2,0 s** dalla fine del parlato all'inizio del "pensiero" su questo PC (riferimento: con `small` non ottimizzato ci si aspetta ~2,5–3,5 s).

1. **Caricamento anticipato**: entrambi i modelli caricati e "scaldati" con 1 s di silenzio all'avvio (in parallelo alla checklist), così la prima frase non paga il caricamento.
2. **Beam adattivo**: `beam_size=1` per clip < 2,5 s (comandi brevi), `beam_size=3` oltre, invece di 5 fisso. Da validare: se l'accuratezza sui test cala di oltre 5 punti, tornare a 5 per le frasi lunghe.
3. **Trascrizione anticipata**: alla prima pausa breve (≥ 350 ms) parte una trascrizione speculativa di quanto detto finora; se l'utente non riprende a parlare entro `pause_s`, quel risultato è già pronto. Se riprende, si scarta. Su CPU è il guadagno più grosso, perché sovrappone calcolo e attesa.
4. **Fine del parlato più rapida**: VAD di faster-whisper (Silero) per rilevare la fine invece della sola soglia di volume; `pause_s` tarato (oggi da impostazioni) cercando il valore minimo che non tronca le frasi nei test.
5. **Thread**: `cpu_threads` = numero di core fisici (oggi 2 per il wake model, predefinito per stt); `compute_type="int8"` invariato.
6. **Riscontro immediato**: la sfera passa a "sto pensando" nell'istante in cui finisce il parlato (già così) — nessun suono aggiunto, coerente con l'anti-obiettivo.

Se nonostante tutto il bersaglio non si raggiunge, il costruttore lo dice con i numeri e propone `base` per la sola parola di attivazione+comandi brevi e `small` per le frasi lunghe — senza decidere da solo.

### Test senza microfono

- Script `scripts/bench_stt_it.py`: genera ~20 clip italiane con Edge TTS (Diego, Isabella, Giuseppe; frasi tipo "Ultron, che tempo fa a Milano?", "ricordami di chiamare la mamma alle sette", "modalità pilota"), le passa a wake+stt e stampa precisione (WER) e tempi. Le clip non si committano.
- Test unitari: `_WAKE_PREFIX`, `_HALLUCINATION`, `_STOP`, `_YES/_NO`, e tutti i comandi istantanei italiani (estendendo l'auto-test esistente a `ultron_brain.py:2436` e `ultron_desktop.py --check`).

### Fatto quando

Con `ULTRON_LANGUAGE=it`: tutti i test passano, il benchmark mostra WER e tempi accettabili (bersaglio sopra), una conversazione reale in italiano funziona (prova manuale dell'utente). Con `en` il comportamento è identico a oggi.

---

## Parte 4 — WhatsApp + Google Calendar

**Decisioni [utente]:**
- WhatsApp collegato al **numero dell'utente**, chat "Messaggio a te stesso" (notifiche silenziose, accettato); in futuro forse un secondo numero.
- Su WhatsApp arrivano: promemoria, eventi in arrivo, problemi del PC/di Ultron; e si può comandare Ultron (testo e vocali).
- Da WhatsApp Ultron può fare **tutto**, ma ogni azione rischiosa chiede "Rispondi SÌ".
- Google Calendar in **lettura e scrittura vera**.
- Avvisi eventi: **riepilogo la sera prima alle 21 + avviso 15 minuti prima** di ciascun evento.

### Architettura

```
 telefono ── WhatsApp ──▶ bridge Baileys (Node, processo figlio)
                              │  JSON per riga su stdin/stdout
                              ▼
                 src/ultron/whatsapp_link.py  (nuovo)
                   ├─ filtro: solo chat con sé stessi
                   ├─ vocali → Whisper (stessa lingua) → testo
                   ├─ comandi → ultron_brain.reply(conv="whatsapp", …)
                   └─ notify(kind, text)  ◀── promemoria, calendario, checklist, Pilot, batteria
```

### Bridge (`channels/whatsapp_baileys_bridge`)

- `npm install` nella cartella del bridge durante l'installazione (aggiungere al README/checklist).
- Sessione salvata in `~/.openjarvis/whatsapp/` (mai nella repo; aggiungere a `.gitignore` per sicurezza anche se fuori repo).
- **Filtro nel bridge stesso** (Node, prima di inviare a Python): inoltra solo messaggi della chat il cui JID è quello dell'account collegato. Tutti gli altri messaggi vengono scartati senza log. Doppia verifica in Python.
- Estensioni del protocollo: ricezione vocali (scarica l'audio .ogg/opus e lo passa come percorso temporaneo, cancellato dopo la trascrizione), invio di immagini (screenshot di Pilot, vedi sotto), evento `qr` per il collegamento, evento `status` (connesso/scollegato/sessione scaduta).
- **Messaggi arrivati mentre Ultron era spento [scelta]**: al ricollegamento Baileys consegna i messaggi arretrati. I comandi più vecchi di 5 minuti **non vengono eseguiti**: Ultron risponde una sola volta `🤖 Ero spento: non ho eseguito i messaggi delle 14:02–14:40. Ripeti quello che ti serve ancora.` Vale anche per `SÌ` e `STOP` arretrati.
- **Anti-loop**: Python ricorda gli ID dei messaggi inviati da Ultron (ultimi 200, in memoria e su disco) e ignora quelli in arrivo con lo stesso ID; inoltre ogni messaggio di Ultron inizia con `🤖` e i messaggi che iniziano così vengono ignorati.
- Collegamento: dalla checklist o da Impostazioni → WhatsApp → "Collega": mostra il QR in una finestra tkinter (dal testo QR, libreria `qrcode` già comune) da inquadrare con WhatsApp → Dispositivi collegati.

### Configurazione (`cloud-keys.env`)

```ini
ULTRON_WHATSAPP=on            # off = tutto spento
ULTRON_WHATSAPP_TARGET=self   # in futuro: +39... del secondo numero
```

Con un secondo numero in futuro: il bridge si collega al numero di Ultron, `TARGET` diventa il numero dell'utente, e il filtro accetta comandi solo da quel numero. Il codice va scritto con questo caso già previsto (una funzione `is_owner_chat(jid)`), anche se oggi si usa solo `self` **[scelta]**.

### Notifiche (`notify(kind, text)`)

Sostituisce le chiamate dirette a `_telegram()` in `assistant_tools.py`; invia a WhatsApp e, se configurato, anche a Telegram. Il **riassunto del mattino** esistente **non** va su WhatsApp (l'utente non l'ha scelto); resta solo su Telegram se configurato.

| Tipo | Quando | Testo d'esempio |
|---|---|---|
| Promemoria | all'ora impostata | `🤖 ⏰ Promemoria: chiamare la mamma` |
| Riepilogo serale | ogni giorno alle 21:00, se domani ci sono eventi **[scelta: niente messaggio se vuoto]** | `🤖 📅 Domani: 08:00 Matematica (aula 3) · 10:00 Storia · 15:30 Palestra` |
| Evento imminente | 15 min prima di ogni evento con orario (non gli eventi "tutto il giorno") | `🤖 ⏳ Tra 15 min: Matematica, aula 3` |
| Avvio fallito | dalla checklist, se il bridge è su | `🤖 ⚠️ Ultron non è partito: server non raggiungibile. Dettagli nel log.` |
| Pilot in attesa | quando Pilot chiede conferma o si ferma | `🤖 🖱️ Pilot aspetta: confermi il clic su "Invia"? Rispondi SÌ` |
| Batteria | < 15% e non in carica, una volta per scarica **[scelta]** | `🤖 🔋 Batteria al 12%` |
| Cervello cloud esaurito | quando il provider risponde 402/429 e si passa al modello locale, una volta al giorno | `🤖 ☁️ Limite di OpenRouter raggiunto: uso il modello locale.` |

- **Nessun doppione e nessuna perdita**: ogni notifica programmata ha una chiave (es. `evento:<id>:<inizio>:15min`) salvata nel kv esistente (`_kv` in `assistant_tools.py`) prima dell'invio; al riavvio non si rimanda ciò che è già stato inviato, e gli avvisi scaduti da più di 10 minuti si scartano invece di arrivare in ritardo **[scelta]**.
- Il nome dell'utente viene sostituito all'invio (ultimo passaggio), come per la voce.
- Le notifiche passano da `ultron_safety.redact()` prima dell'invio.

### Comandi da WhatsApp

- Testo e vocali dalla chat con sé stessi → `ultron_brain.reply(conv="whatsapp", …)`. Risposte **solo testo** (niente audio) **[scelta]**.
- Il prompt di sistema per questa conversazione aggiunge: "L'utente scrive da WhatsApp e non è necessariamente davanti al PC."
- **Azioni rischiose** (richiedono "SÌ"): Pilot, `desktop_*`, `browser_*` che cliccano o scrivono, `open_file`, `move_file`, `close_app`, `clean_temp_files`, `set_startup_app`, `power`, `self_dev`, `bugbounty_scan`, creazione/modifica/cancellazione di eventi del calendario, bozze email. Non rischiose: domande, meteo, ricerca, lettura calendario/email, promemoria, `system_status`, `lock_pc`, `read_screen`.
- **Granularità della conferma [utente]: un SÌ per compito.** Quando il modello, in una richiesta da WhatsApp, vuole usare il primo strumento rischioso, il cervello non lo esegue: chiede al modello (o costruisce) un **piano** in poche righe e lo manda: `🤖 Sto per: aprire Gmail in Chrome e rispondere a Marco "Ci vediamo alle 5". Rispondi SÌ per confermare (scade tra 2 minuti).` Con il SÌ, il ciclo degli strumenti **riprende** per quella richiesta con uno stato "approvato per questo compito" (nuovo; oggi `_approved` in `server/ultron_brain.py:867` esegue una sola azione e non riprende il ciclo — va esteso). Durante il compito approvato serve un **nuovo SÌ** solo per:
  - azioni definitive: inviare (email, messaggi, post), cancellare, comprare/pagare, installare, spegnere/riavviare (`power`);
  - azioni chiaramente fuori dal piano approvato (altra app, altro destinatario, altro file).
  Il permesso scade a fine compito, con `STOP`, o dopo 10 minuti **[scelta]**. Un messaggio diverso da sì/no mentre si attende un SÌ annulla l'attesa.
- Il meccanismo dei draft esistente (`_DRAFTS`, `PENDING_SECONDS=120`) resta per l'attesa del SÌ.
- **Pilot da remoto**: l'utente non può premere Esc. Quindi: un messaggio `STOP` (o "fermati", "basta") ferma Pilot subito; Pilot manda uno screenshot della finestra alla fine del compito e quando chiede conferma, **mai** se è visibile un campo password (la regola esiste già in Pilot); se Pilot va oltre il limite di schermate, chiede su WhatsApp invece che a voce.
- Le regole esistenti restano: niente password, PIN o carte, conferme per acquisti/invii/cancellazioni/installazioni.

### Google Calendar

- Riusa `connectors/gcalendar.py` + `connectors/google_auth.py`. Nota: oggi il connettore chiede **tutti** gli scope Google insieme (`GOOGLE_ALL_SCOPES` in `connectors/oauth.py:57`: calendar completo, gmail.modify, drive, contatti, tasks), non `calendar.readonly` come dice la sua docstring. **[scelta, privacy]**: il consenso di Ultron chiede **solo** `calendar.events` (lettura e scrittura degli eventi). Per non toccare la lista condivisa (conflitti con gli aggiornamenti), il flusso OAuth accetta una lista di scope come parametro e Ultron passa la sua; `GOOGLE_ALL_SCOPES` resta invariata per gli altri usi del framework.
- **Quali calendari [scelta]**: avvisi e riepilogo usano solo il calendario **principale**. `ULTRON_CALENDARS=` (ID separati da virgola) aggiunge altri calendari, per esempio quello della scuola. Festività, compleanni e calendari condivisi da altri sono esclusi finché non li aggiungi.
- Configurazione guidata in italiano (`docs/user-guide/google-calendar-it.md`): progetto su Google Cloud, abilitare Calendar API, client OAuth "App desktop", scaricare il JSON in `~/.openjarvis/google_credentials.json`, poi `uv run ultron connect gcalendar` (o pulsante nelle impostazioni) per il consenso. Token salvato in `~/.openjarvis/`. L'app OAuth resta in modalità "test" con l'utente come tester (niente verifica Google).
- Strumenti del cervello aggiornati:
  - `calendar_events` legge dall'API (il link iCal resta come riserva se l'API non è configurata).
  - `add_calendar_event` crea davvero l'evento (oggi apre il browser).
  - Nuovi `update_calendar_event` e `delete_calendar_event` (cancellazione: sempre con conferma, anche a voce).
- Fuso orario: quello di Windows (Europe/Rome).
- Lo scheduler esistente (`_scheduler` in `assistant_tools.py`) controlla il calendario ogni 5 minuti per gli avvisi e alle 21:00 per il riepilogo.

### Rischi da sapere

- Baileys non è ufficiale: WhatsApp può bloccare un account che lo usa. Con il numero principale il rischio riguarda quell'account. Volumi bassi e messaggi solo a sé stessi lo riducono ma non lo annullano. Documentarlo nella guida e nella finestra di collegamento.
- Le notifiche in "Messaggio a te stesso" non fanno suonare il telefono (accettato).

### Fatto quando

- Test unitari con un bridge finto (processo che parla il protocollo JSON): filtro chat, anti-loop, vocali, conferma SÌ/scadenza, STOP di Pilot, deduplica notifiche, riepilogo serale vuoto/pieno.
- Test del connettore Calendar con risposte HTTP registrate (nessuna chiamata reale nei test).
- Prova manuale dell'utente: collegamento QR, promemoria che arriva, "cosa ho domani?" da WhatsApp, un'azione rischiosa confermata con SÌ, un evento creato da WhatsApp che compare su Google Calendar.

---

## Lasciato al costruttore

- Dettagli dell'interfaccia tkinter della checklist e della finestra QR, purché rispettino lo schizzo e l'anti-obiettivo "nessun suono".
- Come avviare `ultron_desktop` dalla checklist (stesso processo o figlio), mantenendo mutex e watchdog.
- Elenco esatto delle storpiature della parola di attivazione e valori di `pause_s`/beam, tarati sul benchmark.
- Formato del protocollo esteso del bridge.
- Ordine interno dei commit, purché ogni parte arrivi con i suoi test e `uv run pytest` passi a ogni parte completata.
