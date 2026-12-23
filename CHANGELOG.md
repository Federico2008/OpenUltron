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

### Nuovo

- **Che cosa occupa la RAM**: a voce, nella finestra o con
  `Che cosa occupa la RAM.cmd`. Elenca i programmi più pesanti e dice che cosa spegnere.

### Corretto

- Con la finestra nascosta e il microfono acceso rispondevano sia la finestra sia la sfera.
- "Ha" valeva come un sì a una conferma: era una parola hindi.
- Ultron correggeva "creato da NVIDIA" anche nelle frasi che parlavano d'altro.

### Tolto

- Il framework OpenJarvis: agenti, addestramento, valutazioni, ricerca, chat da terminale.
- L'app Android e Tauri, il collegamento del telefono, Telegram (resta WhatsApp).
- Caccia ai bug, modifica del proprio codice, blocco del proprietario, donazioni.
- La voce Kokoro, le lingue hindi e portoghese nella finestra, PyTorch.
- Il modulo in Rust, Docker, il sito della documentazione, la pubblicazione su PyPI.
