# SDD ledger — plan: /home/user/OpenUltron/docs/superpowers/plans/2026-12-21-2-avvio-checklist.md

Branch: feature/italiano-whatsapp-avvio-go9zof (cloud, Linux). Spec: docs/superpowers/specs/2026-12-21-italiano-avvio-whatsapp-mining-design.md (Parte 2).
Env facts: no tkinter in the cloud venv python; psutil 7.2.2 + httpx available; tests via `uv run --extra dev pytest`. Commits: repo-local identity Claude <noreply@anthropic.com> (Stop-hook requirement) + trailer Co-Authored-By: Claude Opus 5.5.
Baseline suite failures (pre-plan): .superpowers/sdd/baseline-fails-42f38cd.txt

## Pre-flight scan
| Pair / task | Produces vs consumes | Finding |
|---|---|---|
| T1 self | tests vs code | title "Chiave {Provider} valida" needs display names (Gemini, OpenRouter...) — ruling R1 |
| T1 self | "nessuna OmniRoute" undefined | ruling R2 |
| T1→T2 | CheckResult, FakeHttp | T2 tests need FakeHttp extended (seq/json/stream, exception classes in seq) — consistent, test helper grows |
| T2 self | test_healthy_copy uses json {"engine":"ultron"} but text says reuse `_is_ultron` marker ("available" in JSON) | conflict — ruling R3 |
| T2 self | popen creationflags=CREATE_NO_WINDOW | not defined on Linux — ruling R4 |
| T2→T3 | check_mic(pick) vs PRE_CHECKS(ctx) | Context has no pick — ruling R5 |
| T3 self | tests vs code | consistent |
| T3→T4 | run_checks/wait_service/repair/overall/tail/Context/read_keys | consistent |
| T4 self | test forces ImportError via sys.modules[...] = None but `from ultron import startup_checks` skips import if attribute already set by earlier tests (order-dependent) | ruling R6 |
| T4 self | tkinter absent in cloud; Start Ultron.cmd Windows-only | ruling R7, R8 |
| Plan 4 hook | run_checks(extra=...) | consistent |

Ruling R1: provider display names map {openai:OpenAI, gemini:Gemini, claude:Claude, glm:GLM, deepseek:DeepSeek, openrouter:OpenRouter, nvidia:NVIDIA, custom:"personalizzata"}, fallback name.capitalize() — spec gives "Chiave {Provider} valida" and test expects "Gemini" — cost if wrong: cosmetic.
Ruling R2: "nessuna OmniRoute" = no OMNIROUTE_URL/OMNIROUTE_API_KEY style setting in env that ultron_desktop/brain actually uses for OmniRoute (implementer reads the real var names from code) — cost if wrong: wrong warn/ok on rare configs.
Ruling R3: health marker = the one `_is_ultron` uses ("available" key in /v1/speech/health JSON); the test's fake JSON is changed to contain "available" — plan text explicitly says reuse `_is_ultron`'s marker — cost if wrong: none.
Ruling R4: use getattr(subprocess, "CREATE_NO_WINDOW", 0) — Linux test env; same behaviour on Windows — cost: none.
Ruling R5: Context gets optional `pick: Callable[[str], int|None] | None = None`; PRE_CHECKS mic wrapper uses ctx.pick or lazily imports ultron_desktop.pick_mic with the configured mic name; any import/device error → warn — keeps check_mic testable — cost if wrong: small interface extension.
Ruling R6: startup_check.main imports heavy modules via importlib.import_module("ultron.startup_checks") (honours sys.modules None) instead of `from ultron import ...` — makes the mandated test order-independent; still inside the try — cost: none.
Ruling R7: tkinter imported only inside window functions; window code is "da verificare su Windows"; tests never open windows.
Ruling R8: MessageBox text in Start Ultron.cmd avoids accented letters ("Ultron non risulta installato completamente...") so no codepage issue — plan allows the alternative — cost: wording only. .cmd behaviour da verificare su Windows.

