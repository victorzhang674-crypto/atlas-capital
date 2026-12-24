# Hand-off 13 — Stage 42, P2 executor — 2026-12-24
- **Role of the next chat:** executor, `claude-sonnet-5-6` at `medium`. Started by the orchestrator (Rule 9.6).
- **Original task (part 9 orchestrator's words, in substance):** "Go on with P2 now: Task 7, then Task 8 of `plan.md`, then report. ... Do not start Task 9: Tasks 7 and 8 are reviewed first."
- **Stage / status:** 42 — Portfolio optimizer — `IN PROGRESS`.
- **Branch / worktree / commit:** `claude/priceless-meninsky-922c93` · this worktree · `27b1e0b` (code), then the records commit that adds this file.
- **Done, with evidence:** Task 6d complete and accepted. `tests/unit/portfolio` 1472 passed, mypy and ruff clean; CI on `27b1e0b2bbd48426e4def4062d27de8fe1f6c75a` run 51552299458 success. **Task 7 is not started.**
- **Why now:** context past the `[context-guard]` 60% mark (323,772 tokens when it fired), and Tasks 7 and 8 do not fit.

## Next steps, in order
1. Confirm role, model, effort; `git status` / `git log`; re-run `tests/unit/portfolio`; check CI on the records commit.
2. Read `plan.md` R6, R7, R9, R10, R11, Tasks 7 and 8, the findings they cite (`artifacts/plan-review/show_findings.py`), and "Carried to later tasks" in Task 6d.
3. Task 7 test-first, then push and check CI on the full SHA; then Task 8, push and check CI. Then report to the orchestrator in at most 25 lines.

## The orchestrator's requirements for P2
- Task 7 must also kill fault #51 of Task 5b (dropping any soft family drops `single_short`; `worklog.md` table), G17 and Q03 (`artifacts/task-6d/fault-proof.md`); Task 8 pins `_TIE_BREAK` (K03).
- A test that runs OSQP alone may assert a solved book only where OSQP converges in under a tenth of its iteration limit (`plan.md`, Task 6d item 1).
- Task 6d's carried items: T10 (the `single_long`, `single_short`, `adv` binding tests also for SCS and OSQP alone) in Task 7; the Task 8 items (`bound_contextvars` for pod and level, C6, `_TIE_BREAK`, M4).
- Ask instead of guessing. The part 9 orchestrator `local_231ef96d-3802-4824-880c-48cf210a114e` said a part 10 orchestrator will send its id; until then ask part 9.

## Environment
- `export UV_CACHE_DIR=$TMPDIR/uv-cache-s42 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 PRE_COMMIT_HOME=$TMPDIR/pre-commit` (the commit hook needs the first and last).
- Push with `allowed_domains` `github.com`; read CI with `curl` against `api.github.com` (`gh` fails in the sandbox with TLS; logs: `gh run view <id> --log-failed` in the Terminal panel). CI takes about 33–40 minutes; a push cancels a running run.
- OSQP results differ between this Mac and CI's Linux (CI red on `64e1b5e` and `34e49ad`).
- The fault-proof script (`artifacts/task-6d/fault-proof.py.txt`) takes `FAULTS=<id prefix>` and `ONLY=<pytest -k>`; copy it under `$TMPDIR` to run it.
- `tests/unit/portfolio/test_optimizer.py`: `build()` records each set's inputs so `oracle_for` judges them; the oracle always applies the loose fund net and sector limits.

## Not yet verified
Full suite, `make check` and integration locally (CI covers `make check` and integration on `27b1e0b`). Nothing of Tasks 7 or 8 exists.

## Addendum — compaction (Rule 7.7)
This chat was compacted (367,159 tokens) before the hand-off was finished. Checked afterwards against git and CI: branch level with `origin`, tree clean at `9d142a6`, which changes only records after `27b1e0b`; run 51552299458 on `27b1e0b` success; `tests/unit/portfolio` 1472 passed as recorded in `artifacts/task-6d/end-of-p1-checks.txt`. CI on `9d142a6` (run 51557204487) was still running; the push of this addendum supersedes it, so check the run on the branch head. The guard's snapshot names branch `main`; the worktree's branch is `claude/priceless-meninsky-922c93`.
