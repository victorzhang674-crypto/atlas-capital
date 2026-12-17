# Executor hand-off 1 — Stage 41 — 2026-12-17

- **Role handing off:** executor (`claude-sonnet-5-5`, medium), chat "Stage 41 executor — Task 0b, Tasks 1–9" (`local_4a476d34-a9d4-4d99-82a9-4e263a272f9b`). Context guard at 60% after Task 3. The continuation keeps the role, model and effort (Rule 9.6) and is started by the orchestrator.
- **Original request (orchestrator's brief):** do `plan.md` (v2) Task 0b, then Tasks 1–9 in order, test-first, one commit per task (Rule 6A checks, push after each), log in `worklog.md`, Task 9 verification and records, report to the orchestrator. No merge into `main`, no DONE tick.
- **Stage / status:** 41 — Views → Black-Litterman posterior — `IN PROGRESS`.
- **Branch / last commit:** `claude/upbeat-dewdney-7c8ed8` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/upbeat-dewdney-7c8ed8` · `4e33a99` "stage-41 (part 2): task 3 — BL maths against He & Litterman" (pushed; level with origin). Earlier: `f3be674` (Task 0b), `cb9611a` (Task 1), `24a969a` (Task 2), `f0d8d70` (orchestrator hand-off 2).

## Done (with evidence; see worklog)
- Task 0b: gate artifacts, CI on `4426af6` green (run 49923461231), 9 Decisions rows + R3(c) row, handoff-1 "Continued by".
- Task 1: `BlackLittermanConfig`, `PodConfig.view_basis`, YAML; 2667 tests (core, portfolio, pods) passed.
- Task 2: `ExpectedReturns` contract; `tests/unit/core` 1122 passed.
- Task 3: `src/atlas/portfolio/black_litterman.py` maths (`Posterior`, `bl_posterior(prior, sigma, p, q, omega_diag, *, tau)`, `risk_aversion`, `equilibrium_prior`, `market_betas`, `PSEUDO_INVERSE_RTOL`); `tests/unit/portfolio/test_black_litterman.py` 41 passed; fixture `tests/unit/portfolio/fixtures/he_litterman_1999.json`; ruff and mypy clean.

## Decisions and deviations to remember
- **R3(c) NOT MET** (printed w* unobtainable): orchestrator chose option A (substitutes done; `verification.md` "Known gaps"; Decisions row). The orchestrator asks the owner at the DONE decision.
- Plan Task 3 says "no views → M = 0"; the maths (R2, R3d) gives M = τΣ, which is implemented and tested. Report this to the orchestrator in the Task 9 report (not yet reported).
- Test P uses the printed (−0.295, −0.705) so it can meet 1e-12 against the reference (same P).
- Λ in the plan (0.2976, 0.4176, 0.3168) = (1+τ) × the reference's Λ (0.2834, 0.3977, 0.3017).
- `handoffs/handoff-2.md` (orchestrator's) "Continued by:" is still to be filled with the part-3 orchestrator's title and id when it messages me (the continuation does this at its next commit). No part-3 orchestrator had started when this was written.

## Next steps, in order
1. Task 4 (Idzorek): add `idzorek_omega(p, sigma, confidence, *, tau)` to `black_litterman.py` (R4; `ω_k = τ(1−c)/c · p_kΣp_kᵀ`, ValueError for c ∉ (0,1], non-finite, non-finite ω); tests per plan Task 4 in `test_black_litterman.py` (100% → posterior equals the view, c-of-the-way for a single view with `(δΣ)⁻¹(μ−π)`, τ cancels out of μ, coincident 100% views average, 2-name sector case).
2. Task 5 `views.py` + `test_views.py`; Task 6 `expected_returns` end to end (read `src/atlas/quant/risk_model/factor_model.py` for `RiskModel`, `extend_model`, `_per_listing`, `MARKET`, `STYLE_NAMES`; `atlas.quant.alpha.calibration.grinold_alpha`; `StyleInputs`; `TradingCalendar`); Task 7 package API and docs; Task 8 real-lake smoke run (read-only lake); Task 9 verification, coverage, mutation, records, Backlog changes, CI check, report.
3. Always: test-first, one commit per task, `git add` only intended files, push after each commit, `git status -sb` level.

## Environment notes
- Each Bash call is a fresh shell: `export UV_CACHE_DIR=$TMPDIR/uv-cache-s41 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 PRE_COMMIT_HOME=$TMPDIR/pre-commit` in every call that runs uv or `git commit` (without UV_CACHE_DIR the pre-commit hooks fail on `~/.cache/uv`).
- Push: `git push origin claude/upbeat-dewdney-7c8ed8` with `allowed_domains: ["github.com"]`. CI: `curl https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<full sha>` with `allowed_domains: ["api.github.com"]` (`gh` fails on TLS in the sandbox).
- `uv run --no-project --python 3.12 --with mpmath==1.3.0 --with pyportfolioopt==1.5.6 …` needs `allowed_domains: ["pypi.org","files.pythonhosted.org"]` (cached now; the first install took 24 min).
- `sed -i ''` on macOS. Never `cd` into a package folder under `src/atlas`. Full serial suite ≈ 15 min in the background; never two full runs at once.
- `mypy src/atlas` takes > 2 min (run in the background); `uv run pytest <files> -q -p no:cacheprovider`.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, `brief.md`, `plan.md` (v2), `worklog.md`, `verification.md`, this file, `src/atlas/portfolio/black_litterman.py`, `tests/unit/portfolio/test_black_litterman.py`.

## Not yet verified
Everything after Task 3; the full suite, `make check` and CI on the Task 1–3 commits have not been run (only targeted tests).

- **Continued by:** "Stage 41 executor (part 2) — Tasks 4–9" (`local_ff4cf583-6d0d-4cda-a665-1831738c4e30`), started by the orchestrator
