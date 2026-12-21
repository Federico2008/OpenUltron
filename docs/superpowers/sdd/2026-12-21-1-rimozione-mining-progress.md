# SDD ledger — plan: /home/user/OpenUltron/docs/superpowers/plans/2026-12-21-1-rimozione-mining.md

(Resumed in cloud session from docs/superpowers/sdd/2026-12-21-1-rimozione-mining-progress.md; original rows below.)
Branch (cloud): feature/italiano-whatsapp-avvio-go9zof (required by session; same commits as feature/italiano-whatsapp-avvio + docs commit 42f38cd)

Branch: feature/italiano-whatsapp-avvio
Spec: docs/superpowers/specs/2026-12-21-italiano-avvio-whatsapp-mining-design.md (Parte 1)

## Pre-flight scan
| Pair / task | Produces vs consumes | Finding |
|---|---|---|
| T1 ↔ T2 | T1 FORBIDDEN regex + guard tests; T2 removes code until guard (except pyproject) passes | consistent |
| T1 ↔ T3 | T3 makes test_pyproject_has_no_mining_extras pass | consistent (stays red between T1 and T3 by design) |
| T2 ↔ T3 | T2 touches src/tests; T3 pyproject/uv.lock/docs | no shared files |
| T1 self | tests vs code: only test file | ok |
| T2 self | compat tests use placeholder `store.record(...)` | implementer adapts to real API (ruling below) |
| T3 self | step 4 manual re-creation of mining dir then deletion | ok |

Ruling: T2 compat test placeholders (`load_config(p)`, `TelemetryStore(db)`, `store.record(...)`) are adapted to the real signatures — plan explicitly says so — cost if wrong: weaker test, caught in review.
Ruling: guard regex intentionally excludes bare "miner"/"mining" words (learning's TrainingDataMiner, evals research_mining) — spec text says word-boundary "miner"; the plan's narrower regex satisfies the spec's intent (no false positives) — cost if wrong: a re-added mining module named without "pearl"/registry names could slip; ultron.mining import check covers the main case.

## Tasks
Task 1: dispatched implementer (haiku) agent ab59a2f863f386232, BASE 3fd7ad9
Task 1: implementer DONE_WITH_CONCERNS (567d878). Concerns: no git identity; pytest needs `uv run --extra dev`.
Ruling: commits use per-command identity `-c user.name="Federico" -c user.email="noreply@localhost"` + trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; never change git config — user has no identity set; local branch only — cost if wrong: user amends authors before pushing.
Ruling: tests run with `uv run --extra dev pytest` (verified desktop/voice extras still installed after) — cost if wrong: none.
Task 1: complete (commits 3fd7ad9..567d878, review clean; minors: author identity, src-only scan by design)
Task 2: dispatched implementer (sonnet) agent aa57bfb29a968c0eb, BASE 567d878
Task 2: implementer STOPPED before any change (user moving session to cloud); redo from BASE 567d878
Ruling: cloud env is Linux; Windows-only behaviour is marked 'da verificare su Windows' in ledger, tests still run — cost if wrong: user finds Windows issues on own PC.
Task 2: re-dispatched implementer (sonnet) in cloud, BASE 42f38cd
Task 2: implementer agent a5aec1f71987a158a
Ruling (user request, cloud): notify user (PushNotification, short Italian) after EVERY completed task, plus blocking questions — supersedes 'only per plan'.
Task 2: implementer DONE_WITH_CONCERNS (7a4b879). Also removed tests/cli/test_cli.py::test_mine_subcommands_exist (not in brief list). Full suite has env-caused failures; baseline comparison pending.
Task 2: complete (commits 42f38cd..7a4b879, review clean; minors: legacy-DB compat test weak (no pre-existing telemetry table w/ mining_session_id) -> deferred to final review fix wave; scripts/mining & scripts/pearl still exist -> check Task 3)
Push blocked: 403, Claude GitHub App not installed on fork; user notified. Commits are local only until fixed. Baseline failures at BASE saved in .superpowers/sdd/baseline-fails-42f38cd.txt
Task 3: dispatched implementer (sonnet), BASE 7a4b879
Task 3: implementer agent ac6b1319b28e7fe16
Baseline at 42f38cd: 106 failed, 9340 passed, 415 skipped, 10 errors (list in .superpowers/sdd/baseline-fails-42f38cd.txt). Push still 403 after user installed GitHub app; asked user to re-link.
Task 3: implementer DONE_WITH_CONCERNS (982ca58). uv sync with desktop extras fails on Linux (tflite-runtime cp311-only) -> da verificare su Windows. Suite: 102F/9201P/10E vs baseline 106F, no new failures.
Task 3: review Approved; minor -> fix round 1: empty 'Development:' nav in mkdocs.yml:200 (resumed implementer)
Task 3: fix round 1 a8a7d23 (1-line deletion, controller verified via git show — trivially scoped)
Task 3: complete (commits 7a4b879..a8a7d23, review clean; note: desktop-extras uv sync da verificare su Windows)
Final review (opus): with fixes. Fix wave: (1) strengthen legacy telemetry DB test, (2) CHANGELOG Unreleased entry w/ manual miner cleanup steps, (3) realistic legacy [mining] config test. Minors 4-6 parked: guard src-only per spec; NULL column in export harmless; commit author per ruling.
Ruling: (cloud) Stop hook requires committer noreply@anthropic.com: set repo-local git config user Claude/noreply@anthropic.com in the cloud clone and rebased 7a4b879..HEAD with --reset-author (unpushed, own branch). Supersedes the per-command Federico identity ruling for cloud commits — cost if wrong: authorship cosmetic, user can amend.
SHA map after rebase: 7a4b879->1b2390d, 982ca58->b8aeec5, a8a7d23->3179930, 4cb241e->fbbf02f (fix wave)
Final fix wave re-review: Approved. Parked minor: CHANGELOG paths use ~/.openjarvis (also OPENJARVIS_HOME possible) — cosmetic.
PLAN 1 COMPLETE (3179930..fbbf02f fix wave; branch commits 567d878..fbbf02f)
