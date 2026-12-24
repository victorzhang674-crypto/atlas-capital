# Hand-off 8 — Stage 42 orchestrator — 2026-12-24 03:10 UTC

- **Original request (owner's words):** "please plan, execute and audit stage 42." (2026-12-17); "please continue with stage 42 until completion" (2026-12-23); "Start part 6" (2026-12-24). No review pause (Rule 9.5.2). This waives no criterion.
- **Stage / status:** 42 — Portfolio optimizer (cvxpy) — `IN PROGRESS` (part 6). Part P1: Tasks 0b–6 are built. **Task 6 is not reviewed yet.** P2–P6 have not started.
- **Branch / worktree / last commit:** `claude/priceless-meninsky-922c93` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/priceless-meninsky-922c93` · `370b6f3` when this was written; the commit of this file comes on top.
- **Role handing off:** orchestrator, "Continue Stage 42 (part 6) — orchestrator" (`local_4c48c9b7-166e-480e-9977-3d1dd8cd9ea4`), `claude-opus-5-6` / `xhigh`.
- **Why now:** this chat was at 297k tokens. Not compacted: everything here was seen in this chat.

## Done in this part
- **Merge of `main` (Rule 9.8), `ca39a0a`:** `uv run pytest -q` 9769 passed; `make check` exit 0; `make test-integration` 53 passed, 15 skipped (14 need the real lake, 1 the full calibration). I read the three outputs (`artifacts/merge-*-ca39a0a.txt`), and compared `PROGRESS.md` with both parents: no row lost.
- **`plan.md`:** 13 decisions for Task 6, one more test in Task 7, one item in Task 8, all marked "(part 6)". No limit, tolerance or acceptance test was loosened.
- **Task 6** (executor's report; details, faults and questions in `worklog.md`): `dd2e97d` `restrict`; `ed52e5a` the solver chain and `solve_mvo`; `a3e2609` one more OSQP test. (a)–(l) pass; 2559 passed in `tests/unit/portfolio`, `tests/unit/core` and the dependency floors; mypy and ruff clean. 33 real Clarabel solves at 1e-10, none `optimal_inaccurate`.
- **CI:** success on `a3e2609` (run 51490956010, checked by me). `370b6f3` (run 51496907632) was still running; it changes records only, and the push of this file may cancel it.

## Decisions on the executor's report
- **"To 1e-6" in (b) and (g) is absolute, in NAV units** (decision 13), with objective and σ checks at 1e-9 beside it. The relative reading failed (1.1e-6 and 4e-6 of the largest weight), so this is the more lenient reading. A reviewer should judge it afresh.
- **λ from OSQP** is the penalty it actually solved, even when σ is up to `vol_tolerance` under the cap: accepted.
- **Log fields:** `optimizer.solver_failed` has no level or pod yet, which R5 asks for: now an item of Task 8.
- **Not strictly test-first:** the executor drafted `optimizer.py` before its tests, then moved it out and ran them red (an `ImportError` only). So the injected faults are the evidence that the tests bite, and the review must inject its own.

## Next steps, in order
1. `get_session` "self" → `claude-opus-5-6` / `xhigh`; Rule 7.6 checks. This file and a small `plan.md` change are being committed and pushed by the Task 6 executor (an `Agent` subagent of this chat); wait for that commit before starting a writer.
2. **Review Task 6** with a read-only workflow (Rule 9.8), about 3 agents, faults injected only in copies under `$TMPDIR`: (i) maths and numerics of `solve_mvo` (KKT, the dual → λ mapping, costs against `w0`, the borrow term, the tie-break, the OSQP bisection, the tolerance reading above); (ii) the chain, the clean-up and `restrict` as Tasks 8 and 10 will reuse them (R4.3, R4.4, R5, false infeasibility, non-finite results); (iii) test strength by injected faults. I have **not** read `optimizer.py`. Have the agents write long results to files and return short ones.
3. Triage, fixes test-first by an executor (`claude-sonnet-5-6` / medium), then the end of P1: push, CI.
4. P2 (Tasks 7–9), P3 (10–13), P4 (14–15), P5 (16), P6 (17) as in `plan.md`: one writer at a time, a review after each step, the full suite at the end of P2, P4 and P6.
5. Auditor (`claude-sonnet-5-6`, `high`). After `PASS`: `DONE`, merge into `main`, checks on the merged result, CI (Rule 9.5).

## Reading budget
A chat in this project **starts at about 146k tokens** (measured), not 100k, and earlier ones were compacted at 316k, 341k and 381k. The context guard assumes 538k, so **it will not warn in time**: check with `get_usage` and plan the hand-off at about 250k. Read `Project.md` (automatic), `PROGRESS.md` with `head -c 3000` only, this file, and the part of `plan.md` in hand. Do not re-read all of R1–R18, `constraints.py` or the findings: give them to the agents.

## Open problems, and what is owed to the owner
- **Risk-model bias:** with the owner since 2026-12-23; it does not block. Do not ask again unless it starts to.
- **Context guard threshold:** proposed to the owner as a card ("Make the context guard warn before compaction", `task_2804586c`). It is outside this stage. Do not propose it again.
- Fault #51 of Task 5b is still alive; Task 7 owes its test. OSQP's speed on large problems is unmeasured (Task 13). `constraints.py` has four partial branches (Task 16).
- `make check` on `ca39a0a` took 96 minutes instead of 12, cause unknown (the machine may have slept).
- No failing tests are known.

## Role sessions
- **Task 6 executor:** an `Agent` subagent of this chat, finished, then resumed only to commit this file.
- **Auditor:** none yet.
- Stopped or finished: `local_fe2535e4-…` (orchestrator, part 5), `local_8107eee4-…` and `local_0d7b3b2e-…` (executors), `local_154b734e-…`, `local_e5aa6ff0-…`, `local_c9dfc17f-…`, `local_5aadd5fb-…` (earlier orchestrators; the owner sometimes types in the last one).

## Environment notes
- `start_session` works only on a turn the owner typed; on other turns use the `Agent` tool (`model: sonnet`, `effort: medium`). An `Agent` executor can die with a lost connection, as the merge executor did: ask for a commit at every green step.
- `uv` prefix: `UV_CACHE_DIR=$TMPDIR/uv-cache-s42 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 PRE_COMMIT_HOME=$TMPDIR/pre-commit`. Push with `allowed_domains: github.com`; CI by full SHA through `api.github.com`.
- The full suite takes 12–19 minutes, `make check` about 12, integration 2–5, CI about 40. Run nothing else heavy beside them: the suite has wall-clock tests.
- Plan usage at 03:04 UTC: 57% of the 5-hour window (resets 04:40 UTC), 22% of the week.

## Not yet verified
The full suite, `make check` and integration on anything after `ca39a0a` (CI ran on `a3e2609`); the review of Task 6; Tasks 7–17. The full verification is re-run before any `DONE` claim.
