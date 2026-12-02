# Stage 33 — audit report (self-audit, plan.md Task 11; parts 4–8, 2026-11-30/12-01)

The audit read the stage's code and tests against the brief, the plan's decisions D1–D16 and the
project rules, looking for defects, untested paths and cut corners (Rule 8). Findings were fixed
test-first: the test was shown red before the fix and green after.

## What was read
- Code: `src/atlas/agents/research/macro.py`, `src/atlas/agents/tools/macro_tools.py`, the
  prompt `src/atlas/agents/prompts/macro_economist.j2` (v2), the `MacroOutlook`/`AssetView`/
  `StressOverride` types, `BaseAgent.cap_low_quality`, `past_macro_events` and the two new
  `DataView` methods, `agents.macro` and the D16 LLM settings in `core/config.py`, the gateway's
  per-tier limits.
- Tests: `test_macro.py` (the brief's Verify file), `test_macro_tools.py`,
  `test_macro_tools_pit.py`, `test_macro_config.py`, `test_macro_world.py`, `macro_world.py`,
  `recorded_macro.py`, `test_macro_economist_live.py` (was `test_macro_live.py`, A8); the recorded fixture
  `tests/fixtures/recorded/stage-33-macro-2020-03-16/`.
- Evidence: the fixture steps (`artifacts/fixture/`), the live tests (`live-test-1.txt`,
  `live-test-2.txt`), the real-lake check (`real-lake-check.txt`), coverage (`coverage.txt`,
  `coverage-after-a4-a6.txt`), mutation testing (`mutation/`).

## The brief, line by line
| Brief line | Where | Evidence |
|---|---|---|
| Tool `get_regime_state` (Stage 21) | `macro_tools.regime_evidence`, `GET_REGIME_STATE` | `test_the_regime_item_is_stage_30s`, `test_a_regime_of_another_day_is_refused`, `test_without_a_regime_it_is_computed_and_its_error_passes` |
| Tool `get_macro_dashboard` (key series, transforms, z-scores) | `macro_dashboard` (22 series; level/growth/change kinds; the real rate) | hand-computed: `test_a_level_series_…`, `test_a_growth_series_…`, `test_a_change_series_…`, `test_the_revised_value_and_both_publication_dates`, `test_the_real_rate_is_dgs10_minus_core_pce_yoy`; missing data: A5 tests |
| Tool `get_market_news` (macro headlines) | `market_news` (untagged or SPY/QQQ-tagged, newest first, capped) | `test_market_news_newest_first_with_a_coverage_item`, `…_lookback_and_limit`, `test_no_market_news_says_so` |
| Tool `get_cross_asset_moves` (ETF returns 1w/1m/3m) | `cross_asset_moves` (5/21/63 sessions, 21-session vol) | `test_etf_returns_and_vol_are_hand_computed`, `test_a_late_starting_etf_has_no_3_month_return`, `test_the_blocked_etf_is_named_in_the_coverage_item`, A5 tests |
| Tool `get_event_calendar` (FOMC/CPI/NFP next 2 weeks) | `event_calendar` (14 days ahead; plus the last 7 days already past, D9) | `test_events_just_past_then_a_none_item_for_the_horizon`, `test_events_ahead_within_a_longer_horizon`, `test_past_macro_events.py` |
| Output `MacroOutlook{…}` with every listed field | `core/types/research.py` (D1 adds optional `evidence_ids`, `stress_override`) | `test_types_macro.py`, the round-trip samples, A1 (checkpoint sample) |
| Validator: stress flag set → `risk_appetite` ≤ 0.5 unless justified | `stress_problems` (repair turn, `low_quality`), `finalize_with_evidence` (enforced) | `test_stressed_*`, `test_an_override_*`, `test_every_outlook_that_leaves_the_agent_obeys_the_rule` (36 cases), A4 |
| Cached once per as_of for all consumers | `MacroOutlookCache` | `test_one_run_per_as_of_for_every_consumer`, `test_parallel_consumers_of_one_day_share_one_run`, failure/traceback (A3), `invalidate`, LRU, other config refused |
| Acceptance: valid outlook offline | FakeLLM runs and the keyless replay | `test_a_cited_consistent_outlook_is_ok`, `test_the_recorded_2020_03_16_run_replays_offline` |
| Acceptance: the validator works | as above | the validator tests above |
| Acceptance: 2020-03-16 fixture shows low risk appetite, recorded as Stage 29's | `tests/fixtures/recorded/stage-33-macro-2020-03-16/` (exported cache + lake slice) | recorded live, status `ok`, risk appetite 0.25 ≤ 0.3 (pre-registered); replay test asserts it offline with no key |

## Plan decisions against the code
- D1–D15 are implemented as written (each has its tests; plan.md lists them). D16 (per-tier LLM
  limits) and prompt v2 were added in part 4 with reasons in the worklog; neither changes a
  quick-tier request, and the Stage 29–32 recorded replays stayed green.
- D2's fail-safe holds: an unknown regime counts as stressed (`test_an_unknown_regime_counts_as_stressed`,
  `test_a_regime_that_cannot_be_computed_is_a_gap_and_the_run_is_stressed`).
- D13: one LLM run per decision as-of even under parallel consumers; a failed run is cached and
  re-raised with its own traceback (A3).

## Point in time
- Every tool reads through `DataView`. `test_macro_tools_pit.py`: the dirty lake (rows known only
  after the cutoff) gives exactly the clean lake's evidence; tool arguments cannot reach past the
  cutoff; every item is known before the cutoff; the later rows do show at a later as-of.
