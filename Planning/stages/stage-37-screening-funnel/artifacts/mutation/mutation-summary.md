# Stage 37 — mutation testing of `src/atlas/portfolio/screening.py` (part 3, 2026-12-07)

**Result: 823 of 859 mutants detected (95.8%). The 36 left are equivalent, each with its reason below; every killable mutant is detected.** Reading the survivors found no production defect. It found test gaps, closed by 18 new tests and one strengthened test (listed below), among them three real boundaries: a `review_due` exactly on the day, a market adjustment with exactly `move_min_names` names, and yesterday's burst in the news baseline. The audit's production defects (A1–A5, A7) were found by reading and by the full suite, before mutation ran.

## Setup
- mutmut 3.8.1, run from `$TMPDIR/s36/mutlib` (installed `--no-deps` in Stage 36) with the worktree's venv Python, on a `git archive` copy of `d379d60` ([mutated-commit.txt](mutated-commit.txt)), with [mutmut-setup.cfg](mutmut-setup.cfg) as `setup.cfg` ([run.sh](run.sh)). Mutated: `src/atlas/portfolio/screening.py` (the whole file). Tests: `tests/unit/portfolio`.
- Plain-process re-runs with [classify.sh](classify.sh) (one process per mutant, `MUTANT_UNDER_TEST`, no fork), validated on two mutants first ([classify-validate.txt](classify-validate.txt)): one mutmut killed (exit 1), one equivalent survivor (exit 0).
- `git diff d379d60 -- src config` is empty at the time of the re-runs: the mutants are those of the final code; only tests changed.

## History
1. **mutmut run** on `d379d60` ([mutmut-run.txt](mutmut-run.txt), [mutmut-run.txt.results](mutmut-run.txt.results)): 859 mutants, **738 killed, 2 timeout, 119 survived, 0 suspicious** (4.3 mutants/s). The two timeouts are `capacity` loops made endless (`n = 1`, `n -= 1` in the upward loop): detected. The 119 survivors' and the timeouts' diffs: [survivor-diffs.txt](survivor-diffs.txt).
2. **Tests written** for every survivor read as killable (below), then the 121 re-run in plain processes against them ([round2-list.txt](round2-list.txt), [classify-2.txt](classify-2.txt)): **82 killed, 37 survived**; the two timeout mutants loop forever in a plain process (no timeout there) and were stopped, so they stay "detected by timeout".
3. Of the 37, `screen` m24 (`counts.get(None, 0) + 1`, every holding source counted 1) was killable: the world had one name per holding source. One more test → **killed** ([classify-3.txt](classify-3.txt)). The 36 others are equivalent.

## Final count
| | mutants |
|---|---|
| killed by mutmut | 738 |
| timeout (detected) | 2 |
| killed by the part-3 tests (plain processes) | 83 |
| **detected** | **823 (95.8%)** |
| equivalent | 36 |

## The 36 equivalent mutants
| function | mutants | why the result cannot change |
|---|---|---|
| `capacity` | 7, 12, 14, 16, 20, 22, 23, 25, 27, 28, 29 | The upward loop (`(n + 1) x cost <= budget + 1e-9`) settles on the answer from any start below or at it, and the downward guard corrects any start above it: the initial `floor(budget / cost)` (m12: `x` for `/`), a step of 2 (m20), `n - 1` in the test (m14) and `<` for `<=` (m16, the 1e-9 slack covers exact quotients) all end on the same n; `budget < 0` for `<= 0` (m7) gives 0 either way. The downward loop itself (m22, m23, m25, m27–m29) is unreachable within the config bounds: a float quotient of a budget ≤ 1000 USD is off by ~1e-13, far below the 1e-9 slack. It is kept as a guard (the contract also refuses a queue over its budget). |
| `rotation_reasons` | 26 | `-(age or 1)` for `-(age or 0)`: only an age of 0 differs, and an age-0 holding is never stale (the floor is ≥ 1). |
| `_sessions_since` | 1, 2 | `day < last` for `day <= last`: on `day == last` the session range is empty, 0 either way; `return 1` sits behind a guard `holding_reasons` never reaches (it drops `last >= day` first). |
| `alpha_reasons` | 17, 20, 23, 63 | `strict=` on a zip of a frame's column and its own index (equal lengths); `min(..., 2.0)` for `min(..., 1.0)`: the score 2·\|pct − 0.5\| < 1 always. |
| `earnings_reasons` | 3, 27, 30, 35 | `view.events(None, ...)` reads all names, but the rows are filtered by `names` right after; `strict=` on two columns of one frame. |
| `move_z` | 1, 2, 11, 13, 17, 27, 28, 46, 49 | Two rows give an empty result either way (one history row has no sample std; `move_min_obs` ≥ 2); `.where(..., None)` / `.where(...)` give NaN that `fillna(0.0)` turns back into 0; `skipna=True` is the default; the market series is never NaN (`where` sets 0 below the name count; a row with enough names has a median), so `fillna(None/1.0)` never fills; `std >= 0` lets a zero std through to `z = ±inf/NaN`, which `isfinite` drops; `astype(None)` of a float64 series is float64. |
| `news_spikes` | 3 | `to_numpy(dtype=None)` gives int64 counts; the mean and z are computed in float either way. |
| `screen` | 3, 177, 178, 179 | `TradingCalendar(config=None)`: the view's calendar config differs from the default only in its start/end bounds, which no date of a screen reaches; `model_dump(mode=None/"XXjsonXX"/"JSON")` gives date objects that the audit log serialises to the same ISO strings (the payload test reads the queue back equal). |

## Tests added from the survivors (all pass on the final code)
- `test_screening_sources.py`: `test_the_nearest_earnings_date_counts_and_dates_outside_the_window_do_not` (also the horizons asked of the view, window 10 and 0), `test_one_row_of_returns_gives_no_z` (and its dtype), `test_no_known_returns_give_no_moves` (and the window asked), `test_a_review_due_on_the_day_itself_is_due`, `test_one_name_a_side_and_none_when_the_decile_rounds_to_zero`, `test_exactly_move_min_names_names_are_market_adjusted`, `test_a_name_without_a_return_does_not_cancel_the_market_move`, `test_yesterday_s_burst_is_part_of_the_baseline`.
- `test_screening_cost.py`: `test_runs_are_ordered_by_their_newest_call_whatever_the_write_order`, `test_the_billing_day_message_is_whole`, `test_a_zero_ledger_average_is_logged`.
- `test_screening.py`: `test_the_audit_event_counts_every_source`, `test_the_audit_event_counts_several_names_of_one_holding_source`, `test_the_screen_logs_its_counts_and_its_warnings`, `test_an_alpha_model_is_given_the_screen_s_view`, `test_merge_keeps_the_first_of_two_equal_scores`; `test_skipped_sources_are_kept_in_source_order_once` strengthened (UNUSUAL_MOVE added: its source order differs from the alphabetical one).
