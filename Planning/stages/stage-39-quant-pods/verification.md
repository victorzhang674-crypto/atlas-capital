# Stage 39 — Systematic & Stat-Arb pods · Verification evidence

Filled in with output from commands actually run in this stage's final chat (part 8, the continuation of [hand-off 7](handoffs/handoff-7.md); Project.md Rule 1). Full raw outputs are under `artifacts/`; the key lines are quoted here.

#### Verification evidence — Stage 39 — 2026-12-14
- Tree checked: commit `393d8fd` ("stage-39 (part 7): survivor re-run, A9, mutation summary"; CI run 49232991010 success). `git rev-parse HEAD:<dir>` for `src`, `tests`, `docs`, `config` was `b77b116…`, `b96fb5d…`, `dc1ac18…`, `5938754…` before and after the run, and `git status` showed only records files changed (nothing in `src/`, `tests/`, `docs/`, `config/` edited while it ran). The stage commit adds only records to that tree.
- Gate (chat 1, on `22bea36`): `uv run pytest -q` → 8533 passed, 92 deselected, exit 0 · raw: [artifacts/gate-pytest.txt](artifacts/gate-pytest.txt)
- Commands run (this chat, one after another by [artifacts/task10-checks.sh](artifacts/task10-checks.sh)):
  - `uv run pytest tests/unit/agents/pods -q` (brief's Verify) → **409 passed**, exit 0 · raw: [artifacts/verify-pods.txt](artifacts/verify-pods.txt)
  - `uv run pytest -q` → **8716 passed, 92 deselected** (live/llm), exit 0 (14 min 38 s; the `nanobind: leaked …` lines after the summary are DuckDB's binding warning at interpreter exit, also in Stage 38's log, not a test result) · raw: [artifacts/pytest.txt](artifacts/pytest.txt)
  - `make check` → exit 0 · raw: [artifacts/make-check.txt](artifacts/make-check.txt)
    - `uv run ruff check .` → All checks passed!
    - `uv run ruff format --check .` → 700 files already formatted
    - `uv run mypy src/atlas` → Success: no issues found in 235 source files
    - pytest (parallel) → 8713 passed; timing tests → 3 passed
  - `make test-integration` → **53 passed, 15 skipped**, exit 0 · raw: [artifacts/make-test-integration.txt](artifacts/make-test-integration.txt)
  - Coverage of `src/atlas/agents/pods` (pod unit tests, branch coverage) → **100%** (1,464 statements, 428 branches, 0 missed; `statarb.py` 332 / 94, `systematic.py` 354 / 98), 409 passed · raw: [artifacts/coverage.txt](artifacts/coverage.txt)
  - Mutation testing of `systematic.py` and `statarb.py` (mutmut 3.8.1, parts 6–7) → **1,997 of 2,072 detected (96.4%)**, 75 equivalent, each with its reason · [artifacts/mutation/mutation-summary.md](artifacts/mutation/mutation-summary.md)
  - Real-lake smoke run (Task 9, in-sample, on the final source after A8; A9 only refuses a negative cap, which production never passes) → **ALL CHECKS OK**, exit 0 · [artifacts/smoke/report.txt](artifacts/smoke/report.txt)
- Acceptance criteria (brief):
  - [x] **Deterministic outputs (same input → same proposal)** — evidence: `test_systematic_pod.py::test_same_input_gives_the_same_proposal` (two pods, two views: equal proposal, details and `diagnostics()`; a re-draft of the same day gives the same proposal and leaves the journal unchanged); `test_statarb_pod.py::test_two_cold_pods_give_the_same_proposal`, `::test_a_redraft_of_the_same_day_starts_from_the_book_before_it`, `::test_a_daily_pod_from_its_warm_up_equals_a_cold_pod`, `::test_a_restored_book_of_the_day_itself_cold_starts`; the pair book engine equals Stage 23 `pairs_backtest` session by session (`test_statarb_engine.py`, R7). Both pods are LLM-free (no gateway). All in the 409 / 8716 passed above.
  - [x] **Hold band reduces turnover in tests** — evidence: `test_systematic_rules.py::test_hold_band_reduces_turnover` (200 names, 5 sectors, 20/20, 30 weekly decisions, seed 39: names traded 1486 with band 0 > 1187 at 0.5 > 956 at 1.0 > 550 at 2.0); `test_systematic_pod.py::test_the_hold_band_keeps_a_held_name_that_a_cold_pod_would_not_pick` and `::test_without_a_band_the_same_name_exits_out_of_band`; the rules tests `test_hold_band_keeps_a_held_name_inside_the_buffer`, `test_hold_band_drops_a_held_name_beyond_the_buffer`, `test_hold_band_zero_is_no_buffer`, `test_a_wide_band_keeps_more`. Smoke run on the real lake (104 weekly decisions 2020-01-06 … 2021-12-27, in-sample): mean names changed per week 28.3 with the shipped band 0.5 against 45.3 without, **37.6% fewer names traded**.
  - [x] **Stat-arb proposals are dollar-neutral per pair** — evidence: `test_statarb_pod.py::test_a_daily_run_proposes_dollar_neutral_pairs_on_every_session` (each pair's legs ±g/2, weights = the sum of pair legs, net 0, on every session of a daily run); `::test_a_mandate_that_could_break_pair_neutrality_is_refused` (the mandate cannot drop one leg); smoke run at 2021-06-01: 9 open pairs (cold, 209 sessions replayed) and 13 on 2021-06-02 (warm), `every_pair_dollar_neutral: true`, net 0, no clip, `mandate_violations` empty.
- Self-audit (brief and spec §6–§8 against the code): A1–A9 in [worklog.md](worklog.md); A8 (the IC seed used only before the journal's first day) and A9 (`sector_quotas` refuses a negative cap) fixed test-first.
- Waivers: none
- Git: see the stage [worklog](worklog.md) (Chat 7) and the `PROGRESS.md` handoff note: stage commit, `main` fast-forward, merged-result checks, push and CI.

**Result:** ALL CRITERIA VERIFIED
