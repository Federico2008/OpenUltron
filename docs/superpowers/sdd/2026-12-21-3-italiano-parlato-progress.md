# SDD ledger — plan: /home/user/OpenUltron/docs/superpowers/plans/2026-12-21-3-italiano-parlato.md

Branch: feature/italiano-whatsapp-avvio-go9zof (cloud, Linux). Spec Parte 3. Commits: repo identity Claude <noreply@anthropic.com> + trailer Co-Authored-By: Claude Opus 5.5.
Env: venv has dev + desktop extras (fastapi, faster-whisper); frontend node_modules installed (npm ci --engine-strict=false; npm 10 vs required 11 — engines only). Tests: `uv run --extra dev --extra desktop pytest ...` (uv run is inexact; keep the extras flags anyway).
Baseline suite failures (pre-plan): .superpowers/sdd/baseline-fails-42f38cd.txt

## Pre-flight scan
| Pair / task | Produces vs consumes | Finding |
|---|---|---|
| T1 self | tests vs code | consistent |
| T1→T2,T4,T5,T6 | lang.current/t/fill_name/now_text/localize | consistent; T4/T5 extend localize (shared file, sequential) |
| T2 self | `stt_fast.stt_config()[:3]` on a frozen dataclass (not subscriptable) | conflict — ruling P1 |
| T2↔T3 | stt_fast.py + ultron_desktop.py _hear (shared files, sequential) | consistent |
| T2 self | `--check` block run needs Windows imports? | ruling P2 |
| T4 self | capture_cloud_requests helper unspecified; ultron_brain needs fastapi (now installed) | implementer builds helper by patching the brain's HTTP client |
| T4↔T5 | both modify ultron_brain.py + lang.py | sequential, consistent |
| T4 self | ultron_voice hindi trick applies only with en | consistent with spec |
| T5 self | action_id normalisation defined in test | consistent |
| T6 self | vitest + npm run build in frontend | env ready |
| T7 self | needs internet for Edge TTS + HF model downloads (faster-whisper small/tiny) | ruling P3 |
| T8 self | edits user's ~/.openjarvis/cloud-keys.env (on user's PC) | ruling P4 |

Ruling P1: test compares `(c.wake_model, c.stt_model, c.language)` instead of slicing; SttConfig stays a frozen dataclass as the interface says — cost: none.
Ruling P2: `python -m ultron.ultron_desktop --check` is run if it imports on Linux; if it fails only for Windows-only reasons, mark "da verificare su Windows" and rely on pytest — cost: user runs it on PC.
Ruling P3: T7 tries Edge TTS + model download in the cloud; if the network blocks it, the script is delivered ready, results "da eseguire sul PC dell'utente", no tuning changes applied — cost: tuning postponed.
Ruling P4: T8 cannot edit the user's PC file from the cloud; README documents `ULTRON_LANGUAGE=it` and `ULTRON_CREATOR=Federico` (user asked to be called "Federico" — treated as confirmation of the name) and the final message lists the two lines for the user to add — cost: one manual edit for the user.

