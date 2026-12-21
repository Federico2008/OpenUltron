# Collegare Google Calendar a Ultron

Ultron legge e scrive gli eventi del tuo calendario. Chiede **solo** il permesso
sugli eventi (`calendar.events`): niente posta, niente Drive, niente altro.
Si fa una volta sola, circa 10 minuti.

## 1. Crea un progetto Google Cloud

1. Vai su <https://console.cloud.google.com/> e accedi con il tuo account Google.
2. In alto scegli **Nuovo progetto**, chiamalo ad esempio "Ultron" e crealo.

## 2. Abilita Google Calendar API

1. Menu **API e servizi > Libreria**.
2. Cerca "Google Calendar API" e premi **Abilita**.

## 3. Schermata di consenso OAuth

1. Menu **API e servizi > Schermata di consenso OAuth**.
2. Tipo di utente: **Esterno**. Lascia lo stato su **In modalità test**.
3. Compila nome app ("Ultron") e la tua email.
4. Nella sezione **Utenti di test** aggiungi **il tuo stesso account Google**.

## 4. Client OAuth "App desktop"

1. Menu **API e servizi > Credenziali > Crea credenziali > ID client OAuth**.
2. Tipo di applicazione: **App desktop**.
3. Scarica il file JSON e salvalo come:

   - Windows: `C:\Users\<tuo nome>\.openjarvis\google_client.json`
   - Linux/Mac: `~/.openjarvis/google_client.json`

## 5. Collega

```
uv run python -m ultron.gcal_link connect
```

Si apre il browser: scegli il tuo account e consenti l'accesso al calendario.
Google può mostrare "app non verificata": è normale in modalità test, premi
**Avanzate > Vai a Ultron**. Poi chiudi la pagina.

Ultron ora usa Google Calendar per leggere, aggiungere, spostare e cancellare
eventi. Cancellare chiede sempre una conferma. Oltre al calendario principale
puoi aggiungerne altri in `cloud-keys.env`:

```
ULTRON_CALENDARS=id1@group.calendar.google.com,id2@group.calendar.google.com
```

## Dove sta il token e come scollegare

Il token è nel file `~/.openjarvis/ultron_gcal_token.json` (solo sul tuo PC,
mai nella repo). Per **scollegare**, cancella quel file. Puoi anche togliere
l'accesso da <https://myaccount.google.com/permissions>.

Se Google rifiuta il token (per esempio in modalità test scade dopo 7 giorni),
Ultron ti dice "Ricollega Google Calendar": rilancia il comando `connect`.
