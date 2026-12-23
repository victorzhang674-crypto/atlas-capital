# Hand-off 2 — Stage 42 orchestrator — 2026-12-23 17:05 UTC

- **Original request (owner's words):** "please plan, execute and audit stage 42." (2026-12-17). No review pause for the owner (Rule 9.5.2). Latest word in this chat: "continue" (2026-12-23).
- **Stage / status:** 42 — Portfolio optimizer (cvxpy) — `IN PROGRESS` (part 2, planning). No code yet.
- **Branch / worktree / last commit:** `claude/priceless-meninsky-922c93` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/priceless-meninsky-922c93` · `7f65dcc` "stage-42 (part 1): plan v1 (reviewed draft), orchestrator hand-off 1". Not pushed. Expected on top: one commit holding this file and a `worklog.md` entry, then a merge of `main`.
- **`main` has moved:** `main` = `origin/main` (local refs) = `431c59e` "planning: Rule 9 models moved to Opus 5.6 and Sonnet 5.6". It changes five Markdown files only. `git merge-tree --write-tree HEAD main` reported no conflict.
- **Role handing off:** orchestrator, chat "Continue Stage 42 (part 2) — orchestrator" (`local_c9dfc17f-d2ad-4536-9e17-046d4c2aa144`), `claude-opus-5-6` / `xhigh`.
- **Why now:** the app compacted this chat at 341,181 tokens (snapshot `precompact-71b11949-…-20261223T170122Z.json` in `.context-guard/` of the main checkout). Rule 7.7 applies. The state below was rebuilt from git, the files and the transcript after the compaction.

## The model question is settled
- Orchestrator `claude-opus-5-6` / `xhigh`; executor `claude-sonnet-5-6` / `medium`; auditor `claude-sonnet-5-6` / `high`.
- Owner's words, read in the transcripts: "Keep Opus 5.6" (this chat); "yes, keep opus 5.6 and update the rule files" (chat "Stage 42 plan and audit").
- The rule files and the Decisions-log row are already done on `main` in `431c59e`, by another session. **Nobody edits `Project.md` or `CLAUDE.md` for this on the stage branch, and no second row is written**: merging `main` brings both in. This replaces the row I asked the executor for at 15:49 UTC.
- Until that merge, the checkout's `Project.md` and `CLAUDE.md` still say 5.5. Do not stop on that difference.

## Done so far (with evidence)
- **Gate (Task 0):** `uv run pytest -q` on `bdf572d` → 9440 passed, 92 deselected, exit 0 (2026-12-17, `artifacts/gate-pytest-bdf572d.txt`). Not re-run since.
- **Rule 7.6 checks** passed at the start of this chat.
- **Read in full:** `brief.md`, `plan.md` (v1), hand-off 1, all 88 findings, and four of the five research reports (config-limits, contracts-pods, risk-model-data, cvxpy probe). **Not read:** the spec/roadmap report.
- **No repo file changed** in this chat except this one. Plan v2 is **not started**; `plan.md` is still v1 and must not be executed.

## Decisions for plan v2
I checked hand-off 1's working decisions against the 88 findings and **confirm them all, except as changed here**. Hand-off 1 stays the reference for the numerical contract, solvers, budgets, netting, dust, relaxation, tests and task order.

### Changed
1. **Empty proposal (hand-off 1, "To scrutinise").** A proposal states the pod's whole book, so held names it does not list are **closed**, reason `not_proposed`, with an alert when an empty proposal closes a book. Only a *missing* proposal means "no information" and is held.
   - Evidence: the `PodProposal` docstring (`src/atlas/core/types/portfolio.py:60-61`). `PodBase` runs `apply_mandate` on the proposal (`src/atlas/agents/pods/base.py:382`), and its rule 7 adds every held name with neither a view nor a weight to the exits.
   - The owner was told of this change and has not objected.

### Refined
2. **`prior_only`** means no new positions and no increases. Names whose views were dropped follow hand-off 1's drop-reason table (close, or hold shrink-only with μ = 0).
   - This refines "callers must keep the current book" in `black_litterman.py:492-494` and `docs/black-litterman.md:166-167,187`, and Backlog line ~722. It needs a Decisions-log row and an edit to that doc.

### Added
3. **Cost horizon of held names.** They have no view horizon, so add `portfolio.optimizer.held_horizon_sessions`, default 21 (a judgement, not tuned). Borrow is still charged. The amortised round-trip cost is about 1.2% a year against a 0.3% borrow fee, so a held short is not covered for the fee alone.
4. **Zero budget.** `b_p = 0` closes the pod's book whatever its kind, reason `zero_budget`.
5. **Weight pods** are scaled down only, to σ_p. Fund caps apply at level 2, where an unshortable short is cut to 0.
6. **Level 2 closed form for tests:** when only the vol cap binds, `w = s·t_eff/σ(s)` (radial).

### Facts v2 needs
- Checked in the code: `backtest.costs.half_spread_bps` 5.0 and `borrow_gc_annual` 0.003; `max_proposal_age_sessions` 10 and `max_model_age_sessions` 30 (`config/fund.yaml:706-719`); drop reasons in `views.py:74-76`.
- From the research reports, not re-checked:
  - A new config key needs its YAML value equal to the code default, and a comment (`test_every_config_key_is_written_in_yaml`, `test_every_yaml_key_has_a_comment`, `test_repo_backtest_profile_fully_populated`).
  - Timing tests are registered in `tests/unit/test_toolchain.py::TIMING_TESTS`, with the marker directly above the `def`.
  - `test_portfolio_package.py::test_public_api` asserts set equality of `__all__`.
  - Pod budget / `max_gross`: fundamental_ls 0.30/0.60, systematic 0.25/0.50, statarb 0.15/0.30, global_macro 0.20/0.40, event_driven 0.10/0.20 (`max_weight` 0.015).

## Current position
Before Task 0b. Nothing is half-way.

## Next steps, in order
1. `get_session` "self" → `claude-opus-5-6` / `xhigh`; then the Rule 7.6 checks.
2. Take the executor's report on the merge of `main` and the post-merge checks (see Role sessions). If it has not arrived, start on step 3: the executor's work does not touch `plan.md`.
3. Write plan v2 into `plan.md`: v1, plus hand-off 1's decisions, plus the changes above, plus a "Review of v1 → decisions" section covering all 88 findings.
4. Executor, Task 0b: commit v2, add the Decisions-log and Backlog rows, push the branch. Then parts P1–P6 (hand-off 1), one role at a time.
5. Auditor (`claude-sonnet-5-6`, `high`), then `DONE`, the merge into `main`, the merged-result checks and CI (Rule 9.5).

## Open problems, and what is owed to the owner
- **Risk-model bias:** raised with the owner on 2026-12-23, no answer yet, does not block. The model under-predicts risk by about 6–10% on average (bias 1.856 in 2020). Proposal: fix it at a checkpoint after Stage 43 and before the Stage 56 backtests. It still needs its Decisions-log row, and the Stage 42 docs and `verification.md` must say ±0.5% is in-model accuracy.
- No failing tests are known.

## Role sessions
- **Executor** `local_0d7b3b2e-c4b0-4853-9a52-3324f3a528b1` ("Stage 42 executor — gate check and setup"), set to `claude-sonnet-5-6` / `medium`, idle at 17:03 UTC. It had asked how to record the rule-file approval; the answer is the section on the model question. Asked, in this order: commit this file, merge `main` into the stage branch, run the post-merge checks, push, report to the new orchestrator.
- **Auditor:** none yet.
- **Starting chat** `local_5aadd5fb-a1f4-432d-9370-36e57ef1860b` ("Stage 42 plan and audit"): finished with the task (Rule 7.5).

## Environment notes
- Env vars for `uv`: `UV_CACHE_DIR=$TMPDIR/uv-cache-s42 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 PRE_COMMIT_HOME=$TMPDIR/pre-commit`. The uv cache may be gone. No cvxpy in `.venv` yet.
- Network git needs `allowed_domains` with `github.com`, or the owner's Terminal panel. `git rev-parse --short` takes one ref at a time.
- The account's usage limit stopped the executor once. Run one role at a time.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, `brief.md`, this file, `handoffs/handoff-1.md`, `plan.md` (v1), `artifacts/plan-review/`, `worklog.md`.

## Not yet verified
Everything in v2 and all Stage 42 code. No test or check was run in this chat. The full suite is re-run before any `DONE` claim.
