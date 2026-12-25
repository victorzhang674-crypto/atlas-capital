# Stage 42 — Portfolio optimizer (cvxpy) · Work log

Append entries in order. Record failures and dead ends as honestly as successes.

## 2026-12-17 — Task 0: gate check, stage folder (executor, session `local_0d7b3b2e-c4b0-4853-9a52-3324f3a528b1`, `claude-sonnet-5-5`, medium)
- Did: confirmed role with `get_session` self (`claude-sonnet-5-5`, `medium`); read `Project.md` and `PROGRESS.md`; copied `plan.md`, `worklog.md`, `verification.md` and `artifacts/` from `Planning/stages/_template/` into this folder (`plan.md` is still the template stub; the orchestrator will replace it with plan v2); `brief.md` untouched; set Stage 42 `IN PROGRESS` in `PROGRESS.md`.
- Ran: `UV_CACHE_DIR=$TMPDIR/uv-cache-s42 uv sync --group dev` → exit 0 (fresh `.venv`; `pyproject.toml` and `uv.lock` unchanged), 17:14–17:17 UTC.
- Ran (gate, Rule 4): `UV_CACHE_DIR=$TMPDIR/uv-cache-s42 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4 uv run pytest -q` at `bdf572d` → **9440 passed, 92 deselected in 1138.68 s (0:18:58)**, exit 0 (the file's last line is `exit 0`, appended right after the nanobind leak warning's last line with no newline). Wall clock 17:53:31 → 18:13:11 UTC. Output: `artifacts/gate-pytest-bdf572d.txt`. The nanobind leak warnings at exit predate Stage 41.
- Problems / fixes: my turn was cut by the account's 5-hour usage limit between the gate's end and the writing of these records; the orchestrator (`local_5aadd5fb-a1f4-432d-9370-36e57ef1860b`) read the gate output, confirmed it green and told me to resume. No code, tests or config were touched.
- Next: commit `stage-42 (part 1): gate check, stage folder` (not pushed); report to the orchestrator; wait for Tasks 0b–16.

## 2026-12-23 — Orchestrator hand-off 1 (executor, session `local_0d7b3b2e-c4b0-4853-9a52-3324f3a528b1`, `claude-sonnet-5-5`, medium; confirmed with `get_session` self)
- Did, at the orchestrator's request (`local_5aadd5fb-a1f4-432d-9370-36e57ef1860b`): committed its hand-off. Reasons: the orchestrator's context guard reached 92%, and its chat was found on `claude-opus-5-6` instead of `claude-opus-5-5` (see `handoffs/handoff-1.md`). `plan.md` holds the reviewed v1 draft and is **not for execution**; plan v2 is still to be written by the next orchestrator.
- Copied the raw planning records into `artifacts/plan-review/`: `review-v1-journal.jsonl` (4 reviewers, 88 findings, in the order codebase, testability, maths, safety) and `research-journal.jsonl` (5 research reports). Sources: the orchestrator's workflow journals `wf_a9310557-336` and `wf_efcf3c21-f36`. Scanned both for secrets (key, token and private-key patterns): none found.
- `plan.md` and `handoffs/handoff-1.md` committed exactly as the orchestrator wrote them. No code, tests or config touched; no `plan.md` task started.
- Next: wait for the next orchestrator's message (or a fresh executor start).

## 2026-12-23 — Orchestrator hand-off 2 (executor, session `local_0d7b3b2e-c4b0-4853-9a52-3324f3a528b1`, `claude-sonnet-5-6`, medium; confirmed with `get_session` self)
- Did: the orchestrator (`local_c9dfc17f-d2ad-4536-9e17-046d4c2aa144`) asked me to add a role-model row to the Decisions log, with a line saying the rule-file change awaited the owner's approval. Before editing, I found that the owner had since approved it ("yes, keep opus 5.6 and update the rule files", chat `local_5aadd5fb-a1f4-432d-9370-36e57ef1860b`), so I asked how to record it. My first message was not delivered; I sent it again.
- Answer: do not write the row or edit the rule files. The change is already on `main` as `431c59e` (rule files, `02-stage-protocol.md`, the `verification.md` template and the Decisions-log row); merge `main` into the stage branch instead. The orchestrator's earlier row request is withdrawn.
- Orchestrator hand-off 2 is `handoffs/handoff-2.md` (written by the orchestrator, committed unchanged). No code, tests or config touched; no `plan.md` task started.
- Next: merge `main`, re-run `uv run pytest -q` and `make check`, record, push.

## 2026-12-23 — Orchestrator hand-off 3 (executor, session `local_0d7b3b2e-c4b0-4853-9a52-3324f3a528b1`, `claude-sonnet-5-6`, medium)
- The orchestrator chat (part 3, `local_e5aa6ff0-ae47-475d-8e48-b8c65bf0f6eb`) was compacted at 380,730 tokens, so a new orchestrator takes over (Rule 7.7).
- `plan.md` now holds an **unfinished** draft of plan v2 (readings R1–R17 only); it is not for execution.
- The post-merge `uv run pytest -q` / `make check` run, started on `3168274`, was still going at that point. Only Markdown files under `Planning/` changed while it ran.
- Committed `plan.md` and `handoffs/handoff-3.md` exactly as the orchestrator wrote them, with this entry. No code, tests or config touched; no `plan.md` task started. Not pushed yet: the push follows the post-merge checks.

