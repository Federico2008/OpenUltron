# Piano 2 — Avvio chiaro con checklist

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** All'avvio di Ultron compare una finestrella con una checklist in italiano: se tutto va bene si chiude da sola; se qualcosa fallisce mostra causa, rimedio e pulsanti, e ripara da sola le cose sicure.

**Architecture:** Due moduli nuovi: `startup_checks.py` (logica pura, ogni controllo restituisce un `CheckResult`, dipendenze iniettabili per i test) e `startup_check.py` (punto d'ingresso: log di emergenza, finestra tkinter, esecuzione dei controlli, lancio di `ultron_desktop`, attesa di server e HUD). `ultron_desktop.py` non cambia: la checklist osserva server/HUD interrogando le porte con le funzioni già esistenti (`_is_ultron`, `_is_hud`), invece di aggiungere callback a `ensure_services()` come diceva il design — meno modifiche a un file grande, meno conflitti con gli aggiornamenti.

**Tech Stack:** Python 3.13 stdlib (tkinter, logging, subprocess), httpx, psutil (già installati), batch Windows.

**Spec:** `docs/superpowers/specs/2026-12-21-italiano-avvio-whatsapp-mining-design.md` (Parte 2)

## Global Constraints

- **Nessun suono**, mai (niente `bell()`, niente beep, niente voce dalla checklist).
- Testi per l'utente in italiano. Titoli esatti delle righe: "Python e dipendenze", "File delle chiavi", "Chiave {Provider} valida", "Ollama e modello locale", "Copia di Ultron in esecuzione", "Server di Ultron", "Interfaccia (HUD)", "Microfono".
- Pulsanti esatti: "Apri log", "Copia errore", "Riprova"; pulsante di riparazione con consenso: "Ripara" (testo specifico, es. "Scarica (2,7 GB)").
- Bloccanti solo `python` e `server`; tutti gli altri fallimenti sono avvisi e Ultron parte comunque.
- Tutto verde → la finestra si chiude dopo **2 s**. Server: timeout **90 s**.
- Riparazioni automatiche ammesse: avviare `ollama serve`; terminare processi bloccati il cui comando contiene `ultron.ultron_desktop`. Mai toccare `cloud-keys.env`; scaricare modelli solo dopo clic.
- Log della checklist: `~/.openjarvis/startup.log`. Mai scrivere valori di chiavi nei log o in "Copia errore".
- Chiave del provider: timeout **5 s**; 401/403 → "chiave sbagliata o revocata"; 402/429 → "credito o limite esaurito: userò il modello locale"; errore di rete → avviso giallo.

## Review Focus

- **`cloud-keys.env` con BOM, righe duplicate o spazi** (come quello dell'utente, che aveva due `ULTRON_PROVIDER`) → vince l'ultima riga non vuota, come fa `ultron_desktop.load_env`. Test in Task 1.
- **Nessuna connessione internet all'avvio** → riga provider gialla "Non riesco a verificare la chiave (niente internet): userò il modello locale se serve", Ultron parte. Test in Task 1.
- **Ultron già aperto e funzionante** quando si fa doppio clic → nessun processo terminato; riga "Copia di Ultron in esecuzione" verde "Già aperto: mostro la finestra". Test in Task 2.
- **Ollama non installato** (non solo spento) → avviso "Ollama non è installato: senza internet Ultron non potrà rispondere", nessun tentativo di avvio. Test in Task 2.
- **Doppio clic ripetuto mentre la checklist è già aperta** → la seconda checklist non lancia un secondo Ultron (il mutex di `ultron_desktop` lo impedisce già; la checklist non deve terminare la prima copia scambiandola per bloccata finché il server sta ancora salendo: considerare "bloccata" solo una copia avviata da oltre 120 s). Test in Task 2.

---

### Task 1: Modello dei risultati e controlli di configurazione

**Files:**
- Create: `src/ultron/startup_checks.py`
- Test: `tests/test_startup_checks.py`

**Interfaces:**
- Produces:

```python
Status = Literal["pending", "running", "ok", "warn", "fail"]

@dataclass
class CheckResult:
    key: str              # "python","keys","provider","ollama","stale","server","hud","mic" (+ "whatsapp" nel Piano 4)
    title: str
    status: Status = "pending"
    why: str = ""         # causa, italiano
    todo: str = ""        # cosa fare, italiano
    fix: str | None = None        # id riparazione con consenso: "pull_model" | "open_keys" | "relink_whatsapp"
    fix_label: str = ""           # testo del pulsante
    detail: str = ""              # testo tecnico per "Copia errore" (senza segreti)

BLOCKING = {"python", "server"}

def read_keys(path: Path) -> dict[str, str]
def check_python() -> CheckResult
def check_keys(path: Path) -> CheckResult
def check_provider(env: dict[str, str], http: Any = httpx) -> CheckResult
```

- [ ] **Step 1: Scrivere i test**

```python
def test_read_keys_last_nonempty_wins_and_bom(tmp_path):
    p = tmp_path / "k.env"
    p.write_bytes("\ufeffULTRON_PROVIDER=nvidia\n# x\nULTRON_PROVIDER=openrouter\nA= \n".encode())
    assert read_keys(p) == {"ULTRON_PROVIDER": "openrouter"}

def test_check_keys_missing_file(tmp_path):
    r = check_keys(tmp_path / "nope.env")
    assert r.status == "fail" and "cloud-keys.env" in r.todo and r.fix == "open_keys"

def test_check_keys_provider_without_key(tmp_path):
    p = tmp_path / "k.env"; p.write_text("ULTRON_PROVIDER=openrouter\n", encoding="utf-8")
    r = check_keys(p)
    assert r.status == "fail" and "OPENROUTER_API_KEY" in r.todo

@pytest.mark.parametrize("code,status,text", [
    (200, "ok", ""), (401, "fail", "chiave sbagliata o revocata"),
    (402, "warn", "credito o limite esaurito"), (429, "warn", "credito o limite esaurito")])
def test_check_provider_openrouter(code, status, text):
    http = FakeHttp({"https://openrouter.ai/api/v1/key": code})
    r = check_provider({"ULTRON_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "sk-or-SECRET"}, http)
    assert r.status == status and text in r.why
    assert "SECRET" not in r.detail + r.why + r.todo
    assert http.calls[0]["timeout"] == 5

def test_check_provider_offline_is_warning():
    r = check_provider({"ULTRON_PROVIDER": "openrouter", "OPENROUTER_API_KEY": "x"}, FakeHttp(raise_=httpx.ConnectError("x")))
    assert r.status == "warn" and "internet" in r.why

def test_check_provider_title_names_provider():
    r = check_provider({"ULTRON_PROVIDER": "gemini", "GEMINI_API_KEY": "x"}, FakeHttp(default=200))
    assert r.title == "Chiave Gemini valida"
```

`FakeHttp` nel file di test: registra le chiamate `get(url, headers=..., timeout=...)` e restituisce un oggetto con `status_code`.

- [ ] **Step 2: Eseguire — FAIL (modulo inesistente)**

Run: `uv run pytest tests/test_startup_checks.py -v`

- [ ] **Step 3: Implementare in `src/ultron/startup_checks.py`**

`read_keys`: stessa regola di `ultron_desktop.load_env` (utf-8-sig, salta commenti e valori vuoti, l'ultima vince). `check_provider`: per `openrouter` `GET https://openrouter.ai/api/v1/key`; per gli altri provider `GET {base}/models` con `Authorization: Bearer`, prendendo base e nome-chiave da `ultron.server.ultron_brain.PROVIDERS` importato dentro la funzione (se l'import fallisce: `warn` con il nome del modulo in `detail`). Nessun provider configurato e nessuna OmniRoute → `warn` "Nessun cervello cloud configurato: userò solo il modello locale". `check_python`: importa `ultron.ultron_desktop` e `ultron.server.ultron_brain`; su eccezione `fail` con `todo = "Esegui nella cartella del progetto: uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser"` e il traceback in `detail`.

- [ ] **Step 4: Eseguire — PASS**

Run: `uv run pytest tests/test_startup_checks.py -v`

- [ ] **Step 5: Commit**

```bash
git add src/ultron/startup_checks.py tests/test_startup_checks.py
git commit -m "Avvio: controlli di Python, file delle chiavi e chiave del provider"
```

### Task 2: Controlli di sistema e riparazioni

**Files:**
- Modify: `src/ultron/startup_checks.py`
- Test: `tests/test_startup_checks.py`

**Interfaces:**
- Consumes: `CheckResult` (Task 1).
- Produces:

```python
def check_ollama(env: dict[str, str], http: Any = httpx, which=shutil.which, popen=subprocess.Popen, sleep=time.sleep) -> CheckResult
def check_stale(http: Any = httpx, procs: Callable[[], Iterable[Any]] = psutil.process_iter, now=time.time) -> CheckResult
def check_mic(pick: Callable[[str], int | None]) -> CheckResult
def repair(fix: str, env: dict[str, str], progress: Callable[[str], None], http: Any = httpx) -> CheckResult
```

- [ ] **Step 1: Scrivere i test**

```python
def test_ollama_down_is_started_automatically():
    http = FakeHttp(seq={"http://127.0.0.1:11434/api/tags": [ConnectError, 200]}, json={"models": [{"name": "qwen3.5:2b"}]})
    started = []
    r = check_ollama({"OMNIROUTE_LOCAL_FALLBACK": "qwen3.5:2b"}, http, which=lambda _: "C:/ollama.exe",
                     popen=lambda *a, **k: started.append(a), sleep=lambda _: None)
    assert started and r.status == "ok"

def test_ollama_not_installed_warns_without_starting():
    r = check_ollama({}, FakeHttp(raise_=ConnectError("x")), which=lambda _: None, popen=pytest.fail)
    assert r.status == "warn" and "non è installato" in r.why

def test_model_missing_offers_download():
    r = check_ollama({"OMNIROUTE_LOCAL_FALLBACK": "qwen3.5:2b"}, FakeHttp(default=200, json={"models": []}), which=lambda _: "x")
    assert r.status == "warn" and r.fix == "pull_model" and r.fix_label.startswith("Scarica")

def test_stale_copy_older_than_120s_is_killed():
    p = FakeProc(cmd=["pythonw", "-m", "ultron.ultron_desktop", "--child"], age=300)
    r = check_stale(FakeHttp(raise_=ConnectError("x")), procs=lambda: [p], now=lambda: 1000)
    assert p.killed and r.status == "ok"

def test_young_copy_is_not_killed():
    p = FakeProc(cmd=["pythonw", "-m", "ultron.ultron_desktop"], age=30)
    check_stale(FakeHttp(raise_=ConnectError("x")), procs=lambda: [p], now=lambda: 1000)
    assert not p.killed

def test_healthy_copy_is_left_alone():
    p = FakeProc(cmd=["pythonw", "-m", "ultron.ultron_desktop"], age=999)
    r = check_stale(FakeHttp(default=200, json={"engine": "ultron"}), procs=lambda: [p], now=lambda: 2000)
    assert not p.killed and "Già aperto" in r.why

def test_other_python_processes_are_never_killed():
    p = FakeProc(cmd=["python", "-m", "http.server"], age=999)
    check_stale(FakeHttp(raise_=ConnectError("x")), procs=lambda: [p], now=lambda: 2000)
    assert not p.killed

def test_no_microphone_is_warning():
    r = check_mic(lambda _: None)
    assert r.status == "warn" and "microfono" in r.todo.lower()

def test_repair_pull_model_reports_progress():
    msgs = []
    r = repair("pull_model", {"OMNIROUTE_LOCAL_FALLBACK": "qwen3.5:2b"}, msgs.append, FakeHttp(stream=[{"status": "pulling", "completed": 1, "total": 2}, {"status": "success"}]))
    assert r.status == "ok" and any("%" in m for m in msgs)
```

"Sano" = `GET http://127.0.0.1:{8000..8009}/v1/speech/health` risponde con il marcatore che `ultron_desktop._is_ultron` già cerca (leggerlo lì e riusarlo).

- [ ] **Step 2: Eseguire — FAIL**

- [ ] **Step 3: Implementare**

`check_ollama`: `GET /api/tags` (timeout 2 s); se non risponde e `which("ollama")` esiste → `popen(["ollama","serve"], creationflags=CREATE_NO_WINDOW)` e riprova fino a 10 volte ogni 1 s. `repair("pull_model")`: `POST /api/pull` con `stream=True`, progress `"Scarico qwen3.5:2b… 42%"`. `repair("open_keys")`: apre `notepad.exe` sul file; se il file non esiste lo crea contenente solo la riga `# Ultron - file delle chiavi` (mai altri valori). Titolo riga `stale`: "Copia di Ultron in esecuzione"; nessuna copia → `ok` con `why=""`.

- [ ] **Step 4: Eseguire — PASS**

- [ ] **Step 5: Commit**

```bash
git add src/ultron/startup_checks.py tests/test_startup_checks.py
git commit -m "Avvio: Ollama, copie bloccate, microfono e riparazioni"
```

### Task 3: Esecutore dei controlli e attesa dei servizi

**Files:**
- Modify: `src/ultron/startup_checks.py`
- Test: `tests/test_startup_checks.py`

**Interfaces:**
- Consumes: tutto il resto di `startup_checks`.
- Produces:

```python
PRE_CHECKS: list[Callable[[Context], CheckResult]]   # python, keys, provider, ollama, stale, mic — in quest'ordine
@dataclass
class Context:
    keys_path: Path
    env: dict[str, str]
    http: Any = httpx
def run_checks(ctx: Context, on_update: Callable[[CheckResult], None], extra: Sequence[Callable[[Context], CheckResult]] = ()) -> list[CheckResult]
def wait_service(key: str, title: str, probe: Callable[[], bool], timeout_s: float, on_update: Callable[[CheckResult], None], log_tail: Callable[[], str], sleep=time.sleep, now=time.time) -> CheckResult
def tail(path: Path, lines: int = 15) -> str
def overall(results: Sequence[CheckResult]) -> Literal["ok", "warn", "fail"]
```

`extra` è il punto d'aggancio per il controllo WhatsApp del Piano 4.

- [ ] **Step 1: Scrivere i test**

```python
def test_run_checks_reports_running_then_final_for_each():
    seen = []
    run_checks(ctx_with_fakes(), seen.append)
    keys = [r.key for r in seen]
    assert keys[0] == "python" and seen[0].status == "running"
    assert {r.key for r in seen if r.status != "running"} >= {"python", "keys", "provider", "ollama", "stale", "mic"}

def test_crashing_check_becomes_fail_not_exception():
    def boom(ctx): raise RuntimeError("kaputt")
    out = run_checks(ctx_with_fakes(), lambda r: None, extra=[boom])
    assert out[-1].status == "fail" and "kaputt" in out[-1].detail

def test_wait_service_timeout_shows_log_tail():
    t = iter(range(0, 1000, 10))
    r = wait_service("server", "Server di Ultron", lambda: False, 90, lambda r: None, lambda: "ERR line", sleep=lambda _: None, now=lambda: next(t))
    assert r.status == "fail" and "ERR line" in r.detail and "90" in r.why

def test_overall():
    assert overall([CheckResult("mic", "Microfono", "warn")]) == "warn"
    assert overall([CheckResult("server", "Server di Ultron", "fail")]) == "fail"
    assert overall([CheckResult("provider", "x", "fail")]) == "warn"   # non bloccante
```

- [ ] **Step 2: Eseguire — FAIL**
- [ ] **Step 3: Implementare.** `run_checks` avvolge ogni controllo in `try/except Exception` → `fail` con traceback in `detail`; emette prima `running`. `overall`: `fail` solo se una chiave in `BLOCKING` è `fail`, altrimenti `warn` se ce n'è almeno uno `warn`/`fail`, altrimenti `ok`.
- [ ] **Step 4: Eseguire — PASS**
- [ ] **Step 5: Commit** `git commit -m "Avvio: esecutore dei controlli e attesa dei servizi"`

### Task 4: Finestra, punto d'ingresso e `Start Ultron.cmd`

**Files:**
- Create: `src/ultron/startup_check.py`
- Modify: `Start Ultron.cmd`
- Test: `tests/test_startup_entry.py`

**Interfaces:**
- Consumes: `run_checks`, `wait_service`, `repair`, `overall`, `tail`, `Context`, `read_keys` (Task 1-3); `ultron.ultron_desktop._is_ultron`, `_is_hud`, `pick_mic`, `KEYS`, `HOME_DIR`.
- Produces: `python -m ultron.startup_check [--open]`; funzione `main(argv: list[str]) -> int`; funzione pura `error_report(results) -> str` per "Copia errore".

Struttura obbligata di `startup_check.py` (perché nessun errore resti invisibile):

```python
# 1) solo stdlib qui sopra
import logging, sys, traceback
from pathlib import Path
LOG = Path.home() / ".openjarvis" / "startup.log"
# configurare logging su LOG prima di qualsiasi altro import

def _fatal_window(text: str) -> None: ...   # tkinter puro: titolo "Avvio di Ultron", testo, pulsanti "Apri log" / "Copia errore"

def main(argv):
    try:
        from ultron import startup_checks   # 2) import pesanti DENTRO il try
        ...
    except Exception:
        logging.exception("Avvio fallito")
        _fatal_window(traceback.format_exc())
        return 1
```

Comportamento:
1. Mostra la finestra (schizzo nel design), esegue `run_checks` in un thread, aggiorna le righe via `root.after`.
2. Se `python` è `fail` → si ferma lì.
3. Lancia `pythonw -m ultron.ultron_desktop --open` (`creationflags=CREATE_NO_WINDOW`, stessi argomenti), poi `wait_service("server", …, timeout_s=90, log_tail=lambda: tail(HOME_DIR/"server.log"))` e `wait_service("hud", …)` con probe sulle porte 8000–8009 / 5173–5182.
4. `overall == "ok"` → chiude dopo 2 s. Altrimenti resta aperta. "Riprova" riesegue tutto (senza rilanciare Ultron se il server risponde). "Ripara" chiama `repair(fix)` in un thread.
5. "Copia errore" mette negli appunti `error_report(results)`: righe non `ok` con titolo, causa e `detail`, più versione Python e percorso del progetto.

- [ ] **Step 1: Scrivere i test (senza aprire finestre)**

```python
def test_import_error_shows_fatal_window(monkeypatch):
    shown = []
    monkeypatch.setattr(startup_check, "_fatal_window", shown.append)
    monkeypatch.setitem(sys.modules, "ultron.startup_checks", None)   # forza ImportError
    assert startup_check.main([]) == 1
    assert shown and "ImportError" in shown[0]
    assert startup_check.LOG.read_text(encoding="utf-8").count("Avvio fallito") >= 1

def test_error_report_has_failures_but_no_secrets():
    rep = startup_check.error_report([CheckResult("provider", "Chiave OpenRouter valida", "fail", why="chiave sbagliata o revocata", detail="HTTP 401")])
    assert "Chiave OpenRouter valida" in rep and "HTTP 401" in rep and "sk-or" not in rep
```

Il test sul log deve usare `monkeypatch.setattr(startup_check, "LOG", tmp_path/"startup.log")` e riconfigurare il logging.

- [ ] **Step 2: Eseguire — FAIL**
- [ ] **Step 3: Implementare `startup_check.py`** (finestra tkinter: font Segoe UI, simboli ✔ ✖ … ·, colori verde/rosso/giallo; nessun `bell()`).
- [ ] **Step 4: Modificare `Start Ultron.cmd`**

```bat
@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  powershell -NoProfile -Command "Add-Type -AssemblyName PresentationFramework; [System.Windows.MessageBox]::Show('Ultron non è installato completamente: manca .venv. Apri PowerShell in questa cartella ed esegui: uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser','Avvio di Ultron')"
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m ultron.startup_check --open
```

(Il file `.cmd` va salvato in UTF-8 con `chcp 65001 >nul` in testa, oppure senza lettere accentate nel messaggio: verificare che "è" appaia corretto nella MessageBox; in alternativa scrivere "e'".)

- [ ] **Step 5: Eseguire i test — PASS**

Run: `uv run pytest tests/test_startup_checks.py tests/test_startup_entry.py -v`

- [ ] **Step 6: Prova manuale (da documentare nel resoconto, l'utente può farla senza audio: la checklist non emette suoni; Ultron dirà "Ultron online" a fine avvio, quindi l'utente sceglie quando farla)**

1. Rinominare `.venv` → doppio clic → MessageBox. Ripristinare.
2. `ollama` chiuso dalla tray → doppio clic → riga Ollama passa da … a ✔ da sola.
3. Chiave OpenRouter alterata di un carattere → ✖ "chiave sbagliata o revocata", Ultron parte comunque.

- [ ] **Step 7: Commit**

```bash
git add src/ultron/startup_check.py "Start Ultron.cmd" tests/test_startup_entry.py
git commit -m "Avvio: finestra con checklist e lanciatore che non fallisce in silenzio"
```