- Dashboard values are the vintages known at the cutoff, with the first-published date stated
  (`test_the_revised_value_and_both_publication_dates`).
- The fixture's lake slice goes through the same `pit_filter`; `compare` matched the main lake
  item by item (99 of 99).
- Known, documented limits (not look-ahead): sectors are today's GICS sectors of the members;
  the ICE BofA spreads only exist from 2023-10-31 in FRED (stated as missing before that);
  `docs/data-limitations.md` Macro item 8.

## Fail-safe and honesty
- Missing data is written as "n/a" / "left out" / "no value known", never guessed (A5: blocked
  series, too short a history, a late ETF, a missing bar, non-finite values, an event without a
  time).
- A tool error becomes a `gap:` item, never a failed run; an unknown regime makes the run stressed.
- Low quality caps convictions and the risk appetite at neutral (D11); the stress rule is enforced
  on every outlook that leaves the agent, also when the low-quality cap does not act (A4).
- A config naming an unknown universe is refused when it loads (A6).

## Units and floats
- `risk_appetite` ∈ [0, 1], sector tilts ∈ [−1, 1], convictions ∈ [0, 1] (types). Tool texts
  write returns and YoY as percent (`fmt_pct`: 3.0 = 3%) and each FRED series in its own units
  (stated in its catalog description); this is text for the model, not a weight or return in code.
- The stress cap is compared with a 1e-9 slack (`RISK_SLACK`), so 0.5 computed as a float sum is
  not a false problem.

## Findings
| # | Kind | Finding | Fix | Evidence |
|---|---|---|---|---|
| A1 | coverage gap | the checkpoint round-trip sample held no `stress_override` and no `AssetView.evidence_ids` | sample extended | `test_every_state_value_round_trips_through_the_serializer` |
| A2 | defect | regime labels matched as word starts ("higher" named HIGH), so D3's label check could pass without the label | whole words | `test_a_label_counts_only_as_a_whole_word` (red 3, green) |
| A3 | defect | the cache re-raised one exception object, so its traceback grew with every consumer | each consumer gets the run's own traceback | `test_each_consumer_of_a_failed_day_gets_the_original_traceback` (red, green) |
| A4 | coverage gap | `finalize_with_evidence`'s stress enforcement was never the guard that acted | test with the low-quality cap at 1 | `test_the_stress_rule_alone_lowers_an_unjustified_risk_appetite` (fails with the line disabled) |
| A5 | coverage gaps | missing-data and fail-safe lines untested | 9 tests through the real code | `test_macro_tools.py` "missing data and fail-safe paths" |
| A6 | defect | `agents.macro.etf_universe`/`sector_universe` not checked at load; an unknown name failed mid-run | `AtlasConfig._check_macro_universes`; one `macro_etfs` helper | `test_the_universes_it_names_must_exist_when_the_config_loads` (red 3, green), `test_a_universe_file_without_the_macro_etfs_is_refused_at_load` |
| A7 | coverage gaps | mutation testing: 92 surviving mutants were test gaps (settings reaching the transforms, stale values, edges, texts the model reads) | 22 tests | [mutation/mutation-summary.md](mutation/mutation-summary.md) |
| A8 | defect (found by CI) | the new `tests/unit/agents/research/test_macro_live.py` had the same basename as Stage 10's `tests/unit/data/macro/test_macro_live.py`; the test folders have no `__init__.py`, so any one process collecting both failed (`import file mismatch`: CI run 46382905435 on `ee49548`, `make check` 6434 passed, 1 error; the full serial suite would have failed too) | file renamed `test_macro_economist_live.py`; a layout guard against any repeated test file name | `tests/unit/test_package_layout.py::test_test_file_names_are_unique` (red: named the two files; green after the rename), [ci-46382905435-failed.log](ci-46382905435-failed.log); CI run 46403171919 on `69ce4b5` success |

Other observations, not defects of this stage:
- The first live test's flagged sentence could not be classified because Stage 29's shared
  `quote` helper cuts sentences; the live test now prints every text in full (run 2 read in full,
  all correct). The shared helper is a Backlog item.
- `quant.risk_model.factor_model.etf.universe` (Stage 19) is not checked at load either (Backlog).
- D16 raised a provisional Stage 24 hard cap (`per_agent_call_max_tokens` 8000 → 32000); quick
  calls keep 8000. Recorded for the owner.

## Coverage and mutation
- Coverage after A4–A6: `agents/research/macro.py` 100%, `agents/tools/macro_tools.py` 100% ([coverage-after-a4-a6.txt](coverage-after-a4-a6.txt)); the part 6–7 tests add no code.
- Mutation testing: 1,218 of 1,245 mutants killed (97.8%); the 27 left are equivalent (20) or equivalent in practice (7), each with its reason ([mutation/mutation-summary.md](mutation/mutation-summary.md)). The 92 survivors killed by new tests were test gaps, not code defects (A7 below); one of them showed the A3 test did not check the run's own frames, now it does.

## Residual risk
- The model's macro judgement is checked for form, grounding and the stress rule, not for being
  right; its value shows only in later stages' scoring (Stage 53).
- Event calendar covers FOMC, CPI and payrolls only (the brief's list); other releases (GDP, PCE,
  ISM) are not shown (Backlog).
- Spreads before 2023-10-31 are missing in FRED: older outlooks see no credit-spread level.
