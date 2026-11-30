# Stage 33 — Macro economist agent · Work log

Append entries in order. Record failures and dead ends as honestly as successes.

## 2026-11-29 23:57 — Part 1: gate and plan
- Kick-off (owner's words): "Please plan, execute and audit stage 33". Rule 0 read; Stage 32 DONE (its `verification.md`: ALL CRITERIA VERIFIED).
- Did: built the worktree venv (`UV_CACHE_DIR=$TMPDIR/uv-cache-s33 uv sync --group dev`, exit 0, ~30 min); read the brief, spec §5–§8, the agent framework, the Stage 29–32 analysts and tools, Stage 21's regime loader and store, Stage 10's transforms, Stage 12's macro calendar; checked the main lake read-only (facts in [handoffs/handoff-1.md](handoffs/handoff-1.md)).
- Ran (gate): `pytest -q` with the worktree venv on a clean `git archive` extract of `362ecf6` (`PYTHONPATH=<extract>/src`, run from the extract, so the worktree stays free to edit) → 6196 passed, 85 deselected, exit 0 in 790 s ([artifacts/gate-pytest.txt](artifacts/gate-pytest.txt)). A first run inside the worktree itself was stopped at 9% to switch to the extract (not evidence).
- Wrote [plan.md](plan.md): decisions D1–D15, Tasks 1–11. Pre-registered before any recording: the fixture's "low risk appetite" means `risk_appetite <= 0.3`.
- Draft (unreviewed, not code of the stage yet): the first part of the tools module in [artifacts/drafts/macro_tools_draft.py](artifacts/drafts/macro_tools_draft.py).
- Problems: the context guard reached 60% before any code was written (the session's tool listings are large), so Rule 7 applies: commit part 1, hand-off 1, continue in a new chat.
- Next: plan.md Task 1 in the new chat.

## 2026-11-30 — Part 2: continuation from hand-off 1
- Rule 7.6 checks: branch `claude/stage-33-planning-audit-129e0f`, `git status --short` clean, `git log --oneline -2` = `6d1f8cc stage-33 (part 1): gate, plan, hand-off 1` on `362ecf6`. State matches the hand-off.
- Rule 6A.7: CI run 46356563587 (push, full SHA `6d1f8cc01fd2ae54f096cc87cd26c22faaa8fab8`) was `in_progress` at the first look; result recorded below when it finishes.

### Task 1 — Output contract (D1) — done
- Red: `tests/unit/core/types/test_types_macro.py` → ImportError (`StressOverride`).
- Did: `AssetView.evidence_ids` (default `()`), `StressOverride{explanation, evidence_ids ≥ 1}`, `MacroOutlook.stress_override: StressOverride | None = None`; exported from `atlas.core.types`; round-trip samples extended (`test_types_roundtrip.py`).
- A first green attempt failed in two tests of my own: the citation check also reads inline `[E:…]` tags, so the test's `known` set was too small (the test was wrong, not the code); fixed the test.
- Green: `pytest tests/unit/core/types tests/unit/orchestration tests/unit/agents -n 4` → 1625 passed.
- Files: `src/atlas/core/types/research.py`, `src/atlas/core/types/__init__.py`, `tests/unit/core/types/test_types_macro.py`, `tests/unit/core/types/test_types_roundtrip.py`.

### Task 2 — Past macro events and the catalog through `DataView` (D9) — done
- Red: `tests/unit/data/events/test_past_macro_events.py` → ImportError (`past_macro_events`); `tests/unit/data/test_view_pit.py` → 9 failed (new methods missing from `DataView`, the API/guard/block tables).
- Did: `past_macro_events(view, as_of, days)` + `Events.past_macro(as_of, days)` (macro rows only, happened before the cutoff: timed before it, untimed dated before the day; window `day - days .. day` inclusive like `upcoming_events`; withdrawn meetings never show; newest first); `DataView.past_macro_events(days)` (guarded, cached) and `DataView.macro_catalog()`. `days` has no default in the data layer (the caller passes `agents.macro.recent_event_days`: nothing hard-coded).
- Two test errors of mine fixed on the way: the decision cutoff is 08:00 ET (13:00 UTC in January), not 09:00, so an 08:30 release on the decision day is not yet past; and the guard test needed a late row of its own (`_late_frame` adds nothing to an empty frame). The DataView test world's dirty lake gained `fomc-2024-03-06` (known after the cutoff, past by `WORLD_LATER`) so the "injected rows are visible later" check is not vacuous.
- Green: `pytest tests/unit/data -n 4` → 1401 passed.
- Files: `src/atlas/data/events/pit.py`, `src/atlas/data/view.py`, `tests/unit/data/events/test_past_macro_events.py`, `tests/unit/data/test_view_pit.py`, `tests/unit/data/view_helpers.py`.

### Task 3 — Config `agents.macro` (D14) — done
- Red: `tests/unit/agents/research/test_macro_config.py` → ImportError (`MacroEconomistConfig`).
- Did: `MacroEconomistConfig` (dashboard of the 22 catalog series with kinds level/growth/change, ids normalised and unique; `change_months` and `cross_asset_windows` strictly ascending; defaults within their maxima; caps in [0, 1]; `min_horizon_days <= max_horizon_days`; bounds on every number; bools refused), `AgentsConfig.macro`, the commented `agents.macro` block in `config/fund.yaml`. The z-score window is Stage 10's `data.macro.zscore_window_years` (not duplicated).
- One failure on the way: `test_config.py::test_every_yaml_key_has_a_comment` (the dashboard entries had no comments); added a comment per series.
- Green: `pytest tests/unit/core tests/unit/agents/research -n 4` → 1850 passed + the fixed one (`test_config.py` + `test_macro_config.py` → 363 passed); mypy on `config.py` clean.
- Files: `src/atlas/core/config.py`, `config/fund.yaml`, `tests/unit/agents/research/test_macro_config.py`.

### Task 4 — Test world — done
- Did: `tests/unit/agents/research/macro_world.py` (as of 2020-03-16 08:00 NY): 21 of the 22 dashboard series from 2008 (BAMLC0A0CM absent), each value first published at its release time (market series next morning 06:00 NY, monthly releases in the next month, weekly a few days later), a CPIAUCSL January 2020 revision before the cutoff; the 30 macro ETFs from 2019-06-03 with an 18-session crash (equities down, Treasuries/dollar/gold up, oil down), XLC only 40 sessions, FXY with a nonpositive close (blocked); SPY/QQQ-tagged and untagged market news plus an AAA-only article; macro events (the Sunday 2020-03-15 cut, the withdrawn 2020-03-18 meeting, CPI 03-11, NFP 03-06, NFP 04-03 and CPI 04-10 ahead); 11 S&P 500 members, one per GICS sector. The dirty copy adds later FRED values and a later revision, bars to 2020-03-20, an article after the cutoff and a later unscheduled meeting. The clean data are generated over the dirty range and filtered, so the clean lake is an exact prefix (an early version drew different random paths for the two lakes; fixed before any test relied on it). `mworld` fixture in `conftest.py`.
- One failure on the way: a filtered frame kept its old index, so the `available_at` column aligned to NaN (`DataError` on write); fixed with `reset_index`.
- Green: `tests/unit/agents/research/test_macro_world.py` → 4 passed.

### Task 5 — `get_regime_state`, `get_macro_dashboard` — done
- Red: `tests/unit/agents/research/test_macro_tools.py` (Task 5 part) → ImportError (`atlas.agents.tools.macro_tools`); `tests/unit/data/macro/test_macro_transforms.py::test_months_ago_…` → ImportError.
- Did: `atlas.data.macro.transforms.months_ago` (public, validated wrapper of `_lagged`, exported); `src/atlas/agents/tools/macro_tools.py` first part: formatting, `gap_item`, `regime_evidence` (Stage 30's `regime_item`; computed with `regime_at` when not given), `macro_dashboard` (level/growth/change texts, first-published and revised dates from the vintages, blocked and empty series, the real rate DGS10 minus core PCE YoY, series by argument up to `max_tool_items`, unknown series `DataError`, a dashboard outside the catalog `ConfigError`, extra series shown as levels). The draft in `artifacts/drafts/` was used as a starting point and rewritten (it called a `macro_catalog` property and an undefined `MARKET_TZ`).
- The world's revision moved to the latest CPI observation (February 2020, revised 2020-03-13) so the dashboard shows "first published …, revised …"; the earlier January revision could never be the latest observation at any as-of, which would have left that path untested.
- Test errors of mine fixed on the way: a sample `RegimeState` with `data_date` equal to its day (invalid), a sloppy regex, a label mismatch. The tool texts were right.
- Green: `test_macro_tools.py` → 13 passed; `tests/unit/data/macro` → 75 passed.

### Task 6 — `get_market_news`, `get_cross_asset_moves`, `get_event_calendar`, `prefetch`, the `Tool`s — done
- Red: the Task 6 tests in `test_macro_tools.py` and `test_macro_tools_pit.py` → collection error (missing functions).
- Did (`macro_tools.py`): `market_news` (coverage item `mnews:<day>:<N>d` first, then Stage 11's `news:` items; asks `news_limit + 1` to say "more exist"; lookback bounded by `max_news_lookback_days`, else `DataError`); `cross_asset_moves` (returns aligned on the session grid: a window whose base session has no bar is n/a, so XLC's 63-session return is n/a; realised vol over `vol_window` returns × √`sessions_per_year`; the coverage item names blocked or bar-less symbols; symbols by argument must be known to the reference data); `event_calendar` (just-past macro events newest first, then those ahead, or the `none` item; horizon bounded); `prefetch` (five tools in brief order, each `DataError` → `gap:macro:<day>:<tool>`, an earlier regime error reused, a regime of another day a `ConfigError`); `justifiers` (news, dashboard, ETF, event items; never regime, gap, coverage or none items); the five `Tool`s with frozen, extra-forbid argument models; `REGIME_ERROR` input key so the regime tool never recomputes a failed regime.
- A test of mine looked for an article outside the default 3-day window a week later; it now asks the tool for 14 days. Lint: removed the world's `# fmt: skip` markers (ruff format moved them into expressions), typed two helpers for mypy.
- Green: `pytest tests/unit/agents/research -k macro -n 4` → 85 passed; `ruff check src tests` clean; mypy on `macro_tools.py` clean.

### 2026-11-30 — CI and hand-off 2
- Rule 6A.7: CI run 46356563587 on `6d1f8cc01fd2ae54f096cc87cd26c22faaa8fab8` (part 1) → completed, **success** (2026-11-30T05:14:56Z).
- Part 2 commit: `bbee7cc` "stage-33 (part 2): output contract, past macro events, config, test world, macro tools" (Tasks 1–6; pre-commit hooks passed).
- The context guard reached 61% before Task 7 started, so Rule 7 applies: hand-off 2 ([handoffs/handoff-2.md](handoffs/handoff-2.md)), continuation chat from Task 7. Nothing of Task 7 is written yet.

## 2026-11-30 — Part 3: continuation from hand-off 2
- Rule 7.6 checks: branch `claude/stage-33-planning-audit-129e0f`, `git status --short` clean, `git log --oneline -3` = `9e201a2` / `bbee7cc` / `6d1f8cc` as the hand-off says; `origin/claude/stage-33-planning-audit-129e0f` = `9e201a205b1f…` (pushed). Covering tests `pytest tests/unit/core tests/unit/data tests/unit/agents tests/unit/orchestration -q -n 4` → 3829 passed, exit 0 (164 s), the same count as part 2. No mismatch.
- Rule 6A.7: CI run 46361312707 (push, `9e201a205b1f237805fbb2ef3cb2ea545549c2a0`) `in_progress` at the first look; result recorded below.
- CI run 46361312707 on `9e201a205b1f237805fbb2ef3cb2ea545549c2a0` → completed, **success** (2026-11-30T05:54:39Z).

### Task 7 — The validator, the prompt, `MacroEconomist`, the low-quality hook — done
- Red: `tests/unit/agents/test_agents_run_hooks.py` → 6 failed (no `prepare`, `cap_low_quality`, `finalize_with_evidence`); `tests/unit/agents/research/test_macro.py` → ImportError (`MacroEconomist`); `test_macro_config.py` → 1 failed (`sector_universe`).
- Did:
  - `BaseAgent` (`src/atlas/agents/base.py`) gets three hooks, each defaulting to what `run` did before, so every earlier agent and recording is unchanged: `prepare(ctx)` (the run's context, made once inside the traced part, before `gather`); `cap_low_quality(ctx, output, cap)` (default Stage 26's `cap_confidence`; D11); `finalize_with_evidence(ctx, output, evidence)` (default `finalize(ctx, output)`; `run` calls it).
  - `src/atlas/agents/research/macro.py`: `MacroEconomist` (deep tier, `macro_economist.j2`, `MacroOutlook`, the five tools, `macro_registry()`), `stress_problems` (D2, slack `RISK_SLACK` 1e-9), `is_stressed` (unknown regime = stressed), checks per D3, grounding per D3, `cap_low_quality` per D11, `finalize_with_evidence` (D2 enforcement, then D12's evidence list). Exported from `atlas.agents.research`.
  - Prompt `src/atlas/agents/prompts/macro_economist.j2` v1 (shared partials); golden `tests/unit/agents/research/golden/macro_economist_prompt.txt`, read in full: the shared date rules say "lower your confidence", so the prompt adds that an outlook has no confidence field and doubt goes into lower convictions.
- Design choices made while building (Rule 8.5):
  - D10 said the agent's `run` puts the regime into the inputs. Overriding `run` would compute it outside the traced part (a bug in `regime_at` would fail the run with no `failed` trace), so the computation sits in the new `prepare` hook inside it. Chosen: the hook (`test_a_failing_prepare_fails_the_run_and_is_traced`).
  - D12 needs the ids the run showed, which `finalize(ctx, output)` does not get; the options were an instance attribute set in `check_evidence` (not safe when one agent runs several days on threads, Task 8), a narrower list (prefetch ids only, dropping tool results) or a hook that passes the ledger. Chosen: `finalize_with_evidence`.
  - D3's sector check needs a universe; nothing names one, so `agents.macro.sector_universe` (default `sp500`, `config/fund.yaml` commented) is added to D14 rather than hard-coding it. Sectors are the reference data's (today's sector of each member at the as-of; `docs/data-limitations.md`, Task 10).
  - Justifiers come from the prefetch (D2), recomputed by `check_output` and `finalize` through `gather` (the view caches the reads). An item the model fetched with a tool does not justify an override: the prompt names the prefetched kinds.
- Test errors of mine fixed on the way (the code was right): a calm-day low-quality run also meets the low-quality cap on the risk appetite (0.8 → 0.5), so that test sets the cap to 1 to isolate the stress rule; the gap-path outlooks still cited the regime item in `evidence`; a cap test built its view with the default config (the economist reads `ctx.view.config`, like every analyst).
- Green: `test_agents_run_hooks.py` 8 passed; `test_macro.py` 84 passed; `test_macro_config.py` + `test_config.py` 364 passed; `ruff check src tests` clean; `ruff format --check src tests` 561 files formatted; `mypy src/atlas/agents` clean.
- Wider check after Task 7: `pytest tests/unit/core tests/unit/agents tests/unit/orchestration tests/unit/test_repo_docs.py tests/unit/test_package_layout.py -q -n 4` → 2542 passed, 1 failed: `test_storage_upsert.py::test_upsert_one_million_rows_under_five_seconds` (the 5 s timing budget), which ran while my own main-lake `regime` job loaded the CPU; re-run alone → 1 passed (6.05 s). A load effect of my overlapping job, not a defect (`make test` runs `timing` tests alone). (A first attempt named a non-existent `tests/unit/docs` path: exit 5, no tests ran; not evidence.)

### Task 8 — `MacroOutlookCache` (D13) — done
- Red: the cache tests appended to `test_macro.py` → ImportError (`MacroOutlookCache`).
- Did (`macro.py`): `MacroOutlookCache(agent, size=None)` keyed by the view's decision cutoff; an LRU `OrderedDict` under one lock, one `threading.Lock` per day so concurrent consumers of a day wait for the one run; a failed run cached as its exception and re-raised to every consumer (no repeated spend); a view whose config differs from the cached run's → `ConfigError`; `invalidate(day | AsOf)`, `days()`, `__len__`, `__contains__`; `get(view, *, regime=None, memory=None)` passes the regime and memory to the run. Size defaults to `agents.macro.cache_size` of the agent's config (`MacroEconomist.cache_size`); a non-positive size is a `ConfigError`. Exported from `atlas.agents.research`.
- Tests: one run for many consumers (same object), 8 threads behind a barrier share one run (one LLM call), different days run separately, a failure cached (one LLM call for three consumers, one `failed` trace), `invalidate` (by day and by `AsOf`), LRU bound with recency, size from config and positive, another config refused, regime and memory passed. Multi-day tests answer with the outlook written for each request's own day (`dated`).
- Lint fix on the way: the `dataclasses.field` import was shadowed by a loop variable (ruff F402), so the code uses `dataclasses.field`.
- Green: `test_macro.py` + `test_macro_config.py` + `test_agents_run_hooks.py` + `test_agents_package.py` → 152 passed; `ruff check src tests` clean; `ruff format` 562 files unchanged; `mypy src/atlas` → Success: no issues found in 198 source files.
- Noticed (for the audit): `test_macro.py` takes ~40–70 s on 4 workers: each run recomputes the prefetch in `gather`, `check_output` (justifiers, per review) and `finalize`. Measure on the main lake in Task 10 and decide whether to keep the justifiers for the run (they are a pure function of the prefetch).

### Task 9 — Recorded live fixture (D15) — started
- Wrote `artifacts/record_fixture.py` (steps `regime` → `fixture` → `compare` → `live` → `export`; market-wide news is chosen with the reader's own rule because `slice_lake` keeps tagged rows only) and `tests/unit/agents/research/recorded_macro.py` (`FIXTURE`, `AS_OF`, `LOW_RISK_APPETITE = 0.3`, `recorded_regime()`).
- Step `regime` (main lake, read only) → `tests/fixtures/recorded/stage-33-macro-2020-03-16/regime.json` in 42.7 s: CRISIS, DOWN, HMM turbulent 1.0, quadrant Reflation, stress flag ON, risk scalar 0.25, VIX 57.83, breadth 0.119, credit z +4.70 (proxy), nothing missing ([artifacts/fixture/regime-step.txt](artifacts/fixture/regime-step.txt)).
- Not yet run: `fixture`, `compare`, `live`, `export`; the replay test is not written.

### 2026-11-30 — Hand-off 3
- The context guard reached 60% after Task 8, so Rule 7 applies: commit part 3, [handoffs/handoff-3.md](handoffs/handoff-3.md), continuation chat from Task 9 step `fixture`.
