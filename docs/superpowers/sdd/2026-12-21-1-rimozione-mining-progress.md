# SDD ledger — plan: C:/Users/Federico/Documents/OpenUltron/docs/superpowers/plans/2026-12-21-1-rimozione-mining.md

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
