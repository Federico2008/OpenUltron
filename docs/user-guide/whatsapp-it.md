# Usare Ultron da WhatsApp

Ultron ti scrive e ti ascolta nella chat **"Messaggio a te stesso"** del tuo
WhatsApp. Non legge le altre chat e non scrive mai ad altre persone.

> **Prima di collegarlo.** Ultron usa Baileys, un client non ufficiale che
> funziona come WhatsApp Web. WhatsApp non lo approva e potrebbe **bloccare il
> numero**. Con pochi messaggi, solo verso te stesso, il rischio è basso ma non
> è zero. Se il tuo numero è troppo importante, usane un altro.

## 1. Prepara il collegamento (una volta sola)

**Chiudi Ultron.** Poi apri PowerShell nella cartella di Ultron e aggiorna i
componenti (ce n'è uno nuovo che disegna il codice QR):

```
uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser
```

Ora prepara il collegamento. Serve Node.js 22 o più recente:

```
cd src/ultron/channels/whatsapp_baileys_bridge
npm.cmd ci
npm.cmd run build
```

Si scrive `npm.cmd` perché PowerShell può bloccare il semplice `npm`. Su Linux e
Mac usa `npm`. Ripeti questi due comandi quando un aggiornamento di Ultron cambia
questa cartella.

## 2. Accendilo

Aggiungi queste righe a `cloud-keys.env`
(su Windows: `C:\Users\<tuo nome>\.openjarvis\cloud-keys.env`):

```ini
ULTRON_WHATSAPP=on
ULTRON_WHATSAPP_TARGET=self
```

Poi avvia Ultron. La prima volta scarica i pacchetti del collegamento e servono
alcuni minuti. Intanto Ultron funziona già, ma sulla riga WhatsApp della finestra
di avvio leggi "Preparo WhatsApp: la prima volta servono alcuni minuti". Lascia
aperta la finestra e premi **Riprova** tra qualche minuto.

## 3. Collega il telefono

1. Quando la preparazione è finita, sulla riga **WhatsApp** della finestra di avvio
   compare il pulsante **Ricollega (QR)**: premilo.
2. Sul telefono apri **WhatsApp > Dispositivi collegati > Collega un dispositivo**.
3. Inquadra il codice. La finestra si chiude da sola quando è collegato.

La sessione resta salvata sul tuo PC in `.openjarvis\whatsapp\auth`. Chi ha quella
cartella può usare il tuo WhatsApp: non copiarla e non condividerla.

## Cosa puoi scrivere

Scrivi o manda un vocale nella chat con te stesso. I vocali vengono trascritti
sul PC. Il testo del comando va poi al modello che usi di solito, come quando
parli a Ultron.

| Messaggio | Cosa succede |
|---|---|
| `ricordami tra 2 minuti di bere` | Il promemoria arriva in chat |
| `cosa ho domani?` | Ultron legge il calendario |
| `apri la calcolatrice` | Ultron dice cosa farà e aspetta il tuo SÌ |
| `crea un evento domani alle 18 Palestra` | Dopo il SÌ, l'evento va su Google Calendar |
| `STOP` | Ferma il compito in corso e annulla il permesso |

Scrivi tu i comandi: i messaggi **inoltrati** da altre chat, anche i vocali,
vengono ignorati, perché sono parole di qualcun altro.

Per il calendario segui prima la [guida a Google Calendar](google-calendar-it.md).

### Il SÌ

Le azioni delicate chiedono conferma:

> Rispondi SÌ per confermare (scade tra 2 minuti).

**Chiedono il SÌ**, in breve:

- aprire app, siti e file, spostare file, chiudere app;
- mouse, tastiera, scorrimento delle pagine e Pilot;
- creare, cambiare o cancellare eventi, preparare email;
- bloccare, sospendere, riavviare o spegnere il PC, pulire i file temporanei,
  cambiare i programmi all'avvio;
- riavviare Ultron, cambiare il suo codice o il suo aspetto, accendere la modalità
  visione o pilota, registrare o dimenticare la tua voce.

**Non lo chiedono**: volume, luminosità, musica, promemoria, cose da ricordare,
spegnere la modalità visione o pilota e tutto ciò che si limita a leggere, come
calendario, posta, meteo e schermo.

- Un SÌ vale per **quel compito**, al massimo per 10 minuti.
- Rispondi solo `sì`, **dopo** aver letto la domanda. Un sì scritto prima, "sì, ma…"
  e "sì?" non confermano niente.
- Inviare, cancellare, spostare file, chiudere app, comprare, installare, spegnere e
  dimenticare la tua voce chiedono **sempre un SÌ tutto loro**. Per questo a volte ne
  servono due: uno per il compito, uno per l'azione.

### STOP

`STOP`, `fermati` o `basta`, scritti da soli, fermano subito Pilot e il compito in
corso, e annullano i comandi che erano in attesa. Un'azione già partita in quel
momento può ancora finire. Quello che scrivi dopo lo STOP funziona normalmente.
Scrivilo, non mandarlo a voce: un vocale va prima trascritto e arriva più tardi.

## Cosa ti scrive Ultron

- I promemoria, anche in ritardo se il PC era spento.
- Alle 21:00 gli eventi di domani, solo se ce ne sono.
- Un avviso 15 minuti prima di ogni evento con orario.
- Batteria sotto il 15% e PC non in carica.
- Limite del cervello cloud raggiunto, una volta al giorno.
- Pilot, avviato dal PC, che aspetta una tua risposta. In questo caso devi
  rispondere dal PC.
- Google Calendar che si è scollegato, una volta per ogni scadenza.
- Problemi trovati all'avvio.

Tutto questo funziona solo con il **PC acceso e Ultron avviato**. Se il
collegamento cade, gli avvisi restano in attesa per 10 minuti, poi si perdono.
I comandi scritti da più di 5 minuti non vengono eseguiti: Ultron te lo dice e
devi ripeterli.

## Il telefono non suona

WhatsApp non fa suonare i messaggi che mandi a te stesso, quindi gli avvisi
arrivano in silenzio. Per farli suonare serve un **secondo numero**:

1. Collega con il QR il WhatsApp del secondo numero.
2. In `cloud-keys.env` metti il tuo numero principale, con il prefisso:
   `ULTRON_WHATSAPP_TARGET=+39XXXXXXXXXX`
3. Riavvia Ultron.

Limite attuale: in questo modo ricevi gli avvisi, ma **i comandi scritti dal
numero principale non vengono letti**.

## Se qualcosa non va

| Problema | Cosa fare |
|---|---|
| La finestra del QR dice che il collegamento non è riuscito | Controlla che `node --version` risponda e rifai il punto 1 |
| La finestra del QR dice che non riesce a mostrare il codice | Chiudi Ultron e rifai il comando `uv sync` del punto 1 |
| Non arriva nessun codice QR | Controlla internet, chiudi la finestra e premi di nuovo **Ricollega (QR)** |
| "WhatsApp è acceso nelle impostazioni ma il server non l'ha avviato" | Chiudi e riavvia Ultron |
| "WhatsApp non si è ancora collegato" | Controlla internet: Ultron riprova da solo, al massimo ogni minuto |
| "Non ci sono riuscito, qualcosa è andato storto" | Riscrivi il comando tra poco |
| Hai scollegato il dispositivo dal telefono | Premi **Ricollega (QR)** e scansiona il nuovo codice |

## Spegnere e scollegare

Metti `ULTRON_WHATSAPP=off` e riavvia Ultron: nella finestra di avvio leggi
**WhatsApp (spento)**. Per scollegarlo del tutto, sul
telefono apri **Dispositivi collegati**, tocca il dispositivo e scegli
**Disconnetti**. Poi cancella la cartella `.openjarvis\whatsapp\auth`.
