# Hand-off 1 — Stage 39 — 2026-12-13
- Original request (owner's words): "please plan, execute and audit stage 39."
- Stage / status: 39 — Systematic & Stat-Arb pods — IN PROGRESS (part 1 done; continue as part 2)
- Branch / worktree / last commit: `claude/eloquent-nash-85e90f` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/eloquent-nash-85e90f` · the commit "stage-39 (part 1): gate, plan, records" (check `git log -1`)
- Continued by: session local_c63bf9fb-8181-432a-a50f-a13de65251c4 (part 2), started 2026-12-13
- Done so far (with evidence):
  - Gate: Stage 38 DONE (verification.md ALL CRITERIA VERIFIED); `uv run pytest -q` at `22bea36` → 8533 passed, 92 deselected, exit 0 (`artifacts/gate-pytest.txt`).
  - `uv sync --group dev` done in this worktree (`.venv` exists; use `UV_CACHE_DIR=$TMPDIR/uv-cache-s39 UV_NO_SYNC=1`).
  - `plan.md` written: readings R1–R11, decisions D1–D10, Tasks 1–10. `worklog.md` chat 1 entry. `PROGRESS.md`: current stage IN PROGRESS; Decisions log row "Stage 39 readings R1–R11".
  - No code or test written yet.
- Current position: plan.md Task 1, step 1 (not started).
- Next steps, in order:
  1. Rule 7.6 checks (linked sessions, `git status` clean, `git log -1` is the part-1 commit).
  2. Execute plan.md Tasks 1–8 test-first, logging each in `worklog.md`:
     - Task 1: config. `SystematicPodConfig` and `StatArbPodConfig` in `atlas.core.config`; `PodConfig.systematic` / `.statarb`.
       - `_default_pods()` mirrors the YAML.
       - Every pod YAML needs `systematic: null` / `statarb: null` where unused, because `test_every_config_key_is_written_in_yaml` checks that every config key appears in YAML.
       - Mandates: systematic max_names 80, max_gross 0.50, horizons 21–63; statarb max_names 80, max_gross 0.30, horizons 1–63.
       - Update `test_pod_config.py` and keep `tests/unit/core/test_config.py` green.
     - Task 2: `Pod.diagnostics()` in `base.py`.
     - Tasks 3–5: `src/atlas/agents/pods/systematic.py`. Tests use the Stage 22 equity world: `tests/unit/quant/alpha/alpha_world.py` `build_equity_world`, `equity_config(min_names=5)`. That world imports `factor_world` from `tests/unit/quant/factors` (add it to `sys.path` as `tests/unit/quant/alpha/conftest.py` does).
     - Tasks 6–7: `src/atlas/agents/pods/statarb.py`.
       - Tests use `tests/unit/quant/statarb/statarb_world.py` (`planted_universe`, `build_pairs_lake`, `end_date=` for membership ends). It has 600 sessions to 2024-02-29; use a smaller `formation`/`corr_window` or `warmup_months` in test configs.
       - Equivalence test against `pairs_backtest` / `pairs_backtest_from_view`; see `tests/unit/quant/statarb/test_statarb_backtest_lake.py` for the pattern.
     - Task 8: registry `default_factories`, package `__all__` (update `test_pods_package.py`), `docs/pods.md`. That test checks headings and needles: add the new sections and keep the old ones.
  3. Task 9 real-lake smoke run (main lake read-only via `ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data`; in-sample dates only, ≤ 2021-12-31).
  4. Task 10: verification (brief's Verify, full suite, `make check`, `make test-integration`), coverage, mutation (mutmut overlay as in Stage 38: `Planning/stages/stage-38-pod-framework/artifacts/mutation/`), self-audit, records, commit `stage-39: Systematic & Stat-Arb pods`, merge into `main`, merged-result checks, push, CI.
- Design notes beyond plan.md (from reading the code):
  - Stat-Arb engine must match `pairs_backtest` exactly:
    - Formation happens on the first processed session and then on the first session of each month (`rebalance_dates` monthly).
    - Selection uses the members on the formation day and `lp` rows strictly before the day.
    - The breakdown p-value is re-tested when `(sessions since formation) % breakdown_every == 0` on the `formation` window ending the session before; a NaN test carries the last value.
    - z uses the pair's parameters at the start of the session. After `step`, parameters swap to `next_pair` once flat.
    - A pair is deselected only if it was open; a flat one is simply dropped.
  - `pairs_backtest` targets for session t use closes through t−1, which is the same data a pod sees at day t (view of t).
  - The view drops blocked symbols from `returns` and `universe`. `members_on(day)` exists on `DataView`.
  - The journal IC uses the label `compound_forward(daily, days, h)` from `atlas.quant.research.labels`, with `ic_history(...)` / `trailing_ic(...)` from `atlas.quant.alpha.calibration`. Pass `min_names=view.config.quant.research.min_names`.
  - `MultiFactorModel(config=..., ic_history=..., factor_store=...).predict_components(view, component_frame(view, config=..., factor_store=...))` gives `score` (composite z), `exp_return_ann` and `confidence`.
- Open problems / failing tests / suspicions: none (no code yet).
- Decisions taken and decisions still owed to the owner: R1–R11 taken (Decisions log). None owed.
- Environment notes: memory file `atlas-sandbox-commands` (uv env vars; `make check` and the serial suite take ~12 min; never run tests while a mutation run edits `src/`). Git push works from the sandbox with `allowed_domains: github.com`; CI can be read via `api.github.com`. Fast-forward `main` through the Terminal panel (`run_in_terminal`, `git -C ~/Projects/atlas-capital merge --ff-only <branch>`).
- Files to read first: Project.md, Planning/PROGRESS.md, this file, Planning/stages/stage-39-quant-pods/{brief.md,plan.md,worklog.md}, src/atlas/agents/pods/{base.py,mandate.py,registry.py}, src/atlas/quant/statarb/{signals.py,backtest.py}, src/atlas/quant/alpha/{multifactor.py,calibration.py}
- Not yet verified (must be re-run in the new chat before any DONE claim): everything; no stage verification has run.
