# Stage 33 — Macro economist agent · Plan

- **Brief:** [brief.md](brief.md)
- **Status:** DONE (2026-12-01; [verification.md](verification.md))
- **Kick-off (owner's words):** "Please plan, execute and audit stage 33." Planned, executed and audited in one go (inline TDD, no subagents), the owner's standing preference.
- **Gate check:** Stage 32 is DONE ([verification.md](../stage-32-sentiment-analyst/verification.md) says ALL CRITERIA VERIFIED); `uv run pytest -q` (the worktree venv's pytest on a clean `git archive` extract of `362ecf6`, `PYTHONPATH=<extract>/src`, run from the extract) → 6196 passed, 85 deselected, exit 0 in 13 min 10 s ([artifacts/gate-pytest.txt](artifacts/gate-pytest.txt), 2026-11-29)

## Collisions with the overall plan
None. Roadmap row 33 (M, depends on 21, 28); spec §5 step 4 "Write the macro briefing (MacroOutlook) | Macro economist | LLM (deep)"; spec §6 "Macro Economist | LLM + FRED + regime | deep | `MacroOutlook`". Spec §7 does not list `MacroOutlook`'s fields; Stage 04 created it with "fields per Stage 33's brief", so the brief's field list is the contract. The additions below (D1) keep every brief field and add optional ones, so nothing the spec or the brief states changes.

## Decisions (recorded in PROGRESS.md › Decisions log)

- **D1 Output contract.** `MacroOutlook` keeps the brief's fields (`as_of`, `regime_summary`, `growth`, `inflation`, `policy`, `credit`, `risks`, `asset_views`, `sector_tilts`, `risk_appetite`, `evidence`). Additions: (a) `AssetView.evidence_ids` (default empty, like `Signal`): an asset view is then a *claim*, so the framework's citation check requires each view to cite what it rests on; (b) `StressOverride{explanation, evidence_ids (≥ 1)}` and `MacroOutlook.stress_override: StressOverride | None = None`, the brief's "unless justified": the only way a risk appetite above the cap survives a stress flag. Rejected: a subclass (`MacroOutlook` is used by `FundState` and has no other producer, so a subclass adds a type for nothing); free-text justification inside `regime_summary` (cannot be checked).
- **D2 The consistency validator (the brief's acceptance criterion).** *Stressed* = the day's `RegimeState.stress_flag` is set, **or the regime could not be computed** (fail safe: an unknown regime is treated as stressed). `stress_problems(outlook, stressed, cap, justifiers)`: when stressed, `risk_appetite <= stress_risk_appetite_cap` (0.5, `agents.macro`; slack 1e-9) unless `stress_override` cites at least one *justifier*: a data item of the prefetch other than the regime's own item (`news:`, `macro:`, `xasset:<ETF>:`, `evt:macro:` items; never `regime:`, a `gap:` or a coverage/none item). An override that cites no justifier, or one given while not stressed, is a problem. It runs in `check_output` (repair turn; problems left make the run `low_quality`) and again in `finalize`, which **enforces** it: an invalid or needless override is dropped; an unjustified risk appetite above the cap under stress is lowered to the cap. So every outlook that leaves the agent obeys the rule.
- **D3 Other checks.** `check_output`: `as_of` is the decision day; each narrative field (`regime_summary`, `growth`, `inflation`, `policy`, `credit`) cites at least one evidence item inline; `regime_summary` cites the regime item (or its `gap:` item) and names the day's vol regime and trend regime labels, and the stress flag when it is on; every sentence that states a number has a tag (narratives, risks, the override); each asset view names an ETF of the macro ETF universe (`agents.macro.etf_universe`), at most once, with a horizon in [`min_horizon_days`, `max_horizon_days`] (5..126 sessions: "weeks–months", spec §8); sector tilt keys are sectors of the universe's members known at the as-of (matched ignoring case). `check_evidence`: every number is stated by an item cited in the same sentence (Stage 29's `grounding_problems`, risks and the override included).
- **D4 Evidence and ids.** `regime:<day>:market` (Stage 30's `regime_item`, unchanged: one regime text in every agent); `macro:<SERIES>:<day>` (one dashboard series) and `macro:real_rate_10y:<day>` (DGS10 minus core PCE YoY, Stage 10's `real_rate`); `news:<article_id>` (market news, Stage 11's `to_evidence`) and `mnews:<day>:<N>d` (coverage: how many, the window, more exist); `xasset:<ETF>:<day>` (one ETF's moves) and `xasset:<day>:coverage` (what is missing or blocked); `evt:macro:<event_id>` (a macro event ahead or just past) and `evt:macro:<day>:none:<N>d`; `gap:macro:<day>:<tool>`. Computed items are timed one microsecond before the cutoff; articles carry their own time. Dates are New York dates.
- **D5 Tools** (`atlas.agents.tools.macro_tools`, `MACRO_TOOLS`, brief order): `get_regime_state()`; `get_macro_dashboard(series?)` (default: the configured dashboard; else up to `max_tool_items` catalog series); `get_market_news(lookback_days?)` (≤ `max_news_lookback_days`); `get_cross_asset_moves(symbols?)` (default: the ETF universe; else up to `max_tool_items` symbols); `get_event_calendar(horizon_days?)` (≤ `max_events_horizon_days`). `prefetch` runs all five at their defaults; the arguments let the model look further. An unknown series or symbol is a `DataError` (an error text for the model, never a failed run).
- **D6 Dashboard transforms.** `agents.macro.dashboard` maps each series to a kind: `level` (value; its change since 1, 3 and 12 months earlier, `change_months`; the z-score of the level, Stage 10's `zscore` over `zscore_window_years`), `growth` (the index level, YoY %, 3-month annualised %, the z-score of the YoY), `change` (the latest period change, its 3-period average, the z-score of the period change: payrolls). Each item states the observation date and when that value was first published (its vintage's `available_at`, New York date). The 10-year real rate is DGS10 minus core PCE YoY. No observation in the window → the item says so (the ICE BofA spreads exist only from 2023-10-31: FRED keeps 3 years).
- **D7 Cross-asset moves.** Per ETF: simple total returns (adjusted closes, `DataView.prices`) over `cross_asset_windows` (5, 21, 63 sessions = 1w/1m/3m) to the last known bar, and the 21-session realised vol annualised (`quant.features.sessions_per_year`). A window longer than the ETF's history is n/a.
- **D8 Market news.** `DataView.market_news` (untagged or `SPY`/`QQQ`-tagged), last `news_lookback_days` (3) calendar days, newest first, at most `news_limit` (40).
- **D9 Event calendar.** Macro events (FOMC, CPI, NFP) known at the cutoff: the ones ahead within `events_horizon_days` (14, the brief's 2 weeks) and the ones of the last `recent_event_days` (7) that already happened (an unscheduled FOMC decision the evening before matters). New `past_macro_events` (Stage 12 `pit.py`), `Events.past_macro`, `DataView.past_macro_events(days)`; `DataView.macro_catalog` (the static series catalog, for labels). Deliberate extensions of Stage 10/12/13 files (recorded as deviations).
- **D10 Regime resolution.** The fund graph computes the regime first (spec §5 step 3): `inputs["regime"]` (a `RegimeState` of the decision day) is used as given (Stage 30's `given_regime`); without it the agent computes `regime_at(view)` **once per run** (its `run` puts it into the inputs; on the real lake it costs ~15 s). A `DataError` from it → the `gap:` item and the run is *stressed* (D2).
- **D11 Low quality.** `MacroOutlook` has no confidence, so the framework's cap does nothing to it. New `BaseAgent.cap_low_quality(ctx, output, cap)` hook (default: Stage 26's `cap_confidence`, so every other agent is unchanged); the macro economist caps each asset view's conviction at `low_quality_confidence_cap` and the risk appetite at `low_quality_risk_appetite_cap` (0.5, neutral).
- **D12 `evidence` list.** `finalize` sets `evidence` to the model's list followed by every id the outlook cites elsewhere (tags, asset views, the override), in first-seen order, without repeats, keeping only ids the run showed: a consumer gets the complete list.
- **D13 Cache (brief: once per as_of for all consumers).** `MacroOutlookCache(agent, size)`: `get(view, memory=None)` returns the day's `AgentOutput[MacroOutlook]`; the first caller runs the agent, concurrent and later callers of the same decision as-of get the same object (a per-key lock: one LLM run per as-of even from parallel graph branches). A failed run is cached as its error (every consumer of that day gets it; no repeated spend); `invalidate(as_of)` forgets one day. Keyed by the decision cutoff; a view with another config than the cached run raises `ConfigError`. Bounded LRU (`cache_size` 8). Across processes the LLM cache (Stage 25) replays the same answer.
- **D14 Defaults** (`config/fund.yaml › agents.macro`): the dashboard (22 series), `change_months` (1, 3, 12), `cross_asset_windows` (5, 21, 63), `vol_window` 21, `etf_universe` macro_etfs, `news_lookback_days` 3, `news_limit` 40, `max_news_lookback_days` 14, `events_horizon_days` 14, `max_events_horizon_days` 60, `recent_event_days` 7, `stress_risk_appetite_cap` 0.5, `low_quality_risk_appetite_cap` 0.5, `min_horizon_days` 5, `max_horizon_days` 126, `max_tool_items` 10, `cache_size` 8.
- **D15 Recorded fixture (brief).** As of 2020-03-16 (the Monday after the Fed's Sunday cut to zero; COVID crash). The regime is `regime_at` on the main lake → `regime.json`, passed as `inputs["regime"]` (Stage 30's way: breadth needs every member's prices since 2015, ~17 MB). Slice: macro observations of the dashboard series since 2008, `macro_events`, `macro_series`, the 30 ETFs' prices and actions since 2019-06, SPY/QQQ-tagged news since 2020-03-06, `instruments`, `index_membership`. Steps `regime` → `fixture` → `compare` (prefetch on the main lake vs the slice, item by item) → `live` (deep tier) → `export`. **Pre-registered before recording:** "low risk appetite" means `risk_appetite <= 0.3`.

## Tasks (execute in order; tick only after the task's tests have run and passed in this chat)

### Task 1 — Output contract (D1)
- Files: modify `src/atlas/core/types/research.py`, `src/atlas/core/types/__init__.py` · tests `tests/unit/core/types/test_types_macro.py`, the round-trip samples
- [x] Failing tests: `AssetView.evidence_ids` (default empty, a claim for the citation check); `StressOverride` needs an explanation and ≥ 1 id; `MacroOutlook.stress_override` optional; JSON round trip; exports
- [x] Run → FAIL · implement · run → PASS

### Task 2 — Past macro events and the catalog through `DataView` (D9)
- Files: modify `src/atlas/data/events/pit.py`, `src/atlas/data/view.py` · tests `tests/unit/data/events/test_past_macro_events.py`, the DataView API test
- [x] Failing tests: macro events that happened before the cutoff within `days`, newest first; a withdrawn meeting never shows; a future event never shows; company events never show; `DataView.past_macro_events` guarded and cached; `DataView.macro_catalog`
- [x] Run → FAIL · implement · run → PASS

### Task 3 — Config `agents.macro` (D14)
- Files: modify `src/atlas/core/config.py`, `config/fund.yaml` · test `tests/unit/agents/research/test_macro_config.py`
- [x] Failing tests: defaults; bounds (windows ascending and positive, caps in [0, 1], `min_horizon_days <= max_horizon_days`, defaults within maxima, dashboard kinds valid, non-empty); `fund.yaml` equals the defaults; every key commented
- [x] Run → FAIL · implement · run → PASS

### Task 4 — Test world
- Files: create `tests/unit/agents/research/macro_world.py`, extend `conftest.py` · test `test_macro_world.py`
- [x] A clean lake as of 2020-03-16 08:00 NY: FRED rows of the dashboard series with release-time availability and a revision; the 30 ETFs' bars (a crash in the last weeks; XLC starting late); SPY-tagged and untagged market news and a stock's news; macro events (past, ahead, withdrawn); instruments with sectors and membership. A dirty copy adds rows known only after the cutoff.
- [x] Smoke test: the world builds and `DataView` reads it

### Task 5 — `get_regime_state`, `get_macro_dashboard`
- Files: create `src/atlas/agents/tools/macro_tools.py` · test `tests/unit/agents/research/test_macro_tools.py`
- [x] Failing tests: regime item = Stage 30's; given regime used, a regime of another day refused; dashboard items per kind hand-computed (changes, YoY, 3m annualised, z-scores, first-published date, revision), missing series text, real rate, extra series by argument, unknown series → `DataError`
- [x] Run → FAIL · implement · run → PASS

### Task 6 — `get_market_news`, `get_cross_asset_moves`, `get_event_calendar`, `prefetch`, the `Tool`s
- Files: modify `macro_tools.py`, `src/atlas/agents/tools/__init__.py` docstring · tests `test_macro_tools.py`, `test_macro_tools_pit.py`
- [x] Failing tests: market news newest first, capped, coverage; ETF returns and vol hand-computed, late-starting ETF n/a, blocked ETF in coverage, extra symbols; events ahead and recent, none item, horizon argument bound; prefetch order and `gap:` items; justifiers; five `Tool`s (names, args, version 1); point in time: dirty lake gives exactly the clean lake's evidence, every item before the cutoff
- [x] Run → FAIL · implement · run → PASS

### Task 7 — The validator, the prompt, `MacroEconomist`, the low-quality hook
- Files: modify `src/atlas/agents/base.py` (hook); create `src/atlas/agents/prompts/macro_economist.j2`, `src/atlas/agents/research/macro.py`; modify `src/atlas/agents/research/__init__.py` · tests `tests/unit/agents/research/test_macro.py` (the brief's Verify file), golden `golden/macro_economist_prompt.txt`, framework hook test
- [x] Failing tests: `stress_problems` (not stressed; stressed under/at/above the cap; override valid/invalid/needless; unknown regime = stressed); FakeLLM runs: golden prompt, every prefetched item in it, the five tools offered, the regime computed once; a cited, consistent outlook is `ok`; a stressed outlook above the cap gets the repair turn, repaired passes, unrepaired is `low_quality` and lowered to the cap; a justified override keeps its value; an override citing the regime item does not count; other checks (D3); low-quality caps (D11); `evidence` normalised (D12)
- [x] Run → FAIL · implement · run → PASS

### Task 8 — `MacroOutlookCache` (D13)
- Files: modify `macro.py` · tests in `test_macro.py`
- [x] Failing tests: one run per as-of for many consumers (also from threads), different days run separately, failure cached and re-raised, `invalidate`, LRU bound, other config refused
- [x] Run → FAIL · implement · run → PASS

### Task 9 — Recorded live fixture (D15)
- Files: create `Planning/stages/stage-33-macro-economist/artifacts/record_fixture.py`, `tests/fixtures/recorded/stage-33-macro-2020-03-16/` (`lake/`, `regime.json`, `llm_cache.jsonl`, `expected_report.json`, `run.json`, `README.md`), `tests/unit/agents/research/recorded_macro.py`, `tests/unit/agents/research/test_macro_economist_live.py` (marker `llm`)
- [x] Steps `regime` → `fixture` → `compare` (equal) → `live` → `export`
- [x] Failing replay test in `test_macro.py`: no keys, `replay_only`, the recorded outlook equals `expected_report.json`, citations ok, valid, risk appetite ≤ 0.3, cost 0
- [x] Live test run once with the key (`-m llm -s`), output saved

### Task 10 — Docs and real-lake check
- Files: modify `docs/agents.md` ("The macro economist"), `docs/data-limitations.md`; fix the stage numbers in `orchestration/state.py`'s docstring
- [x] Docs tests green
- [x] Prefetch on the main lake (read only) for several days (2020-03-16, 2022-06-15, 2024-05-01, an early day), output saved and read ([real-lake-check.txt](artifacts/real-lake-check.txt))

### Task 11 — Verification, audit, records, git
- [x] Brief Verify, `uv run pytest -q`, `make check`, `make test-integration`, coverage of the new modules, mutation testing (survivors classified)
- [x] Self-audit (`artifacts/audit-report.md`): every brief line against evidence, point in time, fail-safe paths, units, Rule 8 corners; fix findings test-first
- [x] `verification.md`, `worklog.md`, `PROGRESS.md` (status, handoff, Decisions log, Backlog)
- [ ] Commit `stage-33: Macro economist agent`, merge into `main`, re-run on the merged result, push, CI on the pushed commit
