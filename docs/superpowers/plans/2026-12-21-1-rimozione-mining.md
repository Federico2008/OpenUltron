# Piano 1 — Rimozione del mining di criptovalute

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Eliminare dal progetto tutto il codice, i comandi, le dipendenze e la documentazione del mining Pearl, con un test che fallisce se ritorna.

**Architecture:** Prima il test di guardia (rosso), poi la rimozione del pacchetto e dei suoi agganci nel codice condiviso, poi dipendenze/documentazione. Nessun codice nuovo oltre al test.

**Tech Stack:** Python 3.13, pytest, uv, click (CLI `ultron`).

**Spec:** `docs/superpowers/specs/2026-12-21-italiano-avvio-whatsapp-mining-design.md` (Parte 1)

## Global Constraints

- Branch: `feature/italiano-whatsapp-avvio`. Comandi da eseguire dalla radice della repo con `uv run`.
- NON toccare `src/ultron/evals/datasets/research_mining.py`, `src/ultron/evals/scorers/research_mining.py` e le config `use_case_*.toml` che li citano: "research mining" ≠ criptovalute.
- NON toccare `TrainingDataMiner` e le variabili `miner` in `src/ultron/learning/`.
- Il messaggio del test di guardia è in italiano e cita il file di design.
- Le basi dati di telemetria già esistenti sugli utenti devono continuare ad aprirsi (una colonna in più nel file è innocua).

## Review Focus

- **Config utente con sezione `[mining]` rimasta in `~/.openjarvis/config.toml`** → `load_config` non deve andare in errore: la sezione va ignorata. Test in Task 2.
- **DB di telemetria creato prima della rimozione (con tabella `mining_stats` e colonna `mining_session_id`)** → si apre e si scrive senza errori. Test in Task 2.
- **`ultron --help` e `ultron mine`** → `mine`/`pearl` non compaiono; `ultron mine` dà l'errore standard di click "No such command". Test in Task 1.
- **Falso positivo della guardia su `research_mining` o `TrainingDataMiner`** → la guardia passa. Test in Task 1.
- **`uv sync` dopo la rimozione degli extra** → `uv.lock` rigenerato, `uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser` funziona. Verifica in Task 3.

---

### Task 1: Test di guardia (rosso)

**Files:**
- Create: `tests/test_no_crypto_mining.py`

**Interfaces:**
- Produces: costante `FORBIDDEN = re.compile(r"\bpearl\b|pearld|prl1[qp]|MinerRegistry|MiningProvider|\bultron\.mining\b|mining_sidecar|mining_stats|mining_session_id|record_mining_stats|mining-pearl", re.I)`.

- [ ] **Step 1: Scrivere i test**

```python
SPEC = "docs/superpowers/specs/2026-12-21-italiano-avvio-whatsapp-mining-design.md"
MSG = f"Un aggiornamento ha reintrodotto codice di mining: vedi {SPEC}"

def test_mining_package_is_gone():
    assert importlib.util.find_spec("ultron.mining") is None, MSG

def test_cli_has_no_mining_commands():
    from ultron.cli import cli
    assert "mine" not in cli.commands and "pearl" not in cli.commands, MSG

def test_pyproject_has_no_mining_extras():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert not FORBIDDEN.search(text), MSG

def test_source_has_no_mining_references():
    hits = [f"{p}:{n}" for p in (ROOT / "src").rglob("*.py")
            for n, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1)
            if FORBIDDEN.search(line)]
    assert hits == [], MSG + "\n" + "\n".join(hits[:30])

def test_guard_ignores_research_mining_and_training_miner():
    assert not FORBIDDEN.search("from ultron.evals.datasets.research_mining import ResearchMiningDataset")
    assert not FORBIDDEN.search("miner = TrainingDataMiner(trace_store, min_quality=0.5)")
```

`ROOT = Path(__file__).resolve().parents[1]`. Verificare il nome reale dell'oggetto click in `src/ultron/cli/__init__.py` (gruppo `cli`).

- [ ] **Step 2: Eseguire e verificare che fallisca**

Run: `uv run pytest tests/test_no_crypto_mining.py -v`
Expected: FAIL su package/CLI/pyproject/source; PASS su `test_guard_ignores_...`.

- [ ] **Step 3: Commit del test rosso**

```bash
git add tests/test_no_crypto_mining.py
git commit -m "test: guardia contro la reintroduzione del mining"
```

### Task 2: Rimozione dal codice

**Files:**
- Delete: `src/ultron/mining/` (tutto), `src/ultron/cli/mine_cmd.py`, `src/ultron/cli/pearl_cmd.py`
- Delete test: `tests/mining/`, `tests/pearl/`, `tests/cli/test_mine_cmd.py`, `tests/cli/test_pearl_cmd.py`
- Modify: `src/ultron/cli/__init__.py` (righe ~121-125 import, ~143-144 `add_command`), `src/ultron/cli/hints.py` (`mining_not_running_hint`, righe ~48-52), `src/ultron/core/config.py` (import TYPE_CHECKING ~37-42, campo `mining` ~1812, voce `"mining"` ~1856, `_parse_mining_section` ~2041 e la sua chiamata), `src/ultron/core/registry.py` (`MinerRegistry` + voce in `__all__`), `src/ultron/core/types.py` (`mining_session_id` ~209), `src/ultron/engine/_discovery.py` (`_maybe_register_mining_sidecar_engine` ~74-119 e la chiamata ~127), `src/ultron/telemetry/store.py` (colonna e migrazione `mining_session_id`, tabella `mining_stats`, `_INSERT_MINING`, `_mining_batch`, `record_mining_stats`)
- Modify test: `tests/conftest.py` (fixture sidecar ~352-380), `tests/core/test_config.py`, `tests/core/test_registry.py`, `tests/engine/test_discovery.py`, `tests/telemetry/test_store.py`, `tests/cli/test_hints.py`, `tests/cli/test_config_utf8.py`, `tests/evals/test_use_case_benchmarks.py` — togliere solo i casi mining, più qualunque altro file che `rg -l -i "pearl|MinerRegistry|mining_" tests` trovi.
- Test nuovi: in `tests/core/test_config.py` e `tests/telemetry/test_store.py`.

