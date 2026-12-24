<div align="center">

<img src="assets/ultron-banner.png" alt="Ultron: la sfera neurale rossa accanto alla scritta ULTRON" width="820">

# Ultron, l'assistente vocale per Windows che parla italiano

Dici "Ultron", chiedi, e lui risponde a voce o fa il lavoro sul PC.

[![Licenza](https://img.shields.io/badge/licenza-Apache%202.0-green)](LICENSE)
[![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6)](#installazione)

<img src="assets/ultron-finestra.png" alt="La finestra di Ultron: la conversazione a sinistra, la sfera al centro, lo stato del PC a destra" width="820">

</div>

Questa versione è pensata per **usare poca memoria**: i modelli che pensano stanno nel
cloud (NVIDIA, gratis), sul PC resta solo quello che serve ad ascoltare e agire.

## Che cosa sa fare

| Dici | Succede |
|---|---|
| "Ultron, che tempo fa?" | Meteo, ricerche sul web, ora e data, a voce |
| "Ultron, ricordami alle 18 di chiamare mamma" | Promemoria, anche su WhatsApp |
| "Ultron, che cosa ho domani?" | Legge e scrive il tuo Google Calendar |
| "Ultron, ho email nuove?" | Legge Gmail e prepara le bozze: non spedisce mai da solo |
| "Ultron, apri Spotify e alza il volume" | App, siti, file, musica, volume, luminosità |
| "Ultron, che cosa c'è sullo schermo?" | Guarda lo schermo e te lo spiega |
| "Ultron, modalità pilota" | Muove lui mouse e tastiera; **Esc due volte** lo ferma |
| "Ultron, modalità visione" | Guarda quello che gli mostri con la webcam |
| "Ultron, che cosa occupa la RAM?" | L'elenco dei programmi più pesanti, con i consigli |

Impara la tua voce e ignora le altre. Prima di inviare, cancellare, comprare o installare
aspetta il tuo **sì**. Non scrive password né numeri di carta.

## Installazione

Servono Windows 10 o 11, [uv](https://docs.astral.sh/uv/getting-started/installation/),
[Node.js 22 o più recente](https://nodejs.org) e un microfono. In PowerShell:

```powershell
git clone https://github.com/Federico2008/OpenUltron.git
cd OpenUltron
uv sync
cd frontend
npm.cmd install
cd ..
```

### La chiave del modello

1. Entra su [build.nvidia.com](https://build.nvidia.com), apri un modello **Nemotron** e
   premi **Get API Key**. La chiave comincia con `nvapi-` ed è gratuita, con un limite di
   richieste.
2. Crea il file `C:\Users\<tuo nome>\.openjarvis\cloud-keys.env` con dentro:

```ini
ULTRON_LANGUAGE=it
ULTRON_CREATOR=IlTuoNome
NVIDIA_API_KEY=nvapi-...
```

Il file sta fuori dal progetto, quindi non può finire su GitHub. Non incollare mai la
chiave in una chat.

### Avvio

Doppio clic su **`Start Ultron.cmd`**. Ultron parte subito: compaiono la sfera sul desktop e
l'icona vicino all'orologio, mentre una finestra controlla che sia tutto a posto. Clic destro
su una delle due per le opzioni e per chiudere Ultron.

Il primo avvio dopo un aggiornamento dura qualche secondo in più: la finestra viene
costruita una volta sola.

### Aggiornare

Chiudi Ultron, poi nella sua cartella:

```powershell
git pull
uv sync
```

## Quanta memoria usa

Ultron carica i modelli della voce quando parli e li scarica dopo 2 minuti di silenzio. La
finestra, se la chiudi, non pesa più niente: la sfera continua ad ascoltare. Nascosta e con
il microfono spento non fa nessun lavoro.

Per sapere che cosa riempie davvero la RAM, doppio clic su **`Che cosa occupa la RAM.cmd`**
(funziona anche a Ultron chiuso) oppure chiedilo a voce. I soliti sospetti:

- **Ollama.** Con una chiave NVIDIA, Ultron non lo usa più. Se si apre da solo, toglilo da
  *Impostazioni > App > Avvio*. Un modello caricato occupa circa 3 GB.
- **Edge.** *Impostazioni > Sistema e prestazioni*: spegni **Avvio rapido** e l'esecuzione
  in background.

## Le impostazioni

Tutte in `cloud-keys.env`. Solo le prime tre servono davvero.

| Riga | A che cosa serve |
|---|---|
| `ULTRON_LANGUAGE=it` | Ascolta, parla e scrive in italiano |
| `ULTRON_CREATOR=` | Il tuo nome. Resta sul PC: i modelli vedono solo un segnaposto |
| `NVIDIA_API_KEY=` | Il cervello di Ultron |
| `OPENROUTER_API_KEY=`, `GEMINI_API_KEY=` | Riserve gratuite: rispondono se NVIDIA ha raggiunto il limite |
| `ULTRON_PROVIDER=` | Chi risponde per primo: `nvidia`, `openrouter`, `gemini`, `openai`, `claude`, `glm`, `deepseek`, `custom` |
| `ULTRON_BRAIN_MODEL=` | Un altro modello del primo fornitore |
| `ULTRON_LOCAL=on` / `off` | Permette o vieta il modello locale (Ollama, circa 3 GB). Senza questa riga parte solo se non c'è nessuna chiave |
| `ULTRON_STT_IDLE_MIN=2` | Dopo quanti minuti di silenzio i modelli della voce lasciano la memoria |
| `ULTRON_DESKTOP_STT=small` | Il modello che trascrive: `base` pesa meno, `medium` capisce meglio |
| `ULTRON_VOICE=it-IT-DiegoNeural` | La voce. `ULTRON_FX=0` toglie l'effetto metallico |
| `ULTRON_HOME_CITY=` | La città per il meteo |
| `ULTRON_BRIEF_TIME=08:00` | L'ora del riassunto del mattino, `off` per non averlo |
| `ULTRON_DISABLE_DESKTOP_CONTROL=1` | Vieta a Ultron di usare mouse e tastiera |
| `GMAIL_ADDRESS=`, `GMAIL_APP_PASSWORD=` | La posta. Serve una "password per le app", non la tua password: si crea su [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) dopo aver attivato la verifica in due passaggi |

Guide: [WhatsApp](docs/user-guide/whatsapp-it.md) ·
[Google Calendar](docs/user-guide/google-calendar-it.md)

`custom` va bene per qualunque servizio compatibile con le API di OpenAI: aggiungi
`ULTRON_API_BASE=https://.../v1`, `ULTRON_API_KEY=` e `ULTRON_BRAIN_MODEL=`.

## Che cosa esce dal tuo PC

- **Il testo di quello che chiedi** va al modello che hai scelto, con quello che serve per
  rispondere: per esempio gli eventi, se chiedi del calendario. Il tuo nome, le chiavi, i
  codici e i numeri di carta vengono tolti prima.
- **Lo schermo.** Quando chiedi che cosa c'è sullo schermo, una foto dello schermo va al
  modello di visione nel cloud. Con `ULTRON_LOCAL=on` resta sul PC, ma serve Ollama.
- **La webcam.** In modalità visione parte un fotogramma per ogni domanda, mai un video.
- **La voce.** Dalla sfera sul desktop non esce: viene trascritta sul PC. Nella finestra
  puoi scegliere: il browser è più veloce ma usa il servizio di Microsoft o Google,
  Whisper resta sul PC. Le risposte sono lette dalla voce online di Microsoft Edge.
- **L'impronta della tua voce** resta sul PC.

Il server di Ultron ascolta solo su `127.0.0.1`: dalla rete non è raggiungibile.

## Se qualcosa non va

| Problema | Che cosa fare |
|---|---|
| La sfera non reagisce a "Ultron" | Se la finestra sta ascoltando, risponde lei. Altrimenti controlla il microfono nella finestra di avvio |
| La finestra non si apre | Prova `http://localhost:5173/ultron`. I dettagli sono in `.openjarvis\desktop-services.log` |
| "Non riesco a raggiungere il mio server" | Chiudi Ultron dall'icona vicino all'orologio e riaprilo |
| `git pull` si lamenta di `package-lock.json` | `git checkout -- frontend/package-lock.json`, poi di nuovo `git pull` |
| `uv sync` dice che un file è in uso | Ultron è ancora aperto: chiudilo e riprova |

I registri sono in `C:\Users\<tuo nome>\.openjarvis`: `desktop.log` per la sfera,
`desktop-services.log` per il server e la finestra.

## Per chi mette mano al codice

```bash
uv sync --extra dev
uv run pytest -q
uv run ruff check src tests
cd frontend && npx tsc && npm test
```

| Cartella | Contenuto |
|---|---|
| `src/ultron/ultron_desktop.py` | La sfera, la parola di attivazione, il microfono |
| `src/ultron/server/ultron_brain.py` | Le conversazioni, gli strumenti, le conferme |
| `src/ultron/server/llm.py` | I fornitori e il passaggio dall'uno all'altro |
| `src/ultron/channels/` | Il ponte con WhatsApp |
| `frontend/` | La finestra (React). `ULTRON_HUD_DEV=1` la ricarica mentre la modifichi |

## Crediti

Basato su [Open Ultron](https://github.com/codeWithNitish01/OpenUltron) di Nitish, a sua
volta derivato da [OpenJarvis](https://github.com/open-jarvis/OpenJarvis) (Stanford).
Licenza [Apache 2.0](LICENSE); gli altri crediti sono in [NOTICE](NOTICE).
