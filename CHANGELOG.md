# Novità

Le versioni di prima sono nella storia di git e nel
[progetto originale](https://github.com/codeWithNitish01/OpenUltron/blob/main/CHANGELOG.md).

## 2.0.0 (dicembre 2026)

Resta solo l'assistente, in italiano, e usa molta meno memoria.

### Cambia

- **Il cervello è nel cloud.** Basta `NVIDIA_API_KEY` in `cloud-keys.env`. Se NVIDIA
  raggiunge il limite rispondono OpenRouter o Gemini, se c'è la loro chiave. OmniRoute non
  serve più. Ollama parte solo senza nessuna chiave o con `ULTRON_LOCAL=on`.
- **Risposte più veloci.** Ai modelli viene chiesto di rispondere subito, senza ragionare
  prima in silenzio.
- **La finestra è stata riscritta**: tutta in italiano, un quinto del codice da scaricare.
  Nascosta e con il microfono spento non fa più niente.
- **La sfera, il server e il controllo degli arresti** caricano i componenti pesanti solo
  quando servono. I modelli della voce lasciano la memoria dopo 2 minuti di silenzio.
- **Installazione**: basta `uv sync`. I pacchetti Python passano da 450 a 78, quelli della
  finestra da circa 400 a 57. Il vecchio comando con gli `--extra` funziona ancora.
- Quando chiedi che cosa c'è sullo schermo, la foto va al modello nel cloud. Con
  `ULTRON_LOCAL=on` resta sul PC.

### Senza attese

Tempi misurati su Linux, senza contare internet e i modelli.

- **Ascolto.** Dalla fine della tua frase al testo pronto passano in media 1,2 secondi
  invece di 3,1. La parola "Ultron" viene riconosciuta più spesso.
- **Risposta.** Ultron comincia a parlare dalla prima frase, mentre il resto arriva ancora.
  Se un modello non risponde entro 3,5 secondi se ne chiede un altro.
- **Finestra.** La voce suona mentre arriva, senza buchi tra le frasi. La sfera è identica e
  manda alla scheda video un ventesimo dei dati.
- **Avvio.** Ultron parte subito e i controlli girano insieme a lui: tutto pronto in 0,9
  secondi invece di 2,2, e un internet lento non lo ferma più.
- **Promemoria** nella finestra: circa 0,3 secondi, prima fino a 4.
- **Calendario, meteo e risposte** usano la stessa connessione, tenuta aperta. I calendari
  vengono letti insieme.
- **WhatsApp.** Il collegamento non scarica più le vecchie chat e non ti fa risultare
  online. Se lo usi, ripeti i due comandi `npm.cmd` della
  [guida](docs/user-guide/whatsapp-it.md).

### Provato su Windows vero

Difetti trovati provando ogni funzione su un PC con Windows 11, e corretti:

- **La voce neurale non partiva mai** con i pacchetti di `uv.lock`: si sentiva solo quella
  senza internet. Ora serve `edge-tts` 7.4.2.
- **WhatsApp non mostrava il QR** (errore 405): il ponte si presentava con una versione
  vecchia di WhatsApp Web. Ora chiede quella attuale a ogni avvio.
- **Le app del Microsoft Store** (WhatsApp, Foto, Xbox, Minecraft) non venivano trovate.
- **La ricerca sul web** faceva troppe richieste ai motori, che poi la bloccavano, e non
  chiedeva risultati italiani. Le **notizie** ora arrivano da Google News.
- **Una domanda scritta** simile all'ultima risposta veniva scambiata per l'eco della voce
  e restava senza risposta.
- **Limite giornaliero**: Ultron dice a che ora ripartono le richieste gratuite.
- **Calendario non collegato**: lo dice e basta, senza cercare altre strade sul PC.
- **Browser di Ultron**: non aspetta più 30 secondi un campo o un pulsante nascosto.
- **App, siti e file aperti** restavano spesso dietro le altre finestre. Ora vengono
  davanti, e "apri la calcolatrice" non ne apre una seconda.
- **Scrivere nel Blocco note**: accenti e lettere doppie arrivavano sbagliati.
- **Dopo un clic riuscito** Ultron poteva dire che non era cambiato niente.
- **"Muto"** riaccendeva l'audio se era già spento.
- **"Chiudi" un'app e "volume a metà / al massimo / a zero"** non usano più una richiesta
  al modello. Chiudere chiede sempre conferma.
- **Siti con un nome simile** (`wikipedia.evil.com` per Wikipedia) chiedono conferma.
- **Se il server si ferma**, l'app lo riavvia da sola in pochi secondi.
- **"Chiudi Ultron"** poteva lasciare acceso il server o bloccarsi. Ora chiude tutto,
  finestre comprese.
- **Collegare WhatsApp**: il codice QR era più grande dello schermo e il pulsante per
  aprirlo finiva dietro la finestra di Ultron. Ora il pulsante compare da solo.
- **Gmail non collegata o password rifiutata**: Ultron lo dice subito e spiega che cosa
  serve, prima di preparare la lettera.

### Nuovo

- **Che cosa occupa la RAM**: a voce, nella finestra o con
  `Che cosa occupa la RAM.cmd`. Elenca i programmi più pesanti e dice che cosa spegnere.

### Corretto

- **Sicurezza:** le conferme prima dei clic pericolosi e i campi con dati segreti venivano
  riconosciuti solo in inglese. Ora anche in italiano.
- In modalità pilota la sfera si bloccava e la barra in alto non compariva.
- La finestra di avvio diceva "Chiave NVIDIA valida" con qualunque chiave.
- "Che notizie ci sono" non cercava sul web e "cerca gattini su YouTube" non apriva nulla.
- Con la finestra nascosta e il microfono acceso rispondevano sia la finestra sia la sfera.
- "Ha" valeva come un sì a una conferma: era una parola hindi.
- Ultron correggeva "creato da NVIDIA" anche nelle frasi che parlavano d'altro.

### Tolto

- Il framework OpenJarvis: agenti, addestramento, valutazioni, ricerca, chat da terminale.
- L'app Android e Tauri, il collegamento del telefono, Telegram (resta WhatsApp).
- Caccia ai bug, modifica del proprio codice, blocco del proprietario, donazioni.
- La voce Kokoro, le lingue hindi e portoghese nella finestra, PyTorch.
- Il modulo in Rust, Docker, il sito della documentazione, la pubblicazione su PyPI.
