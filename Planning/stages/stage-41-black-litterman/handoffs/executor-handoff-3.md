# Executor hand-off 3 — Stage 41 — 2026-12-17

- **Role handing off:** executor part 3a (`claude-sonnet-5-5`, medium), an Agent subagent of the orchestrator `local_2f4b12f0-9342-4941-9017-365aca025ba3` (a session start was refused, Rule 9.2.5). The continuation keeps the role, model and effort (Rule 9.6) and is started by the orchestrator.
- **Original request (orchestrator's brief):** do `plan.md` (v2.1) Tasks 4–9, test-first, one commit per task, Rule 6A checks, push after each, records in the stage folder, Task 9 verification; no merge into `main`, no DONE tick. Part 3a: D10 records and code, Task 8 run 2, this hand-off. Task 9 is not 3a's.
- **Stage / status:** 41 — Views → Black-Litterman posterior — `IN PROGRESS`.
- **Branch / worktree / last commit:** `claude/upbeat-dewdney-7c8ed8` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/upbeat-dewdney-7c8ed8` · task commits: Task 4 `a447711`, Task 5 `7ef910d`, Task 6 `86f2226`, Task 7 `f52edf0`, Task 8 run 1 + hand-off 2 `a747ef7`, D10 records `7eea7ee`, D10 code `286adfc`, Task 8 run 2 (stopped) `87ece96`, hand-off 3 first version `a943100`, Task 8 closed (D11) `ec7d7a2`; this update is in the commit after.

## Done (evidence in `worklog.md`)
- Tasks 4–7 as in hand-off 2.
- **D10 (plan v2.1):** `sector_relative` rows market-hedged (`p = s_i − b_i·w_mkt`, `b_i = β_i − mean β over the sector`, Q unchanged, `BLView.beta` = b, `market` needed). Tests first (5 red), then green: `test_black_litterman.py` 116 passed; `tests/unit/portfolio` + `tests/unit/core` 2083 passed; `ruff check`, `ruff format --check` (726 files), `mypy src/atlas` (240 files) clean. Docs and docstrings updated. (`docs/black-litterman.md` had failed `ruff format --check` at HEAD since Task 7; fixed in `286adfc`.)
- D10 row in the Decisions log; "Continued by" of hand-off 2 filled.
- Task 8 done (run 2 with restated T3 and S1–S3; run 1 kept unedited in `artifacts/smoke/run1/`; closed by D11).

## Task 8: DONE by decision D11 (`ec7d7a2`)
Run 2's T1 mean (2021), T2 (2021, +3.55%) and S2 (2020, corr 0.445) are recorded FAILED as pre-registered and accepted by the orchestrator's D11 (plan § Amendment v2.2; mechanism in `docs/black-litterman.md` § Cross-pod coupling and in `verification.md`'s Task 8 block). Nothing is open. R10 is corrected: a pod's `source_contributions` entry is its share of the joint posterior, including cross-pod coupling. Backlog → 42 and → 54 added; D10 and D11 rows are in the Decisions log. `tests/unit/portfolio` + `tests/unit/core` 2083 passed; ruff, format, mypy clean after D11.

## Next steps, in order
1. Task 9 (plan.md): Verify command `uv run pytest tests/unit/portfolio/test_black_litterman.py -q`; `uv run pytest -q` (≈15 min, background, never two full runs at once); `make check`; `make test-integration`; raw outputs to `artifacts/`; coverage (`views.py`, `black_litterman.py` were 100% by `--cov=atlas.portfolio --cov-branch` before D10 — re-measure, the new `_place` lines are covered by the new tests; also the config code `BlackLittermanConfig`/`PodConfig.view_basis` and `ExpectedReturns`); mutation testing of `views.py` + `black_litterman.py` (mutmut 3.8.1 at `$TMPDIR/s41/mutlib` with `--no-deps`, reinstall if gone; procedure and scripts of Stage 40 in `Planning/stages/stage-40-macro-event-pods/artifacts/mutation/` (run.sh, classify.sh); mutmut's forked workers SIGTRAP on this Mac, so re-run survivors with the plain `MUTANT_UNDER_TEST` harness; summary in `artifacts/mutation/mutation-summary.md`); records: worklog complete (list every code file), `verification.md` evidence block with each acceptance criterion and its test names (R3(c) stays NOT MET under "Known gaps"; Task 8's status per the orchestrator's decision), `PROGRESS.md` handoff-note draft (status stays IN PROGRESS), Backlog changes (list in plan Task 9); commit `stage-41 (part 3): tasks 1–9, verification`; push; CI on the full SHA via curl (`allowed_domains: ["api.github.com"]`).
2. Report to the orchestrator: hashes, counts, CI, deviations, what is not done.

## Deviations to report (all in `worklog.md`)
- Tasks 3, 5, 6 as in hand-off 2.
- Task 8: run 1 and run 2 fail pre-registered checks, accepted by D11. A `sector_relative` view that is later dropped (e.g. an ETF) still requires `market` (the requirement is decided by the view's basis, as for `total`); not pinned by a test.
- `ruff format` fixed the markdown code block of `docs/black-litterman.md` (a Task 7 miss).

## Environment notes
- Each Bash call is a fresh shell: `export UV_CACHE_DIR=$TMPDIR/uv-cache-s41 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 PRE_COMMIT_HOME=$TMPDIR/pre-commit` in every call that runs uv or `git commit` (`$TMPDIR` is per session; the uv cache may need a re-download: `allowed_domains: ["pypi.org","files.pythonhosted.org"]`).
- Push: `git push origin claude/upbeat-dewdney-7c8ed8` with `allowed_domains: ["github.com"]`.
- Smoke: `ATLAS__DATA__LAKE_PATH=/Users/zzjsmacbookair/Projects/atlas-capital/data MPLCONFIGDIR=$TMPDIR/mpl uv run python -u Planning/stages/stage-41-black-litterman/artifacts/smoke_run.py <lake> <out dir>` (lake read-only, fingerprint checked; the script exits 1 on any failure and writes `failures` and `judgement` to `summary.json`).
- `sed -i ''` on macOS; never `cd` into a package folder under `src/atlas`; `mypy src/atlas` takes > 2 min (background); the nanobind "leaked function" lines at pytest exit are harmless noise.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, `brief.md`, `plan.md` (v2.1, § Amendment v2.1), `worklog.md` (the last four entries), `verification.md`, this file, `handoffs/executor-handoff-2.md`, `src/atlas/portfolio/{black_litterman,views}.py`, `artifacts/smoke_run.py`, `artifacts/smoke/summary.json`.

## Not yet verified
The full suite, `make check`, `make test-integration` and CI on the Task 1–8 commits have not been run (only targeted tests, `mypy src/atlas` and ruff); coverage after D10; all mutation testing.

- **Continued by:** executor part 3b — Agent subagent of the orchestrator local_2f4b12f0-9342-4941-9017-365aca025ba3 (Rule 9.2.5), 2026-12-17
