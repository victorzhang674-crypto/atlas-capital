# Hand-off 4 — Stage 42 executor, part P1 — 2026-12-23 17:52 UTC

- **Original request (owner's words):** "please plan, execute and audit stage 42." (2026-12-17). No review pause (Rule 9.5.2).
- **Stage / status:** 42 — Portfolio optimizer (cvxpy) — `IN PROGRESS` (part 4, execution). Part P1: Task 1 done; Tasks 2–6 not started.
- **Branch / worktree / last commit:** `claude/priceless-meninsky-922c93` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/priceless-meninsky-922c93` · before this file's commit: `5fbf220` "stage-42 (part 4): task 1 — cvxpy, clarabel, scs, osqp dependencies". `origin` has the branch at `3778f71`; `5fbf220` and this hand-off commit are **not pushed** (see CI below). No upstream is set: the sandbox refuses to write `.git/config` (`could not lock config file ... Operation not permitted`), so compare hashes with `git ls-remote origin refs/heads/claude/priceless-meninsky-922c93`.
- **Role handing off:** executor, `local_0d7b3b2e-c4b0-4853-9a52-3324f3a528b1`, `claude-sonnet-5-6` / `medium`. Reason: the context guard reported a compaction and 61% of the compaction point (Rule 7.7, Rule 9.6). State below was re-read from git and the records.
- **Orchestrator:** `local_154b734e-d720-4063-b6cd-9458de8fb785` ("Continue Stage 42 (part 4) — orchestrator", `claude-opus-5-6` / `xhigh`).

## Done so far (with evidence)
- Gate: `uv run pytest -q` on `bdf572d` → 9440 passed (`artifacts/gate-pytest-bdf572d.txt`).
- Merge of `main` (`3168274`): `uv run pytest -q` 9440 passed, 92 deselected, exit 0; `make check` exit 0 (`artifacts/merge-*.txt`).
- Task 0b: `3778f71` (plan v2, 12 Decisions-log rows, Backlog rows, `show_findings.py`).
- Task 1: `5fbf220`. Red then green for `test_cvxpy_and_solvers_are_runtime_dependencies`; `uv run mypy src/atlas` clean (240 files), `ruff check .` and `ruff format --check .` clean. cvxpy 1.10.0, clarabel 0.11.1, scs 3.4.0, osqp 1.1.3, highspy 1.16.1; numpy 2.5.4 and scipy 1.18.1 unmoved.

## CI (check before any push)
Run 51396121578 on `3778f716f6daebe9ab7478b604d947a27574b545` was `in_progress` at 17:51 UTC (started 17:35:44). The orchestrator's instruction: check it before the next push; if it failed, stop and tell it. Pushing earlier may cancel it. API: `curl https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<sha>` with `allowed_domains: api.github.com`.

## Current position
Between Task 1 and Task 2. Nothing half-way; no uncommitted code.

## Next steps, in order
1. `get_session` "self" → `claude-sonnet-5-6` / `medium`; Rule 7.6 checks (no other continuation; `git status`, `git log` match).
2. Read `Project.md` (auto), head of `PROGRESS.md`, `brief.md`, `plan.md` lines 13–324 ("Global constraints", R1–R18, "Files", "How to work", "Part P1"). Print each task's findings first: `python3 Planning/stages/stage-42-optimizer/artifacts/plan-review/show_findings.py codebase:C3 codebase:C8` (ids are `reviewer:id`; reviewers codebase, testability, maths, safety).
3. Check the CI run above.
4. Tasks 2 → 6 in order, test-first, one commit each (`stage-42 (part 4): task n — <what>`), a `worklog.md` entry each with red and green runs.
5. End of P1: Tasks 1–6 tests, `uv run mypy src/atlas`, `ruff check .`, `ruff format --check .` green; push; CI green on the full SHA; report to the orchestrator: commits, test counts, dependency versions, solver fallback counts, CI, anything odd.

## Orchestrator's watch points for Tasks 5–6
- Clarabel at 1e-10 may return `optimal_inaccurate`, which the plan does not accept. Count how often it happens and report it; do not loosen tolerances.
- If a closed-form test misses its tolerance, send the measured error and the case; do not change the number.
- `opt_world.Oracle` must not import from `atlas.portfolio.constraints` or `vol_target`.
- If a step is blocked by auto mode or the sandbox, do not route around it; report what the block says.

## Task 2 survey (read, nothing edited)
- `src/atlas/core/config.py`: `LimitsConfig` about lines 113–155 (validator `_check_ranges_and_tiers`); `BlackLittermanConfig` about 2798, `PortfolioConfig` about 2837 (add `optimizer: OptimizerConfig`), `AtlasConfig` validators about 2867–2900 (add the `etf_sectors` sector check there). `FrozenMap` is imported from `atlas.core.types.base`.
- `config/limits.yaml` is the body of `limits`; add `max_turnover`, `min_position` with a comment each. `config/fund.yaml`: the `portfolio:` block starts about line 658, `black_litterman:` about 695; add `optimizer:` after it.
- Model the new test on `tests/unit/portfolio/test_black_litterman_config.py`, but its comment scanner keeps only lines with exactly four spaces of indent (C3); flow lists for `solvers` and `relaxation_order`; a comment on each `etf_sectors` line.
- C8: do not add a model-age key; read `portfolio.black_litterman.max_model_age_sessions`.

## Environment notes
- `UV_CACHE_DIR=$TMPDIR/uv-cache-s42 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 PRE_COMMIT_HOME=$TMPDIR/pre-commit` for `uv` and commits. Drop `UV_NO_SYNC` to re-sync; `allowed_domains` pypi.org, files.pythonhosted.org. Pre-commit hooks may need those domains if `$TMPDIR/pre-commit` is gone.
- Push with `allowed_domains: github.com`; one push attempt failed with `SSL_ERROR_SYSCALL` and the retry worked.
- Full `uv run pytest -q` takes 16–19 min; run it in the background (needed at the end of P2, P4, P6, not P1).
- Trailer: `Co-Authored-By: Claude Sonnet 5.6 <noreply@anthropic.com>`.

## Files to read first
`Project.md`, `PROGRESS.md` head, `brief.md`, this file, `plan.md` (lines 13–324), `worklog.md`.

## Not yet verified
CI on `3778f71`; the full suite on `5fbf220` (only the dependency-floor tests, mypy and ruff were run after the sync).