**Interfaces:**
- Consumes: `FORBIDDEN` da Task 1.
- Produces: `load_config()` ignora silenziosamente una sezione `[mining]`; `TelemetryStore` non ha più `record_mining_stats`.

- [ ] **Step 1: Scrivere i test di compatibilità**

```python
# tests/core/test_config.py
def test_old_mining_section_is_ignored(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('[mining]\nprovider = "vllm-pearl"\n', encoding="utf-8")
    cfg = load_config(p)
    assert not hasattr(cfg, "mining")

# tests/telemetry/test_store.py
def test_opens_db_created_with_mining_tables(tmp_path):
    db = tmp_path / "telemetry.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE mining_stats (id INTEGER)")
    con.close()
    store = TelemetryStore(db)          # usare il costruttore reale
    store.record(...)                   # un record minimo come negli altri test del file
    store.close()
```

Adattare la firma di `load_config`/`TelemetryStore` a quella reale (vedere i test esistenti del file).

- [ ] **Step 2: Eseguire i test nuovi — devono fallire (campo `mining` presente)**

Run: `uv run pytest tests/core/test_config.py::test_old_mining_section_is_ignored -v`
Expected: FAIL (`cfg` ha l'attributo `mining`).

- [ ] **Step 3: Cancellare file e agganci elencati sopra**

`git rm -r` per i file/cartelle; poi modificare i file condivisi. In `core/config.py` la sezione `[mining]` deve finire tra le sezioni ignorate (se c'è una lista di sezioni note, togliere `"mining"` senza far scattare avvisi di "sezione sconosciuta" che rompano qualcosa; se l'avviso esiste, è accettabile).

- [ ] **Step 4: Eseguire guardia + suite**

Run: `uv run pytest tests/test_no_crypto_mining.py -v` → tutti PASS tranne `test_pyproject_has_no_mining_extras` (Task 3).
Run: `uv run pytest -q -x -p no:cacheprovider` → PASS (al netto dei fallimenti già presenti su `main`: annotarli prima con `git stash; uv run pytest -q` se servono confronti).

- [ ] **Step 5: Commit**

```bash
git add -A src tests
git commit -m "Rimuove il codice di mining Pearl e i suoi agganci"
```

### Task 3: Dipendenze, script e documentazione

**Files:**
- Modify: `pyproject.toml` (extra `mining-pearl-vllm` ~188, `mining-pearl-cpu` ~210-220 con i commenti, e ogni altro gruppo/extra Pearl), `uv.lock` (rigenerato), `mkdocs.yml` (righe ~180-182, ~204-205), `docs/user-guide/cli.md` (sezione `ultron pearl` ~247-270 e ogni riga `ultron mine`), `docs/user-guide/evaluations.md` (solo eventuali parti Pearl), `REVIEW.md` (riga ~20 "Mining provider compliance")
- Delete: `scripts/mining/`, `scripts/pearl/`, `docs/user-guide/mining.md`, `docs/user-guide/mining-apple-silicon.md`, `docs/user-guide/pearl.md`, `docs/development/mining.md`, `docs/development/mining-nvidia-validation.md`, `docs/development/pearl-model-enablement.md`, `docs/design/2026-05-05-*pearl*`, `.github/ISSUE_TEMPLATE/pearl_model_validation.yml`

- [ ] **Step 1: Rimuovere extra e rigenerare il lock**

Run: `uv lock` poi `uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser`
Expected: nessun errore.

- [ ] **Step 2: Cancellare script, documenti, template; ripulire mkdocs/cli.md/REVIEW.md**

- [ ] **Step 3: Verifica finale**

Run: `uv run pytest tests/test_no_crypto_mining.py -v` → 5 PASS.
Run: `uv run ultron --help` → nessun `mine`/`pearl`.
Run: `rg -i "pearl|prl1[qp]|ultron mine" -g "!uv.lock" -g "!docs/superpowers/**" .` → nessun risultato.
Run: `uv run pytest -q` → PASS.

- [ ] **Step 4: Prova che la guardia scatta**

Run: `git stash` non serve: creare a mano `src/ultron/mining/__init__.py` vuoto, eseguire `uv run pytest tests/test_no_crypto_mining.py::test_mining_package_is_gone -v` → FAIL con il messaggio italiano; poi cancellare il file.

- [ ] **Step 5: Commit**

```bash
git add -A pyproject.toml uv.lock mkdocs.yml docs scripts .github REVIEW.md
git commit -m "Rimuove dipendenze, script e documentazione del mining"
```
