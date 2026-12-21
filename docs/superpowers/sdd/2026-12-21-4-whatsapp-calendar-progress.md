# Plan 4 ledger (WhatsApp + Calendar). BASE 1889d6e (end of Plan 3).
Preflight:
Ruling Q1: Review Focus says "sì, ma…" may approve via _YES_AND; Plan 3 (final) made "sì ma/però" NOT approve and "?" never approve. Plan 3 semantics win (safer). Cost if wrong: user must say a plain "sì" on WhatsApp.
Ruling Q2: plan says Node 26; cloud has Node 22.23. Bridge tests/build run on 22 (npm ci --engine-strict=false done). Cost if wrong: Node-26-only API slip; verify on PC.
Ruling Q3: real WhatsApp (QR/phone) and Google OAuth cannot run in cloud: tests use fakes; live checks listed for the user's PC (Task 8). No network in tests.
Ruling Q4: Plan 2 carry-over: Task 7 must wire run_checks(extra=...) in run_sequence/ChecklistWindow, add 'whatsapp' to ROW_ORDER, add repair('relink_whatsapp').
Ruling Q5: new dep qrcode: add to pyproject extra + `uv lock`; install in cloud with `uv pip install qrcode` only; never `uv sync`.
Ruling Q6: implementers never start Ultron, never play audio, never send a real WhatsApp message or touch the user's Google account.
Task 1: dispatched implementer (sonnet), BASE 1889d6e
Task 1: implementer DONE (656235f). Review Needs fixes: Important time-dependent test (brief fires 08-12). Minors taken in fix: never-raise wrap, atomic dedup lock, no double prefix. Fix round 1 dispatched.
Task 1: minor (deferred): Telegram sender returns True without delivery confirmation (_telegram swallows errors). Dedup consumes key on failed send by design: Task 3 WhatsApp sender must queue+return True.
Task 1: fix round 1/5 (4 addressed, 0 open; 0bc9560). Controller scoped re-review clean; 862 passed.
Task 1: complete (commits 1889d6e..0bc9560, review clean)
Task 2: dispatched implementer (sonnet), BASE 0bc9560
Task 2: implementer DONE_WITH_CONCERNS (8adbdb6): sent event only in self-chat mode; media/send paths untested (need live Baileys -> PC).
Task 2: review Needs fixes: Important send guard untested; non-string jid crash. Minors taken: private tmp + 0600 + cap, ephemeral unwrap, send_image only self-chat, normalized send jid, exclude tests from build. Fix round 1 dispatched.
Task 2: minor (deferred): upsert type 'append' (history sync) reaches Python - Task 3 5-min rule covers; TARGET=number accepts commands only from self chat (bridge), send-only target - confirm in Task 3/8; Baileys user.lid availability to verify on PC.
Task 2: fix round 1/5 (7 addressed, 0 open; a4bd56c). Controller scoped re-review clean.
Task 2: complete (commits 0bc9560..a4bd56c, review clean)
Task 3: dispatched implementer (sonnet), BASE a4bd56c
Task 3: implementer DONE_WITH_CONCERNS (4b0beb6): channel event_hook + write_command added; remote.handle stub until Task 4; whisper path untested; TARGET=number chat never reaches Python (bridge self-only).
Task 3: review Needs fixes: Important STOP behind lock/ordering; transcription on reader thread; startup can block/crash. Minors 4-10 taken. Fix round 1 dispatched.
- Task 3: fix round 1 (2652172) re-reviewed by controller: all 10 items verified; 856 passed (1 pre-existing Windows npm fail). COMPLETE. minor (deferred): voice STOP can wait behind other voice transcriptions (not behind text tasks).
- Ruling (Task 4): plan omits ultron.remote.handle from Task 4 files though Task 3 imports it; Task 4 also creates src/ultron/remote.py (handle(text)->str via brain reply with conv='whatsapp').
- Task 4: implemented ace27a6 (remote_guard, remote.py, pilot request_stop/remote shots); 882 server tests pass. Review dispatched.
- Task 4: review Needs fixes: C1 STOP blocked by remote._lock; I2 HELD text leaks via _instant; I3 RISKY missing bugbounty_scope/recon, open_website, open_app; I4 pilot "Continuo?" not a pending plan. Fix round 1 dispatched.
- Ruling (Task 4 RISKY): add bugbounty_scope, bugbounty_recon, open_website, open_app, lock_pc, sentinel_mode (keep plan's bugbounty_scan); remember/forget/reminders stay unguarded (low risk, user-facing convenience).
- Task 4: fix round 1 (f76bdd8) re-reviewed by controller: C1/I2/I3/I4 + minors verified; 967 passed. COMPLETE. minor (deferred): real instant_it "scorri giù" path vs HELD not exercised with real rules (finish_reply safety net covers); 120 s window starts at gate(), not at ASK send; shot temp file removed by 60 s timer (not on 'sent').
- Task 5: implementer dispatched (gcal_link, fake http only).
- Task 5: implemented 1ffc5a5; 912 server tests pass. Review dispatched.
- PAUSE requested by user (switching model): after Task 5 review returns, record verdict and STOP; do not dispatch fixes until user says go.
- Task 5: review Needs fixes (NOT yet dispatched — paused for model switch). Fix list for round 1 (send to the Task 5 implementer, or to a new one):
  C1 gcal_link.py ~251-257/_call ~293: delete token only on 400/401 invalid_grant/invalid_client; network/5xx/429 -> GcalError("Google Calendar non è raggiungibile ora.") keep token; tests ConnectError, 503, invalid_grant.
  I2 assistant_tools ~970: delete confirm must fetch gcal_link.get_event(event_id, cal) and use real title/_quando; ignore model title/when; GcalError -> no confirm; test mismatched title.
  I3 DST: _aware -> dt.astimezone() for naive; _parse -> .astimezone() no arg; all-day combine(d,time.min).astimezone(); drop/limit local_tz(); test with TZ=Europe/Rome across DST.
  I4 catch GcalError in calendar_events()/run -> Italian text; note for Task 6: wrap list_events/calendar_events in try/except.
  Minors: _H.timeout=5; abort on error=access_denied; wrap httpx.HTTPError in exchange_code/connect -> GcalError (CLI no traceback); dedupe calendars(); update_event keep all-day as date; 404/410 on delete = success; add update/delete_calendar_event to prompt tool list ultron_brain.py ~470; doc: 7-day token in test mode up front, Workspace "Interno", restart after editing ULTRON_CALENDARS, "Google Auth Platform" menu names.
- RESUMED by user (model switched). Task 5: fix round 1 dispatched to new implementer (sonnet), BASE 1ffc5a5.
- Task 5: fix round 1 (7bce25e) re-reviewed by controller: C1/I2/I3/I4 + minors verified; 24 new tests fail on old src, 948 passed on new. COMPLETE. minor (deferred): delete_event detects 404/410 from the GcalError text; Google Auth Platform menu names unverified against live console.
- Task 6: dispatched implementer (sonnet), BASE 7bce25e
- Task 6: implemented 11e966a; controller review: 1 bug (first tick skipped within 300 s of PC boot, _last_run=0.0 vs monotonic) fixed by controller with failing test first (57165cd). COMPLETE. minor (deferred): a wrong ID in ULTRON_CALENDARS makes list_events fail for all calendars (alerts silent, chat shows error 404).
- Task 7: BASE 57165cd
- Task 7: rulings: Pilot notices only for PC conversations, ending "Rispondi dal PC." (a SÌ in WhatsApp cannot reach a PC conversation); relink deletes auth/ only after a logout; QR window is a separate process; startup summary deduped per day+content, WhatsApp row excluded.
- Task 7: implemented 7c8c31a; controller review: missing notice when Pilot from PC runs out of steps, fixed test-first (6af77cc). 293 + 916 passed. COMPLETE. minor (deferred): with WhatsApp off the row shows a green tick without "Spento" (info text only shown on warn/fail).
- Task 8: started by controller (docs only), BASE 6af77cc
- Task 8: docs written by controller (57d6d42). Bridge tests 12/12. Full suite: 10521 passed, 65 failed: 63 also fail on 42f38cd (openjarvis_rust missing in cloud), the other 2 (npm windows, sdist packaging) fail only because the bridge dist/ was built locally; both pass on a clean checkout. This corrects the earlier "pre-existing Windows npm fail" note. Real test with phone (Step 3) and keys file edit left to the user. COMPLETE.
- Final review: package 1889d6e..57d6d42
- Final review (opus): Needs fixes. C1 Node->Python pipe decoded cp1252 on Windows (SÌ broken, emoji kills link); I1 string instant commands skip SÌ gate; I2 scheduler starts before WhatsApp sender registered; I3 any "connection" error = stuck in error; I4 bridge reconnect without backoff; I5 expired Google grant silent; I6 partial npm install unrecoverable; I7 guide lacks uv sync (qrcode). Minors M1-M11 + 2 deferred minors.
- Ruling (final): single fix wave takes C1, I1-I7, M1-M11, tzset guard, bad ULTRON_CALENDARS id, "Spento" on the row.
- Ruling (final M9): forwarded messages in the self chat are ignored by the bridge (someone else's words must not become commands). Cost if wrong: forwarding a voice note to yourself does nothing.
- Ruling (final I1): from WhatsApp, turning ON vision/pilot, restart, voice setup and voice deletion need a SÌ; turning things OFF does not.
- Final fix wave dispatched (one implementer), FIX_BASE 57d6d42
- USER INSTRUCTION: do NOT push the final fixes until the user has read a summary of what was done/added/removed and OKs it. (Pushed so far: up to 57d6d42.) Overrides the Stop hook's push request.
- Final fix wave (0ffb6af, e271150, d32ec63, 5ec52a4): scoped re-review by controller, diff read in full: C1, I1-I7, M1-M11, T1, D1, D2 addressed; bridge 19 passed, 1326 + 977 passed. No residual load-bearing finding.
- minor (deferred): a reply whose send fails while the connection drops is lost; a 403 rate limit can make an extra calendar look unreadable for one read; reconnect.test.ts written together with the code (not seen failing).
- To verify on Windows: real pipe with accents/emoji, first npm.cmd install without console, QR pairing, reconnect after network loss, checklist and QR windows, Google connect/expiry, Pilot screenshots.
- Plan 4: COMPLETE locally. Not pushed: waiting for the user's OK on the summary.