## 2026-12-23 — Post-merge checks on `3168274` (executor, session `local_0d7b3b2e-c4b0-4853-9a52-3324f3a528b1`, `claude-sonnet-5-6`, medium)
- Ran: `uv run pytest -q` → **9440 passed, 92 deselected in 957.94 s**, exit 0 (17:05:10 → 17:21:15 UTC). Output: `artifacts/merge-pytest-3168274.txt`.
- Ran: `make check` → exit 0: ruff all checks passed, 726 files already formatted, mypy no issues in 240 source files, 9437 passed in 663.56 s, then 3 timing tests passed (17:21:15 → 17:33:31 UTC). Output: `artifacts/merge-make-check-3168274.txt`.
- The run started on `3168274`. Only Markdown files under `Planning/` changed while it ran (hand-off 3 commit `0490f82`, then the orchestrator's `plan.md` edits).

## 2026-12-23 — Task 0b: records (executor, same session, orchestrator `local_154b734e-d720-4063-b6cd-9458de8fb785`)
- Saved the finding printer as `artifacts/plan-review/show_findings.py` (the hand-off 3 script, ids from `sys.argv`, journal path relative to the script; typed and documented so ruff passes). `safety:M10` prints.
- `plan.md` committed unchanged (the orchestrator's finished v2). `PROGRESS.md`: 12 Decisions-log rows and the Backlog rows from the plan; "Last updated" line. Two risk-model-bias items aimed at Stage 19 / 42 merged into one; the context-guard row went into the existing context-guard item instead of a duplicate.
- `verification.md`: the two `claude-sonnet-5-5` mentions changed to `claude-sonnet-5-6`. No code, tests or config touched; Task 1 not started.

## 2026-12-23 — Part P1 assigned (executor, session `local_0d7b3b2e-c4b0-4853-9a52-3324f3a528b1`, `claude-sonnet-5-6`, medium)
- The orchestrator (`local_154b734e-d720-4063-b6cd-9458de8fb785`) gave P1 (Tasks 1–6) to this executor instead of a fresh one, because it cannot start a session from its current turn.

## 2026-12-23 — Task 1: dependencies (executor, same session)
- Test added: `tests/unit/test_dependency_floors.py::test_cvxpy_and_solvers_are_runtime_dependencies`. Red: 1 failed (no `cvxpy>=` requirement), 4 passed. Green: 5 passed.
- Files: `pyproject.toml` (`clarabel>=0.11`, `cvxpy>=1.9`, `osqp>=1.0`, `scs>=3.2.4`, comment), `uv.lock`, the test.
- Resolved: cvxpy 1.10.0, clarabel 0.11.1, scs 3.4.0, osqp 1.1.3, highspy 1.16.1 (the probe had cvxpy 1.9.4 / scs 3.3.2; newer releases). numpy 2.5.4 and scipy 1.18.1 unchanged.
- `cvxpy.installed_solvers()` → CLARABEL, SCS, SCIPY, HIGHS, OSQP. `uv run mypy src/atlas` clean. The C6 mypy override waits for the first of the three modules.

## 2026-12-23 — Executor hand-off (executor, session `local_0d7b3b2e-c4b0-4853-9a52-3324f3a528b1`, `claude-sonnet-5-6`, medium)
- The context guard reported a compaction and 61% of the compaction point after Task 1. Stopped at the Task 1 boundary (Rule 7.7, 9.6) and wrote `handoffs/handoff-4.md`. CI run 51396121578 on `3778f71` was still in progress, so nothing was pushed (a push could cancel it).

## 2026-12-23 — Task 2: config (executor, Agent subagent of `local_154b734e-d720-4063-b6cd-9458de8fb785`, `claude-sonnet-5-6`, medium)
- Role note: the orchestrator ran this role through the `Agent` tool (Rule 9.2.5) because its turn was started by a session's message, on which the app does not start new sessions. P1 is split: Tasks 2–4 (this executor) and Tasks 5–6 (the next one).
- Tests added: `tests/unit/portfolio/test_optimizer_config.py` (61 cases: defaults, shipped = defaults, key set = `model_fields`, comments, every bound, ticker normalisation, the sector cross-check, file override, env override).
- Red: collection error, `cannot import name 'OptimizerConfig'`. Green: 61 passed; `tests/unit/core`, `tests/unit/portfolio` and the dependency floors 2192 passed (includes the three whole-config tests).
- Files: `src/atlas/core/config.py` (`limits.max_turnover`, `limits.min_position` and its check against both single-name caps; `OptimizerConfig`; `PortfolioConfig.optimizer`; `AtlasConfig._check_etf_sectors`), `config/limits.yaml`, `config/fund.yaml`, the test.
- Trade-off: `etf_sectors` keys are normalised before validation and two spellings of one ticker are refused (not silently collapsed). No model-age key (C8: BL's key is read).

## 2026-12-23 — Task 3: contract (executor, Agent subagent of `local_154b734e-d720-4063-b6cd-9458de8fb785`, `claude-sonnet-5-6`, medium)
- Tests added: `tests/unit/core/types/test_types_optimizer_report.py` (each validator from both sides with its message, bad fields, JSON round-trip, immutability, enum values, empty defaults) and one `Relaxation` and one `OptimizerReport` sample in `test_types_roundtrip.py`.
- Red: both modules failed to import `OptimizerReport`. Green: `tests/unit/core/types` 427 passed; `tests/unit/core`, `tests/unit/portfolio` and the dependency floors 2228 passed.
- Files: `src/atlas/core/types/portfolio.py` (`OptimizerStatus`, `PodStatus`, `Relaxation`, `OptimizerReport`), `src/atlas/core/types/__init__.py` (exports), the two test files.
- Choices the plan leaves open: the report's lists and maps default to empty (frozen); every scalar is required; the pod vols, vol budgets, risk aversions and dust gross are non-negative, as are fund `gross` and `turnover`. "Holds an unmodelled name" (R13) cannot be seen from the report alone, so the validator allows a missing vol or beta on any KEPT_BOOK.

## 2026-12-23 — Task 4: `vol_target.py` (executor, Agent subagent of `local_154b734e-d720-4063-b6cd-9458de8fb785`, `claude-sonnet-5-6`, medium)
- Tests added: `tests/unit/portfolio/test_vol_target.py` (38 cases: factor form rebuild, rank-deficient and zero F, indefinite F, the rounding tolerance from both sides, `ex_ante_vol`, benchmark betas, the regime's dates, budgets, effective target).
- Red: `ModuleNotFoundError: atlas.portfolio.vol_target`. Green: 38 passed; `tests/unit/core`, `tests/unit/portfolio` and the dependency floors 2266 passed; `mypy src/atlas`, `ruff check .`, `ruff format --check .` clean.
- Files: `src/atlas/portfolio/vol_target.py`, the test, `pyproject.toml` (mypy override).
- mypy override (deferred from Task 1): it lists `atlas.portfolio.vol_target` only. Listing `constraints` and `optimizer` too made mypy report `unused section(s)`, so **Task 5 adds `atlas.portfolio.constraints` and Task 6 `atlas.portfolio.optimizer`** to the override's `module` list in `pyproject.toml`.
- Choices the plan leaves open: a pod with a vol but no vol budget, and a negative or non-finite vol, budget or fund target, raise `ValueError`. The package API (`atlas.portfolio.__init__`) is left to Task 14.

## 2026-12-23 — CI and push after Task 4 (executor, Agent subagent of `local_154b734e-d720-4063-b6cd-9458de8fb785`, `claude-sonnet-5-6`, medium)
- CI run 51396121578 on `3778f716f6daebe9ab7478b604d947a27574b545` (plan v2, decisions): **success**, finished 18:01:35 UTC (`make check` 21 min, `make test-integration` 4 min). It was still running when Task 4 was committed, so the push waited for it.
- Next: push the branch (`5fbf220`, `243f3dd`, Tasks 2–4 as `cdcfa2e`, `7003352`, `334c8c5`, and this record). Its CI result is not waited for here: the next executor checks it on the pushed SHA.

## 2026-12-23 — Task 5: `opt_world.py` and the constraints core (executor, workflow subagent of `local_154b734e-d720-4063-b6cd-9458de8fb785`, `claude-sonnet-5-6`, medium)
- How the roles run: from Task 5 on, the orchestrator runs executors as workflow subagents, with read-only reviewers after each step.
- Tests added: `tests/unit/portfolio/test_constraints.py` (97 cases: oracle independence, the synthetic world, the builder, the margin, the cvxpy families, `check_constraints` against the oracle on 200 seeded books and every family, relaxed limits, the active set at 0 / 5e-6 / 1e-4 of each limit).
- Red: collection error, `No module named 'atlas.portfolio.constraints'`. Green: 97 passed on the first run of the implementation (so no assertion was seen failing on logic). `tests/unit/core`, `tests/unit/portfolio` and the dependency floors: 2363 passed; `mypy src/atlas`, `ruff check .`, `ruff format --check .` clean. The `nanobind: leaked` lines at exit are DuckDB's and also appear without the new test file.
- Files: `src/atlas/portfolio/constraints.py`, `tests/unit/portfolio/opt_world.py`, `tests/unit/portfolio/test_constraints.py`, `pyproject.toml` (mypy override).
- Not done: `view_pod`, `weight_pod`, `held_pod` in `opt_world.py`. They build `PodInput`, which is in `optimizer.py` and does not exist yet (Task 6/8 writes them with it). `world500` is the thin first version (model, market inputs, sectors).
- cvxpy side: `box`, `single_long`, `single_short`, `adv`, `gross`, `net_min`, `net_max`, `vol`. A set with beta, sector, style or turnover raises `NotImplementedError` unless the family is dropped.
- Choices the plan leaves open:
  - `shortability` is the breach name as in R10's table, with the symbol in `detail` (one breach per name).
  - A weight outside a mandate side, shrink-only or netting box is reported as `box:<sym>` (R10 names no family for these); an unusable ADV's shrink-only bound as `adv:<sym>`.
  - A non-zero `w0` outside `symbols` raises: otherwise turnover would be under-counted.
  - `active_constraints` is `|value - limit| <= _BIND_TOL`, absolute for vol too; per-name limits only for a held name.
  - `ConstraintSet` has fields beyond R15's sketch: `model` (for `factor_exposures`), `box_lower`, `box_upper`, `not_shortable`, `adv_unusable` (so the check can name the bound broken).

## 2026-12-23 — Task 5b: review fixes (executor, session `local_8107eee4-e692-4f19-9c33-6816b87761fb`, `claude-sonnet-5-6`, medium; confirmed with `get_session` self; orchestrator `local_fe2535e4-9ed2-44e9-884b-d352efb4bbc7`)
- Who did what: the first executor was an `Agent` subagent; it was stopped at the account's usage limit before committing and left the edits uncommitted in this worktree. This chat read the whole diff against Task 5b and the findings T4-1, T4-3, TS-1–TS-11, T5-1–T5-3, re-ran the proofs, fixed one E501 and `ruff format`, and wrote the records.
- Code (test-first): `factor_form` and `benchmark_betas` refuse duplicated symbols (T4-1); `_check_relaxed` refuses a value that is not finite or is below the true limit, from both `check_constraints` and `cvxpy_constraints` (T5-1).
- Red: reproduced here by running the new tests against the `c56a87e` source (`artifacts/task-5b/red-new-tests-on-c56a87e-source.txt`): 12 failed, 204 passed. 10 are `DID NOT RAISE ValueError`; the 2 `-inf` cases fail because the old code raised another `ValueError` (from `Breach`). The first executor had reported 12 failed / 138 passed, then green at 150 and, with the test-only items, 216.
- Green: the two test files 216 passed (fault-injection baseline); `tests/unit/core`, `tests/unit/portfolio` and the dependency floors 2444 passed, exit 0; `mypy src/atlas` (242 files), `ruff check .`, `ruff format --check .` (733 files) exit 0.
- Files: `src/atlas/portfolio/constraints.py`, `vol_target.py`, `tests/unit/portfolio/opt_world.py`, `test_constraints.py`, `test_vol_target.py`, `Planning/PROGRESS.md` (Backlog T4-2), `artifacts/task-5b/`.
- Trade-offs: `tight_world`'s `max_gross` went from 1.0 to 0.6 so the random books can breach `gross` (a tighter limit in a test world; no assertion was loosened). The random-book test now also requires 40 distinct non-zero clean books, 5 breaching books per family and books just past a single limit.
- Orchestrator's answers to the Task 5 executor: (1) the pod builders (`view_pod`, `weight_pod`, `held_pod`) wait for Task 8; (2) the breach names `shortability`, `box:<sym>`, `adv:<sym>` stand; (3) Task 7 adds `soft_expressions`, reused by Task 10's phase-1 problems; (4) hand-off 5 is committed (`c56a87e`).
- **Owed by Task 7:** fault 51 ("dropping any soft family drops `single_short`") is alive: no soft family is built yet, so no test can drop one. Task 7 must add a test that drops `turnover` and `style:*` and finds every other family still there.
- Proof: faults injected one at a time in a scratch copy under `$TMPDIR` (never in the tree); re-run here from the final files, with one fault added (T5-1e, `<` → `<=`, so that the equal-value test is seen to fail). 105 faults, 104 caught, 1 alive (51). All 26 new test functions fail under at least one fault. Full output: `artifacts/task-5b/fault-injection.txt`.

| Fault | Caught by (first two tests) |
|---|---|
| 01 adv cap not divided by NAV | `a_cap_smaller_than_the_margin_stays_at_zero`, `a_limit_is_active_within_the_binding_tolerance` (+7) |
| 02 adv uses order cap max_order_adv_frac | `a_limit_is_active_within_the_binding_tolerance`, `a_solved_problem_binds_the_families_built` (+6) |
| 03 adv days*frac hard-coded 0.30 | `the_adv_rule_the_benchmark_and_the_sessions_come_from_the_config` |
| 04 adv zero counted usable | `an_unusable_adv_only_allows_the_position_to_shrink` |
| 05 mandate.max_weight replaces the fund long cap (no min) | `a_wider_mandate_cap_does_not_raise_the_fund_cap` |
| 06 mandate.max_weight replaces the fund short cap (no min) | `a_wider_mandate_cap_does_not_raise_the_fund_cap` |
| 07 NaN shortable flag counts as shortable | `a_nan_shortable_flag_means_not_shortable` |
| 08 unlisted shortable default True | `an_unlisted_or_unshortable_name_cannot_be_short`, `check_agrees_with_the_oracle_on_random_books` |
| 09 shrink-only short may not be held (lower 0) | `a_shrink_only_name_may_only_move_toward_zero_and_keeps_its_side` |
| 10 shrink-only ignores lower side | `a_shrink_only_name_may_only_move_toward_zero_and_keeps_its_side` |
| 11 shrink-only overrides mandate side (lower) | `a_shrink_only_name_may_only_move_toward_zero_and_keeps_its_side` |
| 12 shrink-only overrides mandate side (upper) | `a_shrink_only_name_may_only_move_toward_zero_and_keeps_its_side` |
| 13 unusable ADV overrides shortability | `an_unusable_adv_does_not_widen_the_other_bounds` |
| 14 unusable ADV overrides box upper | `an_unusable_adv_does_not_widen_the_other_bounds` |
| 15 shortability overrides the box lower | `shortability_does_not_lower_a_positive_box_floor` |
| 16 box replaces sides/shrink-only upper | `check_reports_the_exact_boxes`, `the_netting_box_and_shrink_only_names_are_intersected` |
| 17 box replaces sides/shrink-only lower | `a_shrink_only_name_may_only_move_toward_zero_and_keeps_its_side` |
| 18 benchmark hard-coded SPY | `the_adv_rule_the_benchmark_and_the_sessions_come_from_the_config` |
| 19 periods hard-coded 252 | `the_adv_rule_the_benchmark_and_the_sessions_come_from_the_config` |
| 20 style_x wrong columns | `style_x_holds_the_models_style_columns` |
| 21 short_allowed ignored | `a_pod_level_set_has_only_the_name_bounds_gross_and_vol`, `a_shrink_only_name_may_only_move_toward_zero_and_keeps_its_side` (+1) |
| 22 vol_cap dropped from the set at pod level | `a_family_that_is_not_set_needs_no_drop`, `a_pod_level_set_has_only_the_name_bounds_gross_and_vol` (+2) |
| 23 offset dropped | `check_agrees_with_the_oracle_on_random_books`, `the_fund_set_holds_every_limit` |
| 24 etf sector lost | `check_agrees_with_the_oracle_on_random_books`, `symbols_are_sorted_and_etfs_map_to_sectors` |
| 25 single_short uses long cap | `a_limit_is_active_within_the_binding_tolerance`, `a_solved_problem_binds_the_families_built` (+5) |
| 26 beta column market factor instead of SPY | `a_limit_is_active_within_the_binding_tolerance`, `a_name_with_a_negative_beta_counts_with_its_sign` (+4) |
| 27 net band for shrink from s: shrink uses 0 for adv | `a_shrink_only_name_may_only_move_toward_zero_and_keeps_its_side`, `an_unusable_adv_does_not_widen_the_other_bounds` (+1) |
| 30 negative upper cap clamped to 0 | `the_margin_moves_a_band_inward_and_never_across_zero` |
| 31 negative upper cap moved outward | `the_margin_moves_a_band_inward_and_never_across_zero` |
| 32 positive floor clamped to 0 | `a_solved_problem_binds_the_families_built`, `the_margin_moves_a_band_inward_and_never_across_zero` |
| 33 band < instead of <= | `the_margin_moves_a_band_inward_and_never_across_zero` |
| 34 margin on exact boxes | `exact_boxes_sides_and_shortability_never_move` |
| 35 no margin on vol | `the_margin_on_caps` |
| 36 no margin on adv | `a_cap_smaller_than_the_margin_stays_at_zero`, `the_margin_on_caps` |
| 37 no clamp on single_long | `a_single_name_cap_smaller_than_the_margin_stays_at_zero` |
| 38 no margin on gross | `the_margin_on_caps` |
| 40 adv short side missing | `a_solved_problem_binds_the_families_built` |
| 41 adv long side missing | `a_solved_problem_binds_the_families_built` |
| 42 vol L1 norm | `a_solved_problem_binds_the_families_built` |
| 43 vol g transposed | `a_solved_problem_binds_the_families_built` |
| 44 vol no specific | `a_solved_problem_binds_the_families_built` |
| 45 vol no factor | `a_solved_problem_binds_the_families_built` |
| 46 gross is \|sum w\| | `a_solved_problem_binds_the_families_built` |
| 47 gross is sum w | `a_solved_problem_binds_the_families_built` |
| 48 single_short constraint wrong way (upper) | `a_solved_problem_binds_the_families_built` |
| 49 drop=net_min also drops net_max | `dropping_a_family_removes_only_that_family` |
| 50 drop ignored for built families | `dropping_a_family_removes_only_that_family` |
| 51 dropping any soft family drops single_short | **alive** |
| 52 box high side dropped | `exact_boxes_sides_and_shortability_never_move` |
| 53 box low side dropped | `exact_boxes_sides_and_shortability_never_move` |
| 54 gross: 2x | `a_solved_problem_binds_the_families_built` |
| 60 floor tolerance missing | `the_check_tolerance_is_the_same_on_every_family` |
| 61 exact low tolerance missing | `the_check_tolerance_on_the_exact_bounds` |
| 62 exact high tolerance missing | `the_check_tolerance_on_the_exact_bounds` |
| 63 exact bounds checked at 1e-4 | `check_agrees_with_the_oracle_on_random_books`, `the_check_tolerance_on_the_exact_bounds` |
| 64 floors checked at 1e-4 | `check_agrees_with_the_oracle_on_random_books`, `the_check_tolerance_is_the_same_on_every_family` |
| 65 sector signed (short side not checked) | `check_agrees_with_the_oracle_on_random_books` |
| 66 style signed | `check_agrees_with_the_oracle_on_random_books`, `check_honours_relaxed_soft_limits` |
| 67 unclassified capped | `check_agrees_with_the_oracle_on_random_books` |
| 68 adv only long side checked | `check_agrees_with_the_oracle_on_random_books` |
| 69 turnover without offset | `check_agrees_with_the_oracle_on_random_books` |
| 70 turnover halved (one way) | `a_limit_is_active_within_the_binding_tolerance`, `check_agrees_with_the_oracle_on_random_books` (+2) |
| 71 pod-level gross never checked | `the_pod_level_active_set`, `the_pod_level_check_reports_every_pod_limit` |
| 72 pod-level vol never checked | `the_pod_level_active_set`, `the_pod_level_check_reports_every_pod_limit` |
| 73 pod-level name caps never checked | `the_pod_level_active_set`, `the_pod_level_check_reports_every_pod_limit` |
| 74 pod-level exact boxes never checked | `the_pod_level_check_reports_every_pod_limit` |
| 75 mandate side breach not reported (shortability only) | `the_pod_level_check_reports_every_pod_limit` |
| 76 relaxed ignored for style | `check_honours_relaxed_soft_limits` |
| 77 relaxed ignored for turnover | `check_honours_relaxed_soft_limits` |
| 78 weight outside silently ignored in active/check | `check_refuses_what_it_cannot_judge` |
| 79 duplicates in weights allowed | `duplicated_symbols_in_weights_and_in_the_book_are_refused` |
| 80 vol check daily | `a_limit_is_active_within_the_binding_tolerance`, `check_agrees_with_the_oracle_on_random_books` (+4) |
| 81 beta uses gross weights | `a_name_with_a_negative_beta_counts_with_its_sign` |
| 90 active lists boxes for held names | `a_held_name_on_its_box_is_not_active` |
| 91 active lists zero positions | `a_zero_position_binds_no_name_limit` |
| 92 active also lists breached limits | `the_binding_tolerance_is_1e_5_and_a_breach_is_not_active` |
| 93 bind tol 5e-5 | `the_binding_tolerance_is_1e_5_and_a_breach_is_not_active` |
| 94 bind tol 6e-6 | `the_binding_tolerance_is_1e_5_and_a_breach_is_not_active` |
| 95 active lists unusable adv held name | `check_agrees_with_the_oracle_on_random_books`, `the_check_tolerance_on_the_exact_bounds` |
| A0 duplicates in w0 allowed | `duplicated_symbols_in_weights_and_in_the_book_are_refused` |
| A1 vol_cap negative allowed | `a_negative_vol_cap_is_refused` |
| A2 inf nav allowed | `a_bad_nav_raises` |
| X1 floors checked at 1e-3 | `check_agrees_with_the_oracle_on_random_books`, `the_check_tolerance_is_the_same_on_every_family` |
| X2 floors checked at 5e-3 | `check_agrees_with_the_oracle_on_random_books`, `the_check_tolerance_is_the_same_on_every_family` |
| X3 caps at 1e-5 except net_max | `check_agrees_with_the_oracle_on_random_books`, `the_check_tolerance_is_the_same_on_every_family` |
| X4 caps at 1e-4 except net_max | `check_agrees_with_the_oracle_on_random_books`, `the_check_tolerance_is_the_same_on_every_family` |
| X5 vol checked at +1% | `a_limit_is_active_within_the_binding_tolerance`, `check_agrees_with_the_oracle_on_random_books` (+4) |
| X6 exact bounds at 1e-5 | `check_agrees_with_the_oracle_on_random_books`, `the_check_tolerance_on_the_exact_bounds` |
| X7 pod check returns () | `the_pod_level_check_reports_every_pod_limit` |
| X8 pod active returns () | `the_pod_level_active_set` |
| X9 beta_max never checked | `a_limit_is_active_within_the_binding_tolerance`, `a_name_with_a_negative_beta_counts_with_its_sign` (+2) |
| T5-1a non-finite relaxed accepted | `a_relaxed_value_must_be_finite_and_not_below_the_true_limit` |
| T5-1b relaxed below limit accepted | `a_relaxed_value_must_be_finite_and_not_below_the_true_limit` |
| T5-1c cvxpy skips the relaxed check | `a_relaxed_value_must_be_finite_and_not_below_the_true_limit`, `an_unknown_family_to_drop_or_relax_raises` (+1) |
| T5-1d check skips the relaxed check | `a_relaxed_value_must_be_finite_and_not_below_the_true_limit`, `check_refuses_what_it_cannot_judge` (+1) |
| T5-3g vol may be relaxed | `no_hard_limit_can_be_relaxed` |
| T4-1a factor_form takes duplicates | `duplicated_symbols_are_refused` |
| T4-1b benchmark_betas takes duplicates | `duplicated_symbols_are_refused` |
| T4-3a specific vol hard-coded 252 | `the_adv_rule_the_benchmark_and_the_sessions_come_from_the_config`, `the_factor_form_uses_its_periods` |
| T4-3b factor cov hard-coded 252 | `the_adv_rule_the_benchmark_and_the_sessions_come_from_the_config`, `the_factor_form_uses_its_periods` |
| T4-3c budget tolerance 5e-7 | `bad_budgets_are_refused` |
| TS-7a oracle: NaN is shortable | `a_nan_shortable_flag_means_not_shortable` |
| TS-7b market() turns NaN into True | `a_nan_shortable_flag_means_not_shortable` |
| TS-8 oracle accepts NaN weights | `the_oracle_refuses_a_non_finite_weight` |
| T5-1e relaxed equal to limit refused | `a_relaxed_value_equal_to_the_true_limit_is_accepted` |

## 2026-12-23 — CI failure on `c225900`: `etf_sectors` (executor, session `local_8107eee4-e692-4f19-9c33-6816b87761fb`, `claude-sonnet-5-6`, medium)
- Failure: CI run 51401576019, `make test-integration`: 46 passed, 15 skipped, 7 errors, all in `tests/integration/test_phase2_run.py` (`portfolio.optimizer.etf_sectors.XLB: unknown sector 'Materials'`). The same locally on `73567f5`. Logs: `artifacts/integration/`. The CI log needs admin rights, so it was read with `gh run view --log-failed` in the Terminal panel.
- Root cause (Task 2): the fixture narrows `factor_model.sectors` to 3. `_default_layer` put all 11 default ETFs in the data and mappings merge key by key, so no config (not even `etf_sectors: {}`) could remove one, and the unknown-sector validator then refused the load.
- Why it got through: Tasks 2–4 ran unit tests only, so the integration suite never ran before the push. **From now on every step that touches `src/atlas/core` or `config/` runs `make test-integration` before its commit is pushed.**
- Question to the orchestrator: A (`fund.yaml`'s map replaces the default) or B (remap the fixture's ETFs, no code change)? Answer: **A**, with its test list, docs, fixture `{}`, this record and the `plan.md` R14 amendment (committed unchanged).
- Second defect, found by the required env test and fixed in scope: `ATLAS__..__ETF_SECTORS__XLK` (env or `.env`) arrives as `xlk`, merged beside `XLK` and failed with "lists XLK twice", with the shipped config too. `_env_layers` now upper-cases the tickers of that one map (`_upper_etf_tickers`).
- Tests (`test_optimizer_config.py`): partial map, `{}`, no key, three `null` forms, profile merge, env and `.env` overrides, narrowed sectors inside and outside. Red: 6 failed before the loader change (the `null` cases already passed); the 3 env tests fail with `_upper_etf_tickers` disabled in a scratch copy. Green: `tests/unit/core`, `tests/unit/portfolio`, dependency floors 2459 passed; `mypy src/atlas`, `ruff check .`, `ruff format --check .` exit 0; `make test-integration` 53 passed, 15 skipped, exit 0 (`artifacts/integration/local-after-fix.txt`).
- Files: `src/atlas/core/config.py`, `config/fund.yaml` (comment), the two test files, `plan.md`, `PROGRESS.md` (Decisions log).
- Not run here: `make check` and the full suite (they run on the merged result), CI (nothing pushed yet).

## 2026-12-23 — Merge of `main` (`43f0351`, Rule 9.8) into the branch: `ca39a0a`, post-merge checks (records: executor, `claude-sonnet-5-6`, medium)
- Who ran what: the merge and the three checks, an `Agent` executor of orchestrator session `local_fe2535e4-9ed2-44e9-884b-d352efb4bbc7`, which died of an API connection error at about 02:02 UTC before recording them (the check processes ran to the end). The parent comparison of `PROGRESS.md`, the orchestrator (`local_4c48c9b7-166e-480e-9977-3d1dd8cd9ea4`). These records and the commit, this executor, started by that orchestrator with the `Agent` tool because the turn was not started by the owner (Rule 9.2.5).
- `uv run pytest -q`: 9769 passed, 92 deselected, 737.67 s, exit 0 (finished 2026-12-24 00:29:06 UTC). `artifacts/merge-pytest-ca39a0a.txt`.
- `make check`: ruff check clean, 733 files formatted, mypy clean in 242 files, 9766 + 3 timing tests passed, exit 0 (finished 02:05:33 UTC). It took 96 minutes instead of about 12; cause unknown (the machine may have slept). The two `xcrun_db` "Operation not permitted" lines at the top are the sandbox refusing a cache file to `make`. `artifacts/merge-make-check-ca39a0a.txt`.
- `make test-integration`: 53 passed, 15 skipped, exit 0 (finished 02:07:54 UTC): 14 skips because `ATLAS__DATA__LAKE_PATH` does not point at a populated lake, 1 because `ATLAS_RISK_MODEL_FULL` is not set. `artifacts/merge-integration-ca39a0a.txt`.
- `PROGRESS.md` in the merge against both parents (orchestrator): 23 lines added on the stage branch and 3 on `main`, none missing, no conflict markers.

## 2026-12-23 — Task 6: `restrict`, the solver chain, `solve_mvo` (executor, `Agent` subagent of `local_4c48c9b7-166e-480e-9977-3d1dd8cd9ea4`, `claude-sonnet-5-6`, medium)
**`restrict`** (`dd2e97d`). Red: `ImportError: cannot import name 'restrict'`. Green: `test_constraints.py` 189 passed (two tests first failed on my own message pattern, "exclude 0" for "excludes 0").

**`optimizer.py`** (`_run_solver`, `_solve_chain`, `_clean`, `MVOSolution`, `solve_mvo`).
- Order, honestly: I drafted the module before the tests. I then moved it out of the tree, wrote the tests, saw them fail (`ImportError: cannot import name 'optimizer'`) and put it back. That red run only shows the module was missing; the fault injections below are what show the tests have teeth.
- First green run: 73 passed, 3 failed. (b) and (g): see the question below. (e') hedge test: my own fixture (first a `DataError`, the two names had no sector row and were not listed as ETFs; then a 10% cap at which the single-name cap bound, now 4%).
- Question to the orchestrator: is "to 1e-6" in (b) and (g) absolute or relative? Measured at Clarabel 1e-10, status `optimal`: (b) `max|Δw|` 1.8e-7 absolute, 1.1e-6 relative to `max|w|`, 2.9e-5 elementwise; (g) 3.4e-7, 4e-6, 1.1e-4; λ in (b) exact to 5e-12. (At 1e-11 both pass relative to `max|w|`: 2.7e-7, 3.8e-7.) Answer: **absolute**, with objective and σ(w) = σ′ within 1e-9 in both and λ halving within 1e-5 in (g); Clarabel stays at 1e-10 (decision 13; `plan.md` committed unchanged; Decisions-log row). All the added checks hold as given.
- Green: `test_optimizer.py` 84 passed; `tests/unit/portfolio`, `tests/unit/core`, dependency floors 2558 passed, exit 0; `mypy src/atlas` (243 files), `ruff check .`, `ruff format --check .` exit 0.
- Clarabel: 31 real solves in the test file as it stood before the last 8 tests; one was not `optimal`: `infeasible` in `test_h_a_true_infeasibility_is_returned_as_such`, which is the expected answer. No `optimal_inaccurate`.
- Settings received (asserted by test): Clarabel `tol_gap_abs = tol_gap_rel = tol_feas = 1e-10`, `max_threads = 1`, no time limit; SCS `eps_abs = eps_rel = 1e-9`, `max_iters = 100000`, no `eps`; OSQP `eps_abs = eps_rel = 1e-8`, `max_iter = 200000`, `polishing = 1`, `adaptive_rho = 1` (by iterations), interval 50.
- Readings and trade-offs:
  - The chain logs `optimizer.solver_failed` with `solver`, `status`, `breaches` and `problem="mvo"`. R5 also names level and pod, which `solve_mvo` does not know: Task 8 binds them as structlog context. The key must not be `level` (structlog's `add_log_level` overwrites it).
  - `attempts` holds `solver:status` for every try, the successful one too; a post-check failure reads `post_check_failed`, a non-finite answer `non_finite`, OSQP at its solve limit `bisection_limit`.
  - The "λ = 0 when the cap is slack" rule applies to the dual's λ only: OSQP's λ is the penalty it really solved, although its σ may sit up to 0.5% below the cap.
  - (c) "same objective" is read as the penalised objective `μᵀw − λ_eff·σ²` of both books.
  - The clean-up snaps to 0 and to the reference only, as R4.4 says; other exact-box values are not snapped (every box the builder or level 2 makes ends at 0 or at the reference).
  - (j) turnover part: `test_constraints.py::test_a_pinned_held_name_uses_up_turnover`; a fund-level `solve_mvo` raises `NotImplementedError` until Task 7.
- Faults, each injected in a copy under `$TMPDIR` (fault → a test that failed):

| Fault | Test |
|---|---|
| accepts `optimal_inaccurate` | `h_a_failed_solver_is_logged_and_the_next_one_is_tried` |
| no finite check | `h_a_solution_that_is_not_finite` |
| no post-check | `a_book_that_fails_both_ways_is_refused`, `h_a_failed_solver` |
| `infeasible` always final / never final | `h_a_known_point_must_meet` / also `h_a_true_infeasibility` |
| known point judged at 1e-5; only zero is a known point | `h_a_known_point_must_meet` |
| failures not logged; failed tries not recorded; stops at first failure | `h_a_failed_solver` |
| `SolverError` not caught | `h_a_solver_error_raised_by_cvxpy` |
| order reversed | `a_solved_book_is_cleaned` and 17 more |
| Clarabel threads, gap 1e-8; SCS 1e-6; OSQP interval 0 | the three `receives_its_settings` tests |
| no clip; zero or reference snap ignores the box | `the_box_is_clipped_to_and_a_snap_never_leaves_it` |
| no zero snap; no reference snap | `j_the_book_and_the_exact_bounds` |
| snap tolerance 1e-6 or 1e-8 | `noise_is_snapped_to_zero_and_to_the_reference` |
| no clipped fallback | `the_clipped_book_is_used` |
| post-check run on an empty book | `h_a_failed_solver` |
| λ = dual/cap; dual not read; conic λ always zeroed; binding tolerance dropped | `b_the_cap_form` |
| λ over the unmargined cap | `b_the_vol_cap_is_a_scalar_cone` |
| no slack-cap zero rule | `d_no_alpha_and_no_book` |
| zero rule applied to OSQP | `i_osqp_alone` |
| negative dual not floored | `h_a_negative_dual` (added after it survived) |
| OSQP: no lower vol bound / no downward bracket / no λ=0 try | `i_osqp_alone`, `i_osqp_brackets` |
| OSQP bisects to the true cap | `i_osqp_stops_inside_the_cap` (added after it survived) |
| OSQP one solve over the limit | `i_osqp_reaching_its_solve_limit` |
| costs ignored; borrow on longs | `e_an_alpha_below_its_cost`; `f_borrow_does_not_change` |
| tie-break ignored | `d_the_tie_break_weighs` (added after it survived: (d') splits equally without it, by symmetry) |
| zero-box names stay variables; empty book not checked | `j_a_name_whose_box_is_zero`; `j_every_name_pinned_is_infeasible` |
| zero vol cap or negative cost accepted | `l_a_bad_input` |

  - **One fault survives, equivalent:** removing `polishing: True` changes nothing, because cvxpy sets it on every new OSQP setup and the bisection's re-solves always change `P`. The key stays, so the setting does not rest on cvxpy's default.
- Files: `src/atlas/portfolio/optimizer.py` (new), `src/atlas/portfolio/constraints.py`, `tests/unit/portfolio/test_optimizer.py` (new), `tests/unit/portfolio/test_constraints.py`, `pyproject.toml` (mypy override), `plan.md` (decision 13, the orchestrator's), `PROGRESS.md`.
- After the push of `ed52e5a`: one more test (OSQP failing in the middle of the bisection, the only uncovered line). `optimizer.py` line 100%, `constraints.py` 99% with four partial branches (Task 16). Clarabel re-counted on the 84-test file: 33 real solves, the same single expected `infeasible`.
- Pushed, level with `origin`. CI: `3dd3127` (the merge records), run 51488859074, `cancelled` (superseded by the next push); `ed52e5a`, run 51490798870, `cancelled` (superseded); `a3e26098ff0ce0c9d4d706e8073c2830b64066ec`, run 51490956010, **success** (it contains both). This line is a records-only commit on top.
- 2026-12-24, orchestrator `local_4c48c9b7-166e-480e-9977-3d1dd8cd9ea4` wrote `handoffs/handoff-8.md` and the Task 8 log-fields item in `plan.md`, where it decides "λ from OSQP" (accepted) and "log fields" (Task 8); committed unchanged by the Task 6 executor.
- 2026-12-24, part 7 — Task 6 review records (orchestrator `local_c1016652-60ab-415f-b8d8-774c35345999`; executor: an `Agent` subagent, `claude-sonnet-5-6` at medium, because the turn was not typed by the owner, Rule 9.2.5). The review ran as workflow `wf_188fa266-391`: four agents, none missing; results in `artifacts/step-reviews/task-6/` (four reports, `journal.jsonl`, and the test file `plan.md` calls `test_extra.py`, stored as `test_extra.py.txt` so that ruff, mypy and pytest leave it alone). Every finding is decided in `plan.md` Task 6d. No code, test or config changed. CI on `0d7a4f3` passed (run 51497284422). The chat was compacted at 210,525 tokens, so part 7 ends with `handoffs/handoff-9.md` (Rule 7.7).

## 2026-12-24 — Task 6d item 1: OSQP probe and slack stop (executor, session `local_550e2d2b-8549-451a-ba6c-3a79843ab600`, `claude-sonnet-5-6`, medium)
- Review: workflow `wf_188fa266-391`, results in `artifacts/step-reviews/task-6/`.
- **Code** (`8275849`): the probe at λ = 0 has its own bound `_OSQP_PROBE_MAX_ITER = 20_000`; after `user_limit` or `optimal_inaccurate` the bracket starts at λ = 1; after such a probe only, a book below the floor with `λ·(cap_used² − σ²) ≤ _SLACK_GAP = 2e-5` is accepted with `λ_eff = 0`. `_run_solver` takes an optional `max_iter` (the signature of R5 is otherwise unchanged; the test fakes forward it).
- **Red:** 7 failed, 4 passed (`user_limit` at λ = 0; no probe bound). **Green:** `test_optimizer.py` 98 passed; `tests/unit/portfolio` 1408 passed; mypy (243 files), `ruff check`, `ruff format --check` clean.
- **Question 1** (to orchestrator `local_d8b3cace-9130-48d7-8992-4b08854ae409`): the planned stop still ends in `user_limit` on some gross-binding, vol-slack cases (I first wrote "about 5 of 53"; the count is 5 of 57). Keep the rule with a passing fixture, or change it? **Answer:** change the step only: after a failed probe, with no λ above the cap yet, next λ = `max(high/2, 0.99·_SLACK_GAP/(cap_used² − σ²))`; `_SLACK_GAP` stays; what still fails is accepted as fail-safe and recorded. Red test (λ 0.001953 below the floor of about 0.0028), then green.
- **Counts**, 57 vol-slack cases (60 and 120 names; `artifacts/task-6d/slack-sweep.py.txt`): 5 failed before the step change, **4 after** (`sweep-before.txt`, `sweep-after.txt`, each failure with its last solved λ, bound and status). The plan's "30 of 30" was measured on the reviewer's cases; it is not the general result.
- **The limit, in plain words:** for some large pods whose gross cap binds while the vol cap is slack, OSQP, the third solver, cannot reach a small enough λ to prove its book good enough, and returns no book. The chain then reports a solver failure (fail-safe); Clarabel and SCS come first. Every solved case was within 1.1e-8 of Clarabel's objective in the sweep made before the step change. The rate depends on the data: on the fixtures of the large-pod tests (cap 10%, large alphas, seeds 1–6) 3 of 6 failed at 60 names and 3 of 6 at 120.
- **One regression from the step change:** n = 120, data (model seed 11, mu rng 12, scale 0.04), cap 10%: solved before, now `user_limit` at λ = 0.00355, where halving to 0.00195 got through.
- **Fixtures:** the slack tests use the first seed OSQP solves (60 names: 2; 120: 1); `test_i_osqp_returns_no_book_...` keeps seed 1 at 60 names, which fails.
- **A second variant**, asked for in `handoffs/handoff-10.md` (not sent to me as a message): the certificate `2λσ(cap_used − σ) ≤ _SLACK_GAP` with its own step, measured in a copy under `$TMPDIR` (`sweep-variant-b.txt`): 4 failures of 57 too. Against the planned rule it recovers 3 and loses 2; the step chosen (A) recovers 2 and loses 1. Net tie, so A is kept; the orchestrator may overrule.
- **Trade-off (Rule 8.5):** the third solver may return a book up to 0.2 bp of NAV a year below the optimum instead of no book.
- Fault injection for item 1: **not done yet**.
- A `[context-guard]` message (about 323,000 tokens, 60%) came here; hand-off in `handoffs/handoff-11.md`.

## 2026-12-24 — Task 6d item 1: the orchestrator's final decision (same executor)
- **The first answer to question 1 was corrected** by the orchestrator: in the traced case halving already gives 0.0039, above the certified step of 0.00325. New answer: measure A (the step only) and B (certificate `2λσ(cap_used − σ)` with its own step); keep the one that recovers more, A on a tie, else the planned rule; no solved case may become unsolved.
- Measured on the 57 cases against the planned rule (5 failures): A recovers 2 and makes 1 solved case unsolved (4 failures); B recovers 3 and makes 2 solved cases unsolved (4 failures). Both break the last condition, so **neither is kept: the planned rule stands** (a). The certified λ step of `8275849` and its test are removed. The "regression" and "Fixtures"/"Trade-off" notes above otherwise hold; the planned rule has no regression.
- **Counts now:** 5 failures of 57, all fail-safe (`sweep-before.txt` is the current behaviour; `sweep-after.txt` is A, `sweep-variant-b.txt` is B). The fixture rule and the fail-safe test are unchanged.

## 2026-12-24 — Task 6d items 2–7, the review's cases and the fault proof (executor, part 9, session `local_4ba31b37-8d44-476e-995c-93055964986c`, `claude-sonnet-5-6`, medium)
Start: tree clean at `64e1b5e`; `tests/unit/portfolio` 1407 passed. Every commit below ran `tests/unit/portfolio`, `mypy src/atlas`, `ruff check .`, `ruff format --check .` first, all green.

| Item | Commit | Red → green |
|---|---|---|
| 2 `no_dual` | `830e6ab` | 3 new tests failed (`'CLARABEL' == 'SCS'`); then 1411 passed. One existing fake (`test_a_solved_book_is_cleaned`) returned `optimal` without solving, so it had no dual: it now runs the solve first; its assertions are unchanged |
| 3 exceptions by name | `829f239` | `ValueError`, `ArithmeticError`, `ZeroDivisionError`, `OSQPException` failed; `DCPError` and `TypeError` tests passed before and after; 1418 passed. `osqp` added to mypy `ignore_missing_imports` |
| 4 `error`, `breach_detail` | `504ed43` | 4 failed (`KeyError: 'error'`); 1422 passed |
| 5 empty solver list | `c2ea2bf` | 1 failed; 1423 passed |
| 6 no −0.0 | `d2e1af0` | 1 failed (`signbit`); 1424 passed |
| 7 docstrings (also: `max_iter` is OSQP only) | `019f94c` | 1424 passed |
| Review cases T1–T9, T11, T12, T5 (`oracle_for` sees the pod's sides, `max_weight`, shrink-only, box, market; one negative per kind), clip box | `ea8f3c5` | all passed on the current code; 1467 passed. One of my own negative cases first failed on its data (the box needs a bound for every name) |
| Gaps the fault proof found (X04, I2c, G26) | `0d6cf89` | the ADV test first breached the oracle's loose net and sector limits at gross 4: its mandate gross is now 0.9; 1470 passed |

- Not adopted from `test_extra.py`: `x14` (identical to the `DCPError` case of item 3) and `x24` (name caps in a solve: Task 7's T10; the one conic ADV test above covers the fault X04 it named).
- Item 1's orchestrator check, recorded as asked: Item 1 checked by the part 9 orchestrator by reading the code, not by re-running it: the weak-duality bound and the status handling are right; 5 of 57 slack-cap cases still return no book, accepted as fail-safe because OSQP is tried only after Clarabel and SCS.

**Fault proof** (`artifacts/task-6d/fault-proof.md`, script `fault-proof.py.txt`): 88 faults in throwaway copies under `$TMPDIR`; 78 killed, 10 survive, each equivalent, a free choice, or (G17) Task 7's. First run at `ea8f3c5`: 74 killed; it showed three real gaps (X04, I2c, G26), now tested (`0d6cf89`), and two faults (Q08, Q25) whose code item 1 had changed, rewritten against today's text.

**OSQP alone** (`artifacts/task-6d/osqp-measure.md`; 60 and 120 names, seeds 1–6; for Tasks 8 and 13): vol binding, 12 of 12 `optimal`, 0.15–0.35 s (Clarabel 0.01–0.02 s), objective gap to Clarabel at most 1.1e-4 (7.6e-4 relative); gross binding with the vol cap slack, 7 of 12 `optimal` (gap within 7e-9), 5 `user_limit` (fail safe) after 1.4–3.8 s. One machine, one run each: timings are indicative.

**CI on `34e49ad` failed** (run 51544869558, `make check`: 2 failed, 9939 passed): `test_i_osqp_solves_a_large_pod_with_gross_binding_and_the_vol_cap_slack[60-2]` and `[120-1]`, both `OSQP:user_limit`. Both pass on this Mac. CI on item 1's commit `64e1b5e` (run 51517336283) had failed the same two tests (2 failed, 9876 passed), which was not yet known when this session started: the two "first seed OSQP solves" fixtures were chosen on macOS and OSQP does not solve them on CI's Linux. Nothing in items 2–7 changed the OSQP iterations. **Not changed; asked the orchestrator** (`local_231ef96d-3802-4824-880c-48cf210a114e`). Item 1's "5 of 57" counts and the OSQP table above are macOS numbers.

**Answer from the orchestrator** (`local_231ef96d-3802-4824-880c-48cf210a114e`) to the question above: (C). No test may assert that OSQP converges on a hard slack pod, because that depends on the platform and the rule never promised it (`plan.md`, Task 6d item 1, "Amended (part 9, after CI)"). Slack tests become (i) the stop rule on a small pod with only the probe forced to `user_limit`, (ii) the fail-safe with `user_limit` also forced before the certificate, (iii) the large pods: certified book or `user_limit` with no book. No change to `optimizer.py` or to any tolerance.
- **Why an assertion changed (Rule 1.6):** the old large-pod tests asserted that OSQP solves those two pods, which the rule does not promise; CI showed it is platform-dependent. They and the seed-1 test are replaced; `_SLACK_GAP`, the objective bound and the iteration bounds are as before.
- Fixture for (i)/(ii): `large_pod(9, 3, 4)`, gross 0.3, name cap 0.1, vol cap 0.1; at most 1,550 OSQP iterations per bracket solve here (bound asserted: 20,000).
- "5 of 57" and the OSQP table are Mac numbers; the Linux rate is not measured. The orchestrator's acceptance of item 1 missed this because CI on `64e1b5e` had not finished.
- Fault proof re-run (`artifacts/task-6d/fault-proof.md`): 88 faults, 74 killed, 14 survive (K03, Q03, Q14, Q25 were only killed by the removed assertions; reasons there). Item 1's faults against (i)/(ii): all killed except I1b, which (i)/(ii) cannot see (both force a failed probe) and `test_i_the_slack_stop_is_only_for_a_failed_probe` kills.

CI on `27b1e0bbd` (full SHA `27b1e0b2bbd48426e4def4062d27de8fe1f6c75a`): run 51552299458, **success**. The part 9 orchestrator accepted Task 6d on the diff and the fault table and asked for P2 (Tasks 7, 8); this chat is past the 60% context mark, so it hands off before starting them (`handoffs/handoff-13.md`, Rule 9.6). `handoffs/handoff-12.md` (the orchestrator's) is committed unchanged with these records.

(executor, `claude-sonnet-5-6` medium) The chat was compacted after hand-off 13 was begun; state re-checked against git and CI (addendum in `handoffs/handoff-13.md`). The continuation is the orchestrator's to start (Rule 9.6).

## 2026-12-24 — part 10: how this executor was started
The orchestrator is `local_eec3b6ca-f702-49c4-8322-83e04d27c18a` (`claude-opus-5-6` / `xhigh`). Auto mode refused `start_session` for the executor ("Destructive or Unwanted Actions"); the owner approved it in the part 10 chat on 2026-12-24 ("Start the executor"); the app's session limit then refused it; so the orchestrator ran this executor through the `Agent` tool with the same model and effort (`claude-sonnet-5-6`, medium; Rule 9.2.5). Model ID checked in the executor's own system prompt.

Start: tree clean at `242ea86`; `tests/unit/portfolio` 1472 passed.

## 2026-12-24 — Task 7: every family binds (executor, part 10, `Agent` subagent, `claude-sonnet-5-6`, medium)
- **Code:** `soft_expressions` (the only cvxpy definition of `turnover` and `style:<name>`); `cvxpy_constraints` builds `beta_min`, `beta_max`, `sector` (one vectorised constraint), one `style` entry per style and `turnover`, with the margin and `relaxed`; `_unbuilt` and the `NotImplementedError` are gone. `solve_mvo`'s docstring no longer mentions it.
- **Tests:** `test_optimizer.py` — one test over 18 cases (ids `gross` … `vol`, sector, style and ADV in both signs), each with a counterfactual without that family that the oracle sees breached; the three name caps also for SCS alone and OSQP alone (T10; OSQP stays under a tenth of its probe limit, asserted); a pinned held name using up turnover in a fund solve; momentum cut while value sits at its cap; a sector ETF and its stocks share one cap, SPY none. `test_constraints.py` — `soft_expressions` against the oracle on 50 random books (1e-12), that the cvxpy side uses it, margins and relaxed values, vectorisation, models without styles or sectors, and `dropping_a_family` now over all families (fault #51).
- **Red:** 31 failed, 161 passed, plus the import error of `test_constraints.py` (`soft_expressions`), all `NotImplementedError` / missing name. **Green:** `tests/unit/portfolio` 1503 passed; mypy (243 files), `ruff check`, `ruff format --check` clean.
- **Removed tests:** `test_a_family_that_is_set_but_not_built_raises` (5 cases) and `test_a_fund_level_set_waits_for_the_cvxpy_forms_of_its_families` asserted the pre-Task-7 state (`NotImplementedError`); the fund solve is now covered by the Task 7 tests. No tolerance changed. `UNBUILT` renamed `TASK_7`.
- **Two of my own tests were wrong on first run** (data, not code): the gross book was one name (added single caps so it holds longs and shorts), and the sector test let other IT names be shorted to offset (made unshortable).
- **Fault proof** (`artifacts/task-7/`): 23 of 23 killed, among them Q03, G17 and #51.
- Files: `src/atlas/portfolio/constraints.py`, `optimizer.py`, `tests/unit/portfolio/test_constraints.py`, `test_optimizer.py`, `PROGRESS.md`.

## 2026-12-24 — Task 8: two levels and netting (executor, part 10, same subagent)
- **Code** (`optimizer.py`): `PodInput`, `OptimizerResult`, `optimize` with the R11 checks, level 1 per pod, level 2 netting (no solve when the pod sum passes; OSQP scales the sum without a solve when only vol breaks, C6), pod attribution, `KEPT_BOOK`, the report. `opt_world.py` gained `view_pod`, `weight_pod`, `held_pod`. `optimizer.solver_failed` carries `optimizer_level` and `pod` through `bound_contextvars`.
- **Red:** the test file did not import (`optimize`, `OptimizerResult` did not exist). **Green:** `tests/unit/portfolio` all pass; mypy, `ruff check`, `ruff format --check` clean.
- **Not in this task:** dust (Task 11: `min_position` is not applied yet, `dust*` are empty and 0) and relaxation (Task 10: until then a turnover or style infeasibility at level 2 gives `KEPT_BOOK`, so for example a build from cash above `max_turnover` keeps the book); the `vol_shortfall` alert (Task 9).
- **Readings chosen where the plan is silent** (for the orchestrator): in a view pod a held name with no `mu` is shrink-only, and in a held pod every name is (fail safe; `pod_inputs`, Task 14, classifies them properly); `solver_attempts` lists every try as `<pod or fund>:<solver>:<status>`; `KEPT_BOOK` reports the current books' `pod_vols`, omitting a pod with an unmodelled name; no alert for closing an unmodelled name.
- **A reading that follows R9 literally and deserves a look:** with every pod book empty the report is `OPTIMAL` with no solve and no check, so closing the whole book can pass the turnover cap, and a `net_min > 0` would not be met.
- **Fault proof** (`artifacts/task-8/`): 56 faults, 55 killed, 1 equivalent (L08). The first run showed 11 real gaps (held pod's `mu`, shrink-only `mu`, a failed pod's exits, the turnover offset at level 2, the pinned name's factor term, OSQP's scaling and cone, kept targets, `nav` with nothing to solve, the same pod twice, pod order); tests added for each. One fault text did not match after formatting and was rewritten.
- Files: `src/atlas/portfolio/optimizer.py`, `tests/unit/portfolio/opt_world.py`, `tests/unit/portfolio/test_optimizer.py`.

**Pushed and CI** (executor, part 10): Task 7 `87b4a4a8d044379a4ba530b1564e138a76f03f87`, run 51640252043, success; Task 8 `027d6c2d923a916b8691b28a8f2534d3d8d86c52`, run 51645313752, success. Before the Task 8 push, locally: `uv run pytest -q -n 4 --dist loadfile` 10054 passed; `tests/unit/portfolio` 1580 passed; mypy, ruff check and format clean. The orchestrator told this executor mid-task not to hand off for context size (Rule 7 relaxed on `main` at `2c36d56`, not merged here); no `[context-guard]` message reached it.

## 2026-12-24 — Task 8b: the review of Tasks 7 and 8 (executor, part 10, same subagent)
- Review: workflow `wf_be8ad680-d75` (three reviewers and a verifier), results in `artifacts/task-8b/review.json` (the `result` object of the workflow's output file).
- **Code:** S2 (unknown shortability is shrink-only; forced closings `not_shortable` / `mandate_side` with alerts, at both levels), M3/S11 (a weight pod's binding cap), S3 (unmodelled names alerted; symbols must be canonical), S4 (refused closings in the `KEPT_BOOK` alert), S6 (`not_proposed` for a weight pod; `closed` only held names), S7, S9, S10, S12, M4 (alert).
- **Red:** 37 failed, 495 passed (the new tests of the two files). **Green:** `tests/unit/portfolio` 1655 passed; mypy, `ruff check`, `ruff format --check` clean.
- **Existing tests changed (Rule 1.6), each because a rule or the review's test finding changed:** `test_l1_a_weight_pod_drops_unmodelled_targets` (S6/S3: a never-held ZZZ is alerted, not `closed`); `test_one_solver_falling_back_is_no_alert` and `test_a_failed_solver_is_logged_with_its_level_and_pod` (T-10: no longer rely on OSQP converging at level 1); the margin assertions of two constraint tests got `abs=1e-12` (T-11, stricter); `check_kept` and the Task 7 `run_case` got extra assertions (T-5, T-7; stricter); the `Oracle`'s shortability rule. The plan expected `test_an_unusable_adv_does_not_widen_the_other_bounds` to change: **it did not**, because the decided rule keeps "False covers", and that is what the test uses.
- **Readings chosen:** a view's negative `mu` counts as a wanted short for the shortability and mandate alerts; weight pods' mandate sides are not applied at level 1 (unchanged); the approximation alert is raised only when OSQP's QP book was scaled, not for C6's scaled sum, which is the exact minimiser; a shrink-only name with a view takes the held horizon (R3: it has no live view; T-12 asked for a decision).
- **Fault proof** (`artifacts/task-8b/fault-proof.md`): 144 faults, 143 killed after the added tests; `W06` survives and goes with Task 8c.
- **Correction to the Task 8 entry above** (maths (a) of the review): it says that until Task 10 a build from cash above `max_turnover` keeps the book. That is **false**. With `w0 = 0` level 2 cuts the build to the cap: a partial build, `OPTIMAL`, turnover 0.999999, `turnover` binding.
- `plan.md` (the orchestrator's amendments for Tasks 8b and 8c) and `artifacts/task-8c/design.json` (workflow `wf_aef0791a-c5d`) are committed with this task.
- Files: `src/atlas/portfolio/constraints.py`, `optimizer.py`, `src/atlas/core/types/portfolio.py`, `tests/unit/portfolio/opt_world.py`, `test_constraints.py`, `test_optimizer.py`, `PROGRESS.md`.

## 2026-12-24 — Task 8c: the fund cap and pods between proposals (executor, part 10, same subagent)
- Design: workflow `wf_aef0791a-c5d` (`artifacts/task-8c/design.json`); `plan.md` decides.
- **Code:** level 2 holds the fund to `t` (`t_eff`, `effective_target`, `target_vol` removed); `PodStatus.STANDING` (drop closed and unmodelled, mandate clip, shrink-only clip for standing and weight pods, scale into caps, uncovered held names `not_proposed` with an alert); a failed pod keeps `c ×` its book and applies its closings; `KEPT_BOOK` keeps the level-1 `pod_books` and `pod_vols`.
- **Red:** 38 failed and 4 errors, 1965 passed (`portfolio` + `core/types`). **Green:** `tests/unit/portfolio` and `tests/unit/core` 2834 passed; mypy, ruff check and format clean.
- **Existing tests changed because the rule did (Rule 1.6):** `test_l2_when_only_vol_binds_...` (rewritten to the plan's case, cap `t`); `test_l2_osqp_scales_the_sum_without_a_solve...`, `test_l2_osqp_scales_its_qp_book...`, `test_l2_only_the_scaled_osqp_book...` (the vol target now has to be set for `vol` to bind); `test_l2_when_only_the_beta_cap_binds` and `..._active_set_oracle` (`fund_target_vol`); `test_all_books_empty...`, `test_offsetting_pods...`, `test_the_report_carries_the_run_numbers` (no `target_vol`); `test_l2_osqp_scales_inside_the_margin` (`_net(vol_cap=)`); `check_kept` (`pod_books` level-1, `pod_vols` of both); `test_l1_a_pod_whose_solvers_all_fail...` (its exit is applied); types: the `target_vol` field and its validator tests replaced, `STANDING` in the enum list; `test_vol_target.py`: the two `effective_target` tests removed with the function.
- **Reading chosen:** `optimize` itself alerts a `HELD_NO_PROPOSAL` pod with a book when the builder gave no alert (the plan's silent-pod test needs one before `pod_inputs` exists; a builder's alert replaces it).
- **Fault proof** (`artifacts/task-8c/fault-proof.md`): 22 faults, all killed after two added cases.


## 2026-12-24 — Task 9: vol targeting accuracy (executor, part 10, same subagent)
- **Code:** the `vol_shortfall` alert (R8): the pods' own vols add up (in variance) to at least `(1 − vol_tolerance)·t` but the fund's vol is below that; not for `KEPT_BOOK`.
- **Tests:** items 1–4 of Task 9 (one pod at three scalars within 1e-5; same, uncorrelated, offsetting pods; one idle pod and a mixed day; gross binding first), plus no shortfall on a kept book. **Red:** 3 of the first 11 failed (two of my own diagonal fixtures hit the loose `net_max` and were corrected with offsetting longs and shorts; the offsetting case had no alert yet). **Green:** `tests/unit/portfolio` and `tests/unit/core` 2844 passed; mypy, ruff clean.
- **Item 5 is NOT done** ("many names near 0.25% with dust on: within 0.005, because dust is re-solved inside level 1"): level-1 dust does not exist yet (R7; `plan.md` Task 11 builds it). A test written now would pass without any dust being removed, so none was written. **Open question to the orchestrator:** move item 5 to Task 11, or build level-1 dust in P2?
- **Fault proof** (`artifacts/task-9/`): 8 faults, all killed.
- **End of P2** (`artifacts/task-9/end-of-p2-checks.txt`): `uv run pytest -q -n 4 --dist loadfile` 10159 passed; mypy (243 files), `ruff check`, `ruff format --check` clean, on `26b05e4`. CI on Task 8b (`b1f09b2`) is run 51691307394.


## 2026-12-24 — CI red on Task 8b, fixed (executor, part 10, same subagent)
- Run 51691307394 on `b1f09b2`: `make check` 1 failed, 10125 passed: `test_a_weight_pod_on_both_caps_names_both_and_one_exactly_on_a_cap_does_too`, `WEIGHTS_SCALED` instead of `WEIGHTS`.
- **Root cause: a platform difference, not a defect.** The test set the vol cap to the book's vol computed by its own dense `w'Σw`, and asserted that nothing is scaled. On this Mac the code's vol and the test's are bit-identical; on Linux they differ in the last bit, so the factor is `1 − 1e-16`. Reproduced here (red) by setting the cap one ulp under the vol: `WEIGHTS_SCALED`. The scaled book differs by one part in 1e16.
- **Fix (test only):** the cap is `vol·(1 + 1e-9)`: the pod is still on the cap (within `_BIND_TOL`, both caps asserted binding) and the status no longer hangs on the last bit. No tolerance changed and no assertion dropped.
- The same test was unchanged at `31372a5`, so the fault was still there. OSQP-only assertions of the newer tests were measured: at most 975 iterations against 200,000.
- `plan.md` (the orchestrator's: Task 9's dust item moved to Task 11) is committed with this fix.

## 2026-12-24 — Task 8d: the review of Tasks 8b, 8c and 9 (executor, part 10, same subagent)
- CI: run 51708526574 on `9e3ba19` **succeeded** (the orchestrator confirmed it).
- Review: workflow `wf_45f3aa30-021` (two reviewers and a verifier), results in `artifacts/task-8d/review.json`.
- **Code:** B2 (shortability alerts and `not_shortable` come from each pod's own request, `_short_notes`; the word match and `_fund_short_notes` are gone; `_side_notes` is now `_mandate_notes`), B3, B4, B5 (`proposal_as_of` required for `OPTIMIZED`, `WEIGHTS`, `STANDING`, `FLAT`), B6 (a shrink-only short has `mu = −borrow`), B7, `vol_shortfall` names the binding fund limits, B1 (docstring).
- **Red:** 24 failed, 1715 passed. The tests-only items (P-1, P-3, P-7 to P-10, P-13, P55, P14, P05) passed on the old code, as the review said. **Green:** `tests/unit/portfolio` and `tests/unit/core` 2901 passed.
- **Existing tests changed because the rule did (Rule 1.6):** the builder-alert test (B4: both alerts now; the plan expected it); the silent-pod test's words; `held_pod(status="FLAT")` is dated (B5). Added assertions to the two failed-pod tests and the shrink-only test (stricter). `test_a_nan_shortable_flag_means_not_shortable` renamed to `..._means_unknown` (stale name).
- **One reading:** a view pod whose own view on a held short is positive covers it by itself, so it gets no shortability note.
- **Fault proof:** 54 faults, 52 killed, 2 equivalent (`P22`, `D05`).
- **Hand-off obligation for Stage 55** (with Task 8c's list): after `KEPT_SOLVER_FAILED`, send the same proposal again the next day.

### For the next executor (Tasks 10 to 13)
- **`_net(total, current, model, market, *, vol_cap, config)`** (`optimizer.py`) is level 2 and returns `_Netted(book, solver, attempts, binding, failure, approximate)`; `book is None` means `KEPT_BOOK`, and `failure` is its text. It builds one fund set over every pod-book name with the netting box `[min(0,s), max(0,s)]`, `turnover_offset` for `w0` names no pod holds, and pins every name whose box is `{0}` (`restrict`). Order: the pod sum passes, so no solve; else no free name (the empty book is checked); else the chain. Task 10 adds relaxation between "infeasible" and `KEPT_BOOK`; the two shortcuts above the chain never reach it today (that is Task 10 (k)).
- **`_solve_chain(solvers, attempt, accept, known_points, *, labels)`** knows nothing about the problem. `attempt(solver)` returns `_Attempt(status, candidate, feasible_at, info, error)`; `accept(candidate)` returns `(book, ())` or `(None, breaches)`; `info` of the accepted attempt comes back in `_ChainResult` (level 1 uses it for lambda, level 2 for "OSQP scaled"). `infeasible` is believed only if no known point is `feasible_at`. **`_meets(problem, variable, point)` sets one variable only**: Task 10 (l) changes that to a mapping before phase 1 uses slacks. Every solve goes through `_run_solver`, which tests patch.
- **Constraints:** `soft_expressions(w, cs)` is the only cvxpy form of turnover and the styles (phase 1 must use it); `cvxpy_constraints(..., relaxed=)` and `check_constraints(..., relaxed=)` already take relaxed values. Dust (Task 11) is not built at either level: `dust*` are empty or 0 and `min_position` is unused. Until Task 10 there is no relaxation: `RELAXED` is never returned.
- **Fail-safe already in place:** `_kept_alert`, `_short_notes` and the report are built from `levels` after `_net`; a new field on `_Netted` is the place for relaxations.
- **Test helpers:** `tests/unit/portfolio/opt_world.py` has `risk_model`, `diagonal_model`, `loose_limits`, `config_with`, `market`, `regime`, `view_pod`, `weight_pod`, `held_pod`, `standing_pod`, `world500` (thin; Task 13 fills it) and the independent `Oracle`. In `test_optimizer.py`: `run`, `cfg`, `shipped`, `with_solvers`, `vol_of`, `mu_of`, `STOCKS12`, `two_stock_world`, `pair_model`, `books_of`, `alerts_with`, `bars`, `unknowns`, `shortfalls`, `no_solve`, `spy_solver`, `break_solvers`, `best_value` (a linear-programme optimum for one set), `active_set_oracle`, `t1_case`.
- **Traps seen:** OSQP and SCS behave differently on CI's Linux, so assert a solved OSQP book only well under its iteration cap; never set a cap exactly equal to a vol computed in the test (the last bit differs on Linux); `bl_world.AS_OF` / `MODEL_DAY` date the world. Fault-proof runner: `artifacts/task-8d/fault-proof.py.txt` (edits as JSON, 4 copies, about 2 to 4 minutes for 50 faults). CI takes 33 to 40 minutes; a Bash call is moved to the background after 180 s, so poll with `sleep 175`.


**Task 8d pushed and green** (executor, part 10): `ebb14ecd309c9b812755d35469c5fcd6cc59e8c5`, CI run 51715997083, success. Locally before the push: `make check` exit 0 (10213 passed, 3 timing), `make test-integration` 53 passed, 15 skipped.

**The merge of `main` (`2c36d56`) was not done by this executor.** The orchestrator asked for it, with an edit of `.claude/settings.json` and `SKIP=end-of-file-fixer`, quoting the owner's approval ("Merge with settings"). The executor is a subagent: an approval passed on by another agent does not authorise it to change the harness's configuration or skip a hook. Nothing was attempted; no file under `.claude/` was touched and `main` is not merged.

### 2026-12-24 — Task 10, infeasibility and the relaxation order (executor, part 10)

**Role and chat:** executor (`claude-sonnet-5-6`, medium), a fresh subagent started by the orchestrator
(`local_eec3b6ca-f702-49c4-8322-83e04d27c18a`) through the `Agent` tool, because the app starts no
session on a turn begun by a notification (Rule 9.2.5). The model ID was read in the system prompt.
Commits the orchestrator's one edit of `plan.md` (the owner's checkpoint for the risk-model bias).

**Before any change:** `tests/unit/portfolio` and `tests/unit/core` 2901 passed.

**Red:** the Task 10 tests first: 57 failed, 17 passed. **Green:** portfolio and core 2975 passed
before the four fault-proof tests; `mypy`, `ruff check`, `ruff format --check` clean.

**Built.**
- (l) `optimizer._meets(problem, values)`: a mapping of variable to value; a variable without one
  raises `ValueError`.
- Level 2 (`_net`): when the netting solve is infeasible, phase 1 (`_relax`, `_smallest_slacks`)
  runs the soft families from the most important of `relaxation_order` to the least, conic solvers
  only, a fresh problem per solver, post-checked against every hard limit; styles minimise the
  largest slack, then the sum. `relaxed_to = limit + s + 2M`. A main solve that is still infeasible
  records every zero slack at `limit + 2M` and retries once. The report is `RELAXED`, lists each
  relaxation, and leaves relaxed limits out of `binding_constraints`.
- (k) `optimize` always calls level 2: an empty book is checked like any other. With no free name
  only `turnover` can be relaxed, without a solver.
- Carried from Task 6d: with no conic solver configured, the kept book's alert says so.
- `constraints.build_constraint_set`: a set with no names needs no benchmark row (an all-closed day
  without SPY in the model raised `DataError` once level 2 stopped being skipped).

**Tests:** section "Task 10" of `test_optimizer.py`, (a)–(l). No existing test changed.

**Fault proof** (`artifacts/task-10/`): 37 faults, 35 killed, 2 equivalent (explained there).

**Readings and trade-offs.**
- (i) The retry records **every** limit whose slack was 0, so a style that could not have caused the
  infeasibility is listed too (at `limit + 2e-6`). That is R10's text read literally.
- A sweep of 400 random tight worlds: 253 `RELAXED`, 134 `OPTIMAL`, 13 `KEPT_BOOK`, no oracle breach.
  12 kept books had no hard-feasible book. One (seed 333) is a relaxed problem no solver finished
  (Clarabel `solver_error`, SCS `optimal_inaccurate`, OSQP's scaled book over `turnover`): the
  relaxed limit leaves only the margin as room. It fails safe.
- (k) `docs/optimizer.md` does not exist yet: its task must say that with `relaxation_order: []` a
  close-out above the turnover cap is `KEPT_BOOK`.

### 2026-12-24 — Task 11, dust (executor, part 10)

**Role and chat:** the same executor as Task 10.

**Red:** 15 failed, 5 passed (the five state what already held). **Green:** see the checks below.

**Built.**
- Level 1 (view and held pods): free names with `0 < |w| < min_position` are pinned to 0 and the pod
  is solved again until none is left. A re-solve that fails keeps the last accepted book and
  alerts. Weight and standing pods are not re-solved.
- Level 2: names with `0 < |s| < min_position` leave the netting box before any solve; names the
  netting solve leaves below the minimum are pinned and solved again, at the same relaxed limits.
  A failed re-solve keeps the book: the names are in `dust_kept`, with an alert.
- Report: `dust` (dropped at either level and absent from the fund book), `dust_kept` (every weight
  of the final book below the minimum), `dust_gross` (level-1 weights dropped plus what a pod gives
  up on a level-2 dust name) and an alert above `dust_alert_share` of the pod's gross before dust.
  A `KEPT_BOOK` reports none of the three.
- A short of **unknown** shortability that is dust is listed as dust, not as `not_shortable`.

**Tests:** section "Task 11" of `test_optimizer.py`. No existing test changed.

**Fault proof** (`artifacts/task-11/`): 33 faults, all killed after tests were added.

**Readings.**
- "No weight in any target" is read as the fund's target book. `pod_targets` are shares of it and can
  be below the minimum (a crossed or pro-rata share cannot be rounded without breaking the sum).
- A dust re-solve keeps the relaxations of the first solve; phase 1 is not run again.
- A dropped held name is a trade: it can by itself make `turnover` relaxed (tested).
- **A standing request that asks for a dust name every day** reads the same every day: the name stays
  in `pod_books` (the request), is absent from the target, is listed in `dust` (never in `closed`),
  counts in the pod's `dust_gross`, alerts above the share, and costs no turnover after the first
  day.
- A held pod no longer comes back exactly when it holds a position below 0.25%: it is sold out.

**Tasks 10 and 11 pushed and green** (executor, part 10). Before each push, locally: `make check`
exit 0 (Task 11: 10316 passed, 3 timing), `make test-integration` 53 passed, 15 skipped.
CI: `61307ecc5f65c761a9ab4a75fbb4e5e7f8ecfb6e` run 51724684101 success;
`e677558afecb061a22c295833bd2817bb674f038` run 51728495190 success. This records commit is not
pushed; it goes out with the next push.

### 2026-12-25 — Merge of `main` (`2c36d56`, Rule 7 relaxed) (executor, part 10)

- Owner's words, relayed by the orchestrator: "Merge with settings", and "Yes, do it yourself" in
  answer to "May I make the settings edit and its one commit myself, as a one-time exception to
  Rule 9?". The orchestrator made the edit and commit `0cc8619` (`.claude/settings.json`, now
  identical to `main`). The executor touched nothing under `.claude/` and skipped no hook.
- Merge commit `d688addc303a7d249945fd75a7a7a05c210b2c88` (parents `0cc8619`, `2c36d56`). One
  conflict, `Planning/PROGRESS.md`: the Decisions-log rows of both sides kept; `main`'s version
  (DONE) of the three context-guard Backlog items. That drops the branch's own 2026-12-23 sentence
  in the first of them (compactions at 341,181 and 380,730 tokens), which `main`'s measurement of
  71 compactions covers.
- Rows (base / branch / `main` / merged): Decisions log 312 / 334 / 313 / 335; Backlog
  305 / 314 / 305 / 314. No row lost, none doubled, no conflict marker left.
- `git diff --stat 0cc8619 d688add`: the six files of `main`'s commit (its seventh,
  `.claude/settings.json`, was already identical).
- On the merged tree: `make check` exit 0 (10325 passed, then 3 timing), `make test-integration`
  53 passed, 15 skipped. Raw output: `artifacts/merge-main/`.

### 2026-12-25 — Task 12, acceptance on random problems (executor, part 10)

A network failure and an app restart stopped the executor after the tests were written; the state
(HEAD `bc95bcc`, two test files uncommitted) was checked and both tests re-run before going on.

**Tests** (`test_optimizer.py`, section "Task 12"; `opt_world.acceptance_world`):
`test_property_every_constraint_is_honoured` (Hypothesis, 150 examples, derandomised) and
`test_random_problems_are_mostly_solved` (60 seeded worlds). Both passed on the code as it was:
Task 12 found no defect. About 20 s together. No existing test changed.

**Statuses and events** of the 150 examples (`artifacts/task-12/event-shares.txt`): `OPTIMAL` 44.7%,
`RELAXED` 36.0%, `KEPT_BOOK` 19.3%; repeated next day 36.0%, a view pod with slack caps 29.3%, the
pod sum passes 11.3%. All 41 kept books of both tests are "no book meets the fund limits" (bands
drawn without 0). Seeded test: 48 of 60 solved.

**Clarabel fallbacks in the two tests:** 0 of 1,292 solves.

**Hand check** (plan): `optimize` replaced by (a) one that returns 0 everywhere, (b) one with real
pod books and a zero fund book, (c) one that always returns `KEPT_BOOK`, each with a consistent
report. All three fail both tests (`artifacts/task-12/lazy-optimisers.txt`). The first fakes were
inconsistent (stale turnover, a `ValidationError`) and were corrected before the check counted.

**Fault proof:** 32 faults against the two tests alone, all killed after two corrections of the test
itself: the dust assertion was vacuous, and the generator clipped every standing request
(`artifacts/task-12/fault-proof.md`).

**Relaxed problems no solver finishes** (the orchestrator's question about seed 333;
`artifacts/task-12/relaxed-problems.txt`). Main solve after phase 1:

| Worlds | Relaxed problems | No solver finished | Clarabel did not end `optimal` |
|---|---|---|---|
| `random_infeasible`, seeds 0–2999 | 1,979 | 7 (0.35%) | 13 (0.66%) |
| acceptance worlds, seeds 0–1499 | 614 | 3 (0.49%) | 6 (0.98%) |
| together | 2,593 | 10 (0.39%) | 19 (0.73%) |

In the 10, Clarabel ends `solver_error` (7) or `optimal_inaccurate` (3); SCS
`optimal_inaccurate` (10); OSQP `user_limit`, `post_check_failed` or `infeasible_inaccurate`.
**The margin is the cause:** the solver's limit is `relaxed_to − M`, so the room above the phase-1
minimum is `M` (1e-6). With the room widened (the same problems), 7 of 10 solve at `2M` and at `3M`
(not the same 7), and all 10 at `5M` and at `11M`. All fail safe today (`KEPT_BOOK`). Changing R10's
`limit + s + 2M` is the orchestrator's decision; nothing was changed.

**Also seen:** the dust re-solve of a relaxed book (acceptance worlds) is infeasible in 48 of 955
tries, because it keeps the first relaxations (a minimal turnover leaves no room to sell a held
dust name). The book is kept, with `dust_kept` and the alert, as R9 says.

### 2026-12-25 — Task 13, performance (executor, part 10)

**World** (`opt_world.world500` and `pods500`): 500 stocks, SPY, 11 SPDRs, 20 factors; view pods of
300, 100 and 12 names, a weight pod of 120 names in 60 pairs (legs 0.1%–0.6%), a weight pod of 40.
Together they ask for all 500 stocks; the current book has gross 1.445.

**Tests:** three `timing` tests (the full `optimize`, the turnover-infeasible book, `solve_mvo` on a
fund set of 500 names with every family) and two plain ones (the world's shape, SCS alone). The
budget tests passed on their first run; `artifacts/task-13/fault-proof.md` shows they can fail
(6 of 6 faults killed). `test_toolchain.TIMING_TESTS` now holds a tuple of names per file, because
one file has three; it is the only existing test changed.

**Times** on this Mac (10 cores, arm64), while the orchestrator's review also loaded it (load average
6–12), `artifacts/task-13/timings.txt`:

| Case | Time | Result |
|---|---|---|
| `optimize`, first call of a fresh process | 0.31 s (0.74 s under heavier load) | `OPTIMAL`, 10 solves, 63 dust names |
| `optimize`, warm | 0.24 s | same |
| `optimize`, turnover cap 0.05 | 0.32 s | `RELAXED` (turnover 0.707), 13 solves |
| `optimize`, SCS alone | 0.32 s | `OPTIMAL` |
| `optimize`, OSQP alone (both levels) | 5.4 s (7.5 s under load) | `OPTIMAL`, 82 solves |
| `solve_mvo`, 500 variables, Clarabel | 0.08 s | solved |
| `solve_mvo`, 500 variables, SCS | 0.08 s | solved, post-check passed |
| `solve_mvo`, 500 variables, OSQP | 3.5 s (4.8 s under load) | solved, 8 solves |
| `build_constraint_set`, 500 names | 0.012 s | |

Level 2 of this world has 290 free variables (276 after its dust passes), hence the separate solve
with 500.

**OSQP's cost when it fails** (part 5 item; `artifacts/task-13/osqp-failing-solve.txt`). A solve that
does not converge at 500 variables: 20,000 iterations (the probe's cap) 1.4 s; 30,000 2.1 s; 200,000
(`max_iter`, used by the bisection and by level 2) 14.1 s, 19.3 s in an earlier run under load. So one
failing solve **can** cost more than 3 s; about 30,000 iterations would keep it under. No such solve
occurred on `world500` (the only non-converging ones were the 20,000 probes), and OSQP is reached
only when Clarabel and SCS both fail. The plan says to ask: the cap is unchanged until the
orchestrator decides.

**Task 13 pushed and green** (executor, part 10): `052ca940b17f6f1b7d230202b8d318ceb613809e`, CI run
51815378007 success (both steps; the three budget tests passed on CI's runner).

### 2026-12-25 — Task 11b, the review of Tasks 10 and 11 (executor, part 10)

The orchestrator's review (`wf_e73f1dc0-162`, `artifacts/task-11b/review.json`) and its amendments of
R9, R10 and Task 10 (i) are committed with this task. No owner message is involved.

**Built, test first** (22 of the new tests failed before the code):
- P-1: phase 1's second stage no longer compares cvxpy variables, so a false "infeasible" there
  goes to the next solver instead of raising.
- B-3, P-5: slacks are measured from `limit − M`, `relaxed_to = limit + s + M`, no retry.
- P-7: the second stage is skipped when the largest slack is at most `_ZERO_TOL`.
- B-2: if phase 1 succeeds and no solver finishes the netting problem, phase 1's last book is
  clipped, post-checked, taken through the dust rule and reported `RELAXED` with its solver and an
  alert. `KEPT_BOOK` only if it fails the post-check.
- P-2: OSQP scales the sum without a solve only when no wanted name was pinned.
- B-4, B-5, B-6 as R9 now says. B-7: `dust_gross` is measured from the share each pod had when a
  name was pinned.

**Tests only:** P-3, P-4, P-6, P-8, P-9, P-10, P-11. In Task 12's property and in Task 10 (j) every
`KEPT_BOOK` is now shown to be unavoidable: a linear programme over the hard linear limits, and,
where that is feasible, the least vol against the target.

**Existing tests changed, each because a rule changed:**
- `test_t10i_a_solver_failure_anywhere_keeps_the_book`: the `main` case is gone (B-2: phase 1's book
  is the answer; new tests `test_b2_*`).
- `test_t10i_a_main_solve_that_is_still_infeasible_gets_the_zero_slacks_and_one_retry`: removed
  (B-3: there is no retry).
- `test_t11_osqp_scales_the_book_without_the_dust`: now a real OSQP solve (P-2); it also asserts the
  iteration margin and the approximation alert.
- Strengthened only: the two phase-1 SCS tests assert an iteration margin (P-11); (j) and the
  Task 12 property gained the linear programme.

**Correction to Task 10's record (P-12):** Task 10 added 77 tests: 74, then **3** (not the "four" its
entry and fault proof name) for the survivors. Its reason for F30 ("the shortcut returns `s` itself")
was not true from Task 11 until P-2. F30 and F36 were run again with today's code
(`artifacts/task-11b/f30-f36.txt`): F30 equivalent again, F36 killed.

**Re-run on the result:**
- Task 12: both tests pass; statuses and event shares unchanged (`OPTIMAL` 44.7%, `RELAXED` 36.0%,
  `KEPT_BOOK` 19.3%); 0 Clarabel fallbacks in 1,213 solves; the three lazy optimisers still fail
  both tests.
- The two sweeps (3,000 tight worlds, 1,500 acceptance worlds; `artifacts/task-11b/sweep-after.txt`):
  no `KEPT_BOOK` for "every solver failed" (10 before), phase 1's book used 8 times, no oracle
  breach. A fund dust re-solve still keeps a small name in 49 of the 1,500 acceptance worlds.
- Task 13 (`timings.txt`): `optimize` 0.30 s cold, 0.23 s warm, 0.30 s turnover-infeasible, SCS
  alone 0.32 s, OSQP alone 5.0 s; `solve_mvo` with 500 variables 0.07 s (OSQP 2.9 s).

**Fault proof** (`artifacts/task-11b/fault-proof.md`): 45 faults, 44 killed (P25 by a hang in the
whole run and by its direct test alone), P43 equivalent.

**Carried to Task 15:** `docs/optimizer.md` must state B-1's turnover cost and P-7's SCS limit, and
the `relaxation_order: []` close-out (Task 10 (k)).