## Tasks
Env: ultron-desktop extra can't sync on Linux (tflite cp311); installed edge-tts, icalendar, recurring-ical-events, pillow via uv pip. Never run 'uv sync' (would remove them); 'uv run' is inexact.
Task 1: dispatched implementer (sonnet), BASE 81fa723
Task 1: implementer DONE (3b52c2d). en now_text '%A %d %B %Y, %I:%M %p' from brain:1540.
Task 1: review Approved + Important (singular '1 process' confirm) + fill_name tidy minors -> fix round 1 dispatched
Task 1: fix round 1/5 (2 addressed, 0 open; commits 3b52c2d..4c5eea7)
Task 1: minor (deferred): fill_name edge residue only when name empty: 'xNOMEUTENTE' no leading boundary; leading-whitespace placeholder leaves stray comma; '(NOMEUTENTE)'→'()'.
Task 1: complete (commits 81fa723..4c5eea7, review clean)
Task 2: dispatched implementer (sonnet), BASE 4c5eea7
Task 2: implementer DONE_WITH_CONCERNS (e0190aa). --check fails at pick_mic (no PortAudio) after new asserts pass -> da verificare su Windows. English now uses cpu_threads()+warm().
Task 2: complete (commits 4c5eea7..e0190aa, review clean)
Task 2: minor (deferred): 'sottotitoli\b.*' hallucination pattern drops any utterance starting with 'sottotitoli' (narrow it); en now uses physical-core threads for wake model + warm(); Italian stop/wake words active in en too.
Task 3: dispatched implementer (sonnet), BASE e0190aa
Task 3: implementer DONE (49cda57). Design: if no voice after speculation, final audio = speculated audio (trailing silence dropped; is_owner sees trimmed audio).
Task 3: review Approved + Important (stale speculation CPU) -> fix round 1 (cancel queued + should_stop between segments; _hear bookkeeping test)
Task 3: fix round 1/5 (2 addressed, 0 open; commits 49cda57..d8bfc48)
Task 3: minor (deferred): ruff-formatted comment inside 'for (seg) in segs:' parentheses in _transcribe (cosmetic); stale spec may briefly share stt model with final transcription.
Task 3: complete (commits e0190aa..d8bfc48, review clean)
Task 4: dispatched implementer (sonnet), BASE d8bfc48
Task 4: implementer DONE_WITH_CONCERNS (8a7dea8). _mask_name in it mode; say_en stored for restate matching; no end-to-end Italian 'sì' via reply() test.
Task 4: review (opus) Needs fixes — CRITICAL 'si chiude?' approves risky action; Important: 'sì, però' approves; _mask_name no boundaries + unmasked tool results/live data/pilot; placeholder in sent emails. Rulings: '?' never approves; mask centrally in _chat_stream + pilot_mode._stream (it only); fill_name on outgoing text tool args. Fix round 1 dispatched.
Task 4: fix round 1/5 (5 addressed, 1 new open — part-masking swaps common words like 'della'; commits 8a7dea8..939f1dc)
Ruling: web_search 'query' args get the placeholder stripped, never the real name (privacy over search quality) — cost: searches mentioning the user lose the name.
Task 4: minor (deferred): template fixed words ('dimmi','oppure') count as restatement (harmless); vision cloud fallback screenshot may show name; tool_calls arguments not masked.
Task 4: fix round 2 dispatched
Task 4: fix round 2/5 (2 addressed, 0 open; commits 939f1dc..c4cb11d)
Task 4: minor (deferred): all-caps or lowercase single name part (e.g. 'MARCO', 'federico' alone with two-word creator) not masked — accepted trade-off.
Task 4: complete (commits d8bfc48..c4cb11d, review clean)
Task 5: dispatched implementer (sonnet), BASE c4cb11d
Task 5: implementer DONE_WITH_CONCERNS (ac45b8c). Extra: read_screen asks Italian answer in it; 'grazie' filler; self_dev/desktop_keys dynamic results untranslated.
Task 5: review Needs fixes (Important: loose sentinel rule toggles on 'la sfera di cristallo'); minors: loose self-dev status rule, trailing 'ehm'. Fix round 1 dispatched.
Task 5: fix round 1/5 (3 addressed, 0 open; commits ac45b8c..4581fa2)
Task 5: minor (deferred): self_dev / non-'Pressed' desktop_keys results untranslated; trailing-filler alternatives lack word boundary; looser sentinel phrasings go to cloud.
Task 5: complete (commits c4cb11d..4581fa2, review clean)
Task 6: dispatched implementer (sonnet), BASE 4581fa2
Task 6: implementer DONE (5457d17) after usage-limit resume. Deviations: transcribe default 'it' only when lang=it (en keeps auto-detect); callMe 'sir' treated as no name in it-IT; first-open it-IT not persisted until a setting changes.
Task 6: review Ready w/ Important (speech_health early-return lacks language). Controller added: user_name fallback for 'Federico' in HUD; Italian HUD acks/wake replies (no 'sir'). Fix round 1 dispatched.
Task 6: fix round 1/5 (3 addressed; commit 354f5d7). Re-review: new Important - name leaks to cloud via logTurn->hub history->relink->historyRef. Fix round 2 dispatched.
Task 6: fix round 2/5 (1 addressed, 0 open; commit b9f063e). Controller scoped re-review: clean.
Task 6: minor (deferred): relink may run before serverUserName arrives, so legacy history masking uses callMe only (legacy entries exist only from interim branch commits); misplaced doc comment above cloudSafe; Tauri transcribe ignores language; user-spoken name in HUD history masked only in it-IT; relink wiring untested.
Task 6: complete (commits 4581fa2..b9f063e, review clean)
Task 7: dispatched implementer (sonnet), BASE b9f063e
Task 7: implementer DONE_WITH_CONCERNS (3825e5c). Benchmark results: da eseguire sul PC (ruling P3). Tuning sweeps manual; latency n/d if no 3.5-4.5 s clip.
Task 7: controller review: no playback, no network in tests, script-only; accepted.
Task 7: complete (commits b9f063e..3825e5c)
PAUSED at user's request after Task 7 (2026-12-21). RESUME: Task 8 (README Italiano section), then Plan 3 final review, then Plan 4.
RESUMED by user ("prima finisci quello che hai da finire").
Task 8: controller did it inline (doc-only; ruling P4: user's keys file untouched, lines listed in final message). README "Italiano" section (25cbf6a). Full suite: 63 failed / 10165 passed, all failures in baseline (0 new); vitest 32 files / 165 passed.
Task 8: complete (commits 3825e5c..25cbf6a)
Final review (opus): Needs fixes. Critical: desktop SYSTEM says 'sir' + 'Sorry sir' fallback; name leaks via _prefetch/web_search query, vision look, HUD raw user history. Important: natural Italian yeses don't approve (+email path); execute() results English; Pilot English; HUD lacks Italian hallucination/stop filters. Minors 7-14 + 3 deferred to fix. Ruling: accept English shifts in item 12 (safer/negligible); Kokoro with Italian (item 11) documented, not fixed. Fix wave dispatched (one subagent).
Fix wave: STOPPED by user request after 7 commits (25cbf6a..9d62578), before its final verification run. PAUSED. RESUME: run verification (pytest tests/server + Plan3 tests, vitest, npm run build, brain self-check), check final-fix-report/item coverage, scoped re-review of fix wave, close Plan 3, then Plan 4.
RESUMED by user after fix-wave stop.
Fix wave verified by controller: pytest 916 passed, vitest 171, build ok, brain self-check ok. Scoped re-review: all items fixed; new Important = catastrophic backtracking in _YES (looping "sì sì ..."). Ruling: load-bearing (voice freeze), fixed inline by controller with bounded repeat {0,4} + regression test (8226b34); cost if wrong: a 6+ yes-word chain no longer approves (rare).
minor (deferred): desktop _STOP Italian words not re-verified in fix wave (added in Task 2 per ledger).
Plan 3: COMPLETE (81fa723..8226b34).
