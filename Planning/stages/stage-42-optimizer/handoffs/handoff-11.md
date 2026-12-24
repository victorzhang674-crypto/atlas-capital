# Hand-off 11 — Stage 42, Task 6d executor — 2026-12-24
- **Role of the next chat:** executor, `claude-sonnet-5-6` at `medium`. Started by the orchestrator (Rule 9.6).
- **Original task:** all of Task 6d (`plan.md`), from the part 8 orchestrator `local_d8b3cace-9130-48d7-8992-4b08854ae409` (or its successor, see `handoff-10.md`).
- **Stage / status:** 42 — Portfolio optimizer — `IN PROGRESS`.
- **Branch / worktree / commits:** `claude/priceless-meninsky-922c93` · this worktree · `8275849` (item 1), then this records commit.
- **Done, with evidence:** item 1 (OSQP probe bound and slack stop, the planned rule; the certified λ step was tried and removed, final decision in `worklog.md`): `test_optimizer.py` 97 passed, `tests/unit/portfolio` 1407 passed, mypy and ruff clean. See the last `worklog.md` entry.
- **Why now:** `[context-guard]` at about 323,000 tokens (60%).

## Next steps, in order
1. Confirm role, model, effort; check `git status` / `git log`; re-run `tests/unit/portfolio`.
2. Code items 2–6, each red then green, one commit per green step, then item 7 (docstrings).
   - Ideas, not yet tried. Item 3: catch `cp.error.SolverError, ValueError, ArithmeticError, osqp.OSQPException` (all three library errors subclass `Exception` directly; mypy may need an override for `osqp`). Item 4 needs the exception text out of `_run_solver`, which returns only the status: an optional keyword that collects it, as `max_iter` was added. The test fakes already forward `**settings`; the `Fault` helpers call `run(problem, solver)`.
   - cvxpy passes `warm_start=True` by default and re-applies settings on a re-solve, so the probe's lower iteration bound does not stick.
3. Tests only: T1, T2, T3–T9, T11, T12, T5's `oracle_for` extension with one negative test per kind, and the clip-box test (from `artifacts/step-reviews/task-6/test_extra.py.txt`). These should pass on the current code; if one fails, ask.
4. Fault proof in a copy under `$TMPDIR`, including item 1's faults (no probe bound; slack stop always or never; wrong certificate); save under `artifacts/task-6d/`.
5. Measured OSQP results at 60 and 120 names for the report (status, objective gap to Clarabel, seconds): not yet taken. `pytest --durations` showed the large-pod tests at about 0.2–1.4 s each, both solvers included.
6. Worklog, all checks, push, CI on the full SHA (about 40 minutes, in the background).

## Environment
- `export UV_CACHE_DIR=$TMPDIR/uv-cache-s42 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 PRE_COMMIT_HOME=$TMPDIR/pre-commit` (the commit hook fails without the first and last).
- The side-session notes folder is not writable from a session; use `artifacts/task-6d/`.

## Not yet verified
Items 2–7, the added tests and the fault proof do not exist yet. Full suite, `make check`, integration and CI on this work: not run (CI on the push of this commit: to be checked).
