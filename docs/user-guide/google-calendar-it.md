# Collegare Google Calendar a Ultron

Ultron legge e scrive gli eventi del tuo calendario. Chiede **solo** il permesso
sugli eventi (`calendar.events`): niente posta, niente Drive, niente altro.
Si fa una volta sola, circa 10 minuti.

> **Attenzione: modalità test.** Finché l'app Google resta "In modalità test",
> il collegamento **scade dopo 7 giorni** e dovrai rifare `connect` ogni
> settimana. Per evitarlo, alla fine del punto 3 premi **Pubblica app**
> (stato "In produzione"): per uso personale non serve la verifica di Google.
> Se hai un account Google Workspace puoi scegliere il tipo di utente
> **Interno**: niente scadenza dei 7 giorni e niente utenti di test.

## 1. Crea un progetto Google Cloud

1. Vai su <https://console.cloud.google.com/> e accedi con il tuo account Google.
2. In alto scegli **Nuovo progetto**, chiamalo ad esempio "Ultron" e crealo.

## 2. Abilita Google Calendar API

1. Menu **API e servizi > Libreria**.
2. Cerca "Google Calendar API" e premi **Abilita**.

## 3. Schermata di consenso OAuth

1. Menu **Google Auth Platform** (ex "Schermata consenso OAuth"). Se è la prima
   volta, premi **Inizia**.
2. In **Configurazione del progetto** compila nome app ("Ultron") e la tua email.
3. Pubblico: **Esterno** (oppure **Interno** se usi un account Workspace).
4. In **Pubblico** puoi lasciare lo stato **In fase di test** e aggiungere in
   **Utenti di test** il tuo stesso account Google, ma ricorda: il token scade
   dopo 7 giorni. Meglio premere **Pubblica app** (**In produzione**).

## 4. Client OAuth "App desktop"

1. Menu **Google Auth Platform > Client > Crea client**
   (oppure **API e servizi > Credenziali > Crea credenziali > ID client OAuth**).
2. Tipo di applicazione: **App desktop**.
3. Scarica il file JSON e salvalo come:

   - Windows: `C:\Users\<tuo nome>\.openjarvis\google_client.json`
   - Linux/Mac: `~/.openjarvis/google_client.json`

## 5. Collega

```
uv run python -m ultron.gcal_link connect
```

Si apre il browser: scegli il tuo account e consenti l'accesso al calendario.
Google può mostrare "app non verificata": è normale per un'app personale, premi
**Avanzate > Vai a Ultron**. Poi chiudi la pagina.

Ultron ora usa Google Calendar per leggere, aggiungere, spostare e cancellare
eventi. Cancellare chiede sempre una conferma. Oltre al calendario principale
puoi aggiungerne altri in `cloud-keys.env`:

```
ULTRON_CALENDARS=id1@group.calendar.google.com,id2@group.calendar.google.com
```

Dopo aver cambiato `ULTRON_CALENDARS` **riavvia Ultron**: la variabile si legge
solo all'avvio.

## Dove sta il token e come scollegare

Il token è nel file `~/.openjarvis/ultron_gcal_token.json` (solo sul tuo PC,
mai nella repo). Per **scollegare**, cancella quel file. Puoi anche togliere
l'accesso da <https://myaccount.google.com/permissions>.

Se Google rifiuta il token (per esempio in modalità test scade dopo 7 giorni),
Ultron ti dice "Ricollega Google Calendar": rilancia il comando `connect`.
