# Executor hand-off 2 — Stage 41 — 2026-12-17

- **Role handing off:** executor (`claude-sonnet-5-5`, medium), chat "Stage 41 executor (part 2) — Tasks 4–9" (`local_ff4cf583-6d0d-4cda-a665-1831738c4e30`). Context guard at 60% after Task 7 and the Task 8 smoke run. The continuation keeps the role, model and effort (Rule 9.6) and is started by the orchestrator (`local_2f4b12f0-9342-4941-9017-365aca025ba3`).
- **Original request (orchestrator's brief):** do `plan.md` (v2) Tasks 4–9, test-first, one commit per task, Rule 6A checks, push after each, records in the stage folder, Task 9 verification; report to the orchestrator. No merge into `main`, no DONE tick.
- **Stage / status:** 41 — Views → Black-Litterman posterior — `IN PROGRESS`.
- **Branch / last commit:** `claude/upbeat-dewdney-7c8ed8` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/upbeat-dewdney-7c8ed8` · see `git log` (task commits: Task 4 `a447711`, Task 5 `7ef910d`, Task 6 `86f2226`, Task 7 `f52edf0`; Task 8 artifacts and this hand-off are in the commit after).

## Done (evidence in `worklog.md`)
- Task 4 `idzorek_omega` (32 tests); Task 5 `views.py` (71 tests, 100% coverage); Task 6 `expected_returns` etc. in `black_litterman.py` (`test_black_litterman.py` 112 passed; `black_litterman.py` and `views.py` 100% line+branch); Task 7 package API + `docs/black-litterman.md` + `docs/pods.md` lines (`tests/unit/portfolio` 957 passed; `mypy src/atlas` clean).
- Task 8: script and outputs in `artifacts/` (see below). Not yet "done": **T1 and T2 failed on 2021-06-07**, so I stopped (plan stop rule) and asked the orchestrator.

## Open problem (blocks Task 8 and everything after)
Pre-registered T1/T2 on 2021-06-07 (both prior modes): T1 mean +1.99% (≤ 0.5%), T2 move +2.92% (≤ 1%). T3 passes everywhere; T1/T2 pass on 2020-03-23. Diagnosis in `worklog.md` (Task 8 entry) and `artifacts/smoke/diag.txt`: hedged `total` rows are exactly market-neutral (w′Δμ = 0) but a long-biased synthetic set covering 39% of the market cap forces the equal-weighted no-view mean to −1.8%; the Systematic `sector_relative` rows are NOT market-hedged (w′Δμ −2.0…−2.3% alone); the pods' cross terms give the combined numbers. **Wait for the orchestrator's decision; change no reading until then.** Options I would put to it: (a) hedge `sector_relative` rows too (p′Σw = 0); (b) redefine T1/T2 (fund views alone, cap-weighted), recorded as an owner/orchestrator decision; (c) accept and document. Then rerun `smoke_run.py` if the code changes.

## Next steps, in order
1. Get the orchestrator's decision on T1/T2; implement test-first if it changes `black_litterman.py`/`views.py`/docs; re-run the smoke (`smoke_run.py`, ~1 min) and commit `stage-41 (part 2): task 8 — real-lake smoke run`.
2. Task 9 (plan.md): Verify command `uv run pytest tests/unit/portfolio/test_black_litterman.py -q`; `uv run pytest -q` (≈15 min, background, never two full runs at once); `make check`; `make test-integration`; raw outputs to `artifacts/`; coverage (`views.py`, `black_litterman.py` already 100% by `--cov=atlas.portfolio --cov-branch`; also the new config code `BlackLittermanConfig`/`PodConfig.view_basis` and `ExpectedReturns`); mutation testing of `views.py` + `black_litterman.py` (mutmut 3.8.1 installed at `$TMPDIR/s41/mutlib` with `--no-deps`; procedure and scripts of Stage 40 in `Planning/stages/stage-40-macro-event-pods/artifacts/mutation/` (run.sh, classify.sh); mutmut's forked workers SIGTRAP on this Mac, so re-run survivors with the plain `MUTANT_UNDER_TEST` harness; summary in `artifacts/mutation/mutation-summary.md`); records: worklog complete (list every code file), `verification.md` evidence block with each acceptance criterion and its test names (R3(c) stays NOT MET under "Known gaps"), `PROGRESS.md` handoff-note draft (status stays IN PROGRESS), Backlog changes (list in plan Task 9); commit `stage-41 (part 2): tasks 1–9, verification`; push; CI on the full SHA via curl.
3. Report to the orchestrator: hashes, counts, CI, deviations (below), what is not done.

## Deviations to report (all recorded in `worklog.md`)
- Task 3: M = τΣ with no views (plan text wrong; accepted by the orchestrator).
- Task 5: `collect_views(..., sessions_per_year=)` and `ViewSet.exit_pods` added; the Task 5 red step was not run separately.
- Task 6: the plan's "no-view mean ±0.5% and |corr(μ, β)| ≤ 0.3" is not a structural unit-level invariant; the unit test asserts w′Δμ = 0 (≤ 1e-12) for hedged rows against > 10% for plain rows, and a ±0.5% mean on a 7-view set (22% of the fixture's cap). `_per_listing` is imported from `factor_model` (private name).
- Task 8: T1/T2 failure above.

## Environment notes
- Each Bash call is a fresh shell: `export UV_CACHE_DIR=$TMPDIR/uv-cache-s41 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 PRE_COMMIT_HOME=$TMPDIR/pre-commit` in every call that runs uv or `git commit` (`$TMPDIR` is per session, so the earlier `s38/s41` dirs may be gone: mutlib was reinstalled with `uv pip install --target $TMPDIR/s41/mutlib --no-deps mutmut==3.8.1` and `allowed_domains: ["pypi.org","files.pythonhosted.org"]`; the uv cache may need a re-download).
- Push: `git push origin claude/upbeat-dewdney-7c8ed8` with `allowed_domains: ["github.com"]`; CI: `curl https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<full sha>` with `allowed_domains: ["api.github.com"]`.
- Smoke: `ATLAS__DATA__LAKE_PATH=/Users/zzjsmacbookair/Projects/atlas-capital/data MPLCONFIGDIR=$TMPDIR/mpl uv run python -u Planning/stages/stage-41-black-litterman/artifacts/smoke_run.py <lake> <out dir>` (lake read-only; fingerprint check inside).
- `sed -i ''` on macOS; never `cd` into a package folder under `src/atlas`; `mypy src/atlas` takes > 2 min; full serial suite ≈ 15 min in the background.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, `brief.md`, `plan.md` (v2), `worklog.md`, `verification.md`, this file, `handoffs/executor-handoff-1.md`, `src/atlas/portfolio/{black_litterman,views}.py`, `tests/unit/portfolio/{test_black_litterman,test_views,bl_world}.py`.

## Not yet verified
The full suite, `make check`, `make test-integration` and CI on the Task 1–8 commits have not been run (only targeted tests, `mypy src/atlas` and ruff); coverage of the config/contract code and all mutation testing.

- **Continued by:** executor part 3a — Agent subagent of the orchestrator local_2f4b12f0-9342-4941-9017-365aca025ba3 (session start refused; Rule 9.2.5), 2026-12-17