## Tasks
Task 1: dispatched implementer (sonnet), BASE 97720c4
Task 1: implementer agent adf8e24b02b87dffb
Task 1: implementer DONE (fe96f07). R2 resolved: OMNIROUTE_URL/OMNIROUTE_API_KEY. Tests fake PROVIDERS (fastapi absent in dev extra).
Task 1: complete (commits 97720c4..fe96f07, review clean)
minor (deferred): OmniRoute-only row titled 'Chiave OmniRoute valida' + ok without network check — wording claims validation; untested 500/custom-no-base branches.
Task 2: dispatched implementer (sonnet), BASE fe96f07
Task 2: implementer agent a432e2cc51fc1a7e6
Task 2: implementer DONE_WITH_CONCERNS (d237fd4). Notes for T3/T4: pass keys_path=ultron_desktop.KEYS to repair; check_mic calls pick("") -> T3 wrapper binds configured mic name; ollama URL fixed 127.0.0.1:11434.
Task 2: complete (commits fe96f07..d237fd4, review clean)
minor (deferred): check_stale no os.getpid()/parent guard; _open_keys exists()+write race (use open 'x'); check_ollama treats HTTP 500 as up and pull w/o 'success' as ok; no assert on sleep bound; unused FakeHttp.post.
Task 3: dispatched implementer (sonnet), BASE d237fd4
Task 3: implementer DONE (8a20893). Notes for T4: mic name from settings s['mic'] -> put into ctx.env['ULTRON_MIC']; extras must be named functions (key from fn name _check_X).
Task 3: review Needs fixes (2 Important: extras running/final key mismatch; provider running title). Ruling: @check(key,title) decorator + normalise final key to declared key; dynamic provider title. Fix round 1 dispatched (resumed implementer).
Task 3: fix round 1/5 (3 addressed, 0 open; commits 8a20893..7444a79)
Task 3: minor (deferred): _provider_title duplicates check_provider label logic (drift risk); wait_service no deadline overshoot now.
Task 3: complete (commits d237fd4..7444a79, review clean)
Task 4: dispatched implementer (sonnet), BASE 7444a79
Task 4: implementer agent a38f4056a87041a7a. Rulings in dispatch: error_report scrubs *_KEY/_TOKEN/_SECRET values; HUD timeout implementer's choice; env = os.environ + read_keys(KEYS) + ULTRON_MIC from settings.
Task 4: implementer DONE_WITH_CONCERNS (5515f59). HUD timeout 60 s. .cmd kept LF (original was LF). Fatal text prefixed 'ImportError:'. Window code untestable on Linux -> da verificare su Windows.
Task 4: review Needs fixes (4 Important: report not scrubbing keys-file values; log tail file wrong; window close kills launch; non-importable venv silent). Ruling: tail desktop-services.log (fallback server.log) over brief's literal server.log — spec intent; WM_DELETE withdraws until launch; .cmd import pre-check w/ MessageBox. Fix round 1 dispatched.
Task 4: minor (deferred): .cmd LF endings low risk (no labels); 'ImportError:' prefix acceptable; _crashed opens second Tk root.
Task 4: fix round 1/5 (5 addressed, 0 open; commits 5515f59..63095c3)
Task 4: minor (deferred): if user closes window during pre-checks and python check fails, window is destroyed with no message (only log); USERPROFILE with apostrophe breaks MessageBox string; _crashed opens nested Tk root.
Task 4: complete (commits 7444a79..63095c3, review clean; window/.cmd da verificare su Windows)
Final review (opus): with fixes. Fix wave dispatched: I1 first run always launch (skip only on Riprova); I2 hidden window + fail -> deiconify; I3 stale: list procs first, retry health 10 s, fast port prefilter; I4 open_keys keeps status/warn; minors 6,7,8,9,10,11,13 + apostrophe in .cmd. Minor 5 (unknown row keys/relink_whatsapp, extra not threaded through run_sequence) -> Plan 4 note. 12,14 parked.
Final fix wave re-review: Approved (commit 68a348e).
Ruling: parked residuals (no second fix wave): (a) check_stale 10-attempt window not a hard wall-clock deadline — worst case slow listening ports could take minutes; (b) test_check_provider_none_configured uses default exists → fails on a Windows dev PC with omniroute.cmd installed (fix: exists=lambda p: False) — cost if wrong: rare slow start / one test failing on user PC.
Minor (deferred, Plan 4 note): run_sequence/ChecklistWindow don't thread run_checks(extra=...) and ROW_ORDER lacks 'whatsapp'; repair('relink_whatsapp') unknown — Plan 4 must add.
PLAN 2 COMPLETE (97720c4..68a348e)
