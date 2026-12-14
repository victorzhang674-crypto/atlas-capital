# Stage 39 — mutation testing of `systematic.py` and `statarb.py` (parts 6–7, 2026-12-13/14)

**Result: 1,997 of 2,072 mutants detected (96.4%). The 75 left are equivalent, each with its reason below; every killable mutant is detected.** Reading the survivors found one missing input check, A9: `sector_quotas` accepted a negative cap and returned a negative quota. Production never passes one. It was fixed test-first, and `sector_quotas` was mutated again on the final code. Everything else the survivors found was a test gap, closed by new tests. It also found an oddity, recorded in the Backlog: a pair's stored `intercept` depends on where the replay's history starts. Nothing reads it.

## Setup
- mutmut 3.8.1, run from `/tmp/claude-501/s38/mutlib` (installed `--no-deps`) with the worktree's venv Python, with [mutmut-setup.cfg](mutmut-setup.cfg) as `setup.cfg`. Only the two Stage 39 modules were run; mutmut's "not checked" are the other pods modules, outside the filter.
  - **Run 1** ([run.sh](run.sh)) on a copy of commit `63d3142` ([mutated-commit.txt](mutated-commit.txt), [mutated-files.sha256](mutated-files.sha256)): both modules.
  - **Run 2** ([run-sector-quotas.sh](run-sector-quotas.sh)) on a copy of the final tree after A9 ([mutated-commit-part7.txt](mutated-commit-part7.txt), [mutated-files-part7.sha256](mutated-files-part7.sha256)): `sector_quotas` only, the one function A9 changed. Its mutants replace run 1's `sector_quotas` mutants in the count.
- Apart from A9 in `sector_quotas`, both modules are unchanged since `63d3142`: `statarb.py`'s sha256 is the same in both hash files, and `git diff 63d3142 -- src/atlas/agents/pods/systematic.py` is the A9 hunk alone. So every other function's mutants are those of the final code.
- Plain-process re-runs with [classify.sh](classify.sh): one process per mutant, `MUTANT_UNDER_TEST`, no fork (mutmut's forked workers end with SIGTRAP on this Mac). Validated first ([classify-validate.txt](classify-validate.txt)), with the whole pods folder: a mutant mutmut killed exits 1, a part-6 "killable" exits 1, a mutant judged equivalent exits 0 with all 403 tests passing.
- Before each round the test files were copied into the mutant copy and checked identical with `diff` (`test_p7_*_cal.py` are copies of the final edges files under other names, so the main re-run's files stayed untouched while it ran).

## History
1. **Run 1** on `63d3142` (part 6; [mutmut-run.txt](mutmut-run.txt), [results](mutmut-run.txt.results)): 2,068 mutants, **1,804 killed, 12 timeout (detected), 252 survived, 0 suspicious**. Diffs of the 252: [survivor-diffs.txt](survivor-diffs.txt).
2. **Triage** (part 6, [triage-part6.md](triage-part6.md)): 174 judged killable, 78 equivalent. 41 tests written for the 174, in `tests/unit/agents/pods/test_systematic_edges.py` and `test_statarb_edges.py`.
3. **Second reading of the 78 equivalence reasons** (part 7), each against its diff and the code. Six were wrong:
   - `journal_ic_history` m2, `SystematicFactorPod._ic_stats` m32 and `StatArbPod.draft` m12 build the calendar from the default config instead of the run's. A view takes its own `calendar`, so a test gives the view the full calendar and its config a narrower one. The real code then refuses a date outside the run's calendar; the mutants (default 2000–2030) do not.
   - `StatArbPod._replay` m10 reads `formation + len(sessions) + 1` return rows instead of `- 1`. The windows sit at the same dates (they are relative to the row index `k`), but `log_price_panel` cumulates log returns from the first fetched row. Two more rows shift every name's log prices by a constant: hedge ratio, z-score and p-value stay the same, but each pair's stored `intercept` moves, and the pair book is a public output.
   - `StatArbPod._details` m47 reads `book.formed.isoformat()` without the `None` check. Nothing refuses a `PairBook` with a `day` and no `formed`, and `set_pair_book` takes one: the real code reports `formed` None, the mutant fails.
   - `sector_quotas` m35 (`and` for `or`) showed that `caps` were unchecked. A negative cap gave a negative quota, and the mutant then divides by zero on all-zero counts. Fixed as A9 (a negative cap is refused); the mutant (m39 in run 2) is then equivalent.

   Five tests added for the first five, plus A9's test. Each passes on the final code and fails on its mutant: [classify-part7.txt](classify-part7.txt).
4. **Re-run** of the 252 against the part-6 tests, plain processes ([classify-rerun.txt](classify-rerun.txt)). Both edges files ran for every mutant, the mutant's own module's file first. Each survivor had already passed the whole old pods suite in run 1, so only the new tests can kill it. Result: **170 killed, 82 survive**, checked by script against the triage. Four of the 174 "killable" survived:
   - `select_book` m5 and `merge_ic` m13 (`astype(None)` for `astype("float64")`) are equivalent: pandas 3.1.0 resolves dtype `None` to float64 (same values, dtypes and errors on int, bool, numeric-string, `None`-holding and float32 frames).
   - `SystematicFactorPod.draft` m5 (`XX…XX` in the settings-mismatch message): the test matched a substring and now matches the whole message. Killed (classify-part7.txt).
   - `_test_pvalue` m5 (`cy is None and cx is None`): on a two-name panel the mutant's `None` index gives an array shape `coint_pvalue` answers with NaN. On a one-name panel it returns 0.0. The retest test adds that case; killed (classify-part7.txt).
5. **Last round** ([classify-equivalent-part7.txt](classify-equivalent-part7.txt), [script](classify-equivalent-part7.sh)): the 75 equivalents of run 1 ([equivalent-list.txt](equivalent-list.txt)) against the part-7 tests. **All 75 survive.**
6. **Run 2** (`sector_quotas` on the final code; [mutmut-run-sector-quotas.txt](mutmut-run-sector-quotas.txt), [results](mutmut-run-sector-quotas.txt.results)): 88 mutants, **81 killed, 6 timeout, 1 survived**. The survivor, m39, is run 1's m35, equivalent now that caps are checked.

## Final count
| | mutants |
|---|---|
| Run 1, every function but `sector_quotas`: killed by mutmut | 1,731 |
| Run 1, every function but `sector_quotas`: timeout (detected) | 6 |
| Run 1 survivors killed by the part-6 tests (step 4; 170 less the 4 `sector_quotas` ones) | 166 |
| Run 1 survivors killed by the part-7 tests (steps 3–4) | 7 |
| Run 2, `sector_quotas`: killed + timeout | 81 + 6 |
| **detected** | **1,997 of 2,072 (96.4%)** |
| equivalent (74 of run 1 + `sector_quotas` m39 of run 2) | 75 |

## The 75 equivalent mutants
Each reason was checked against the mutant's diff and the code it changes. Mutant numbers are run 1's, except `sector_quotas` (run 2).

| function | mutants | why the result cannot change |
|---|---|---|
| `_pick_side` | 25, 29, 30, 41, 44, 45 | `zip(..., strict=None / False / omitted)` for `strict=True`: the zipped arrays are columns of one frame, the same length. |
| `select_book` | 106, 109, 112, 117, 120, 123 | the same `zip` mutants over `frame.index` and its columns. |
| `SignalJournal.to_dict` | 11, 14, 15, 18, 21, 22 | the same `zip` mutants; a frame's columns and a row of its array, and its index and its rows, have the same length. |
| `SystematicFactorPod.draft` | 72, 75, 81, 86, 89, 95 | the same `zip` mutants over the model frame's index and columns. |
| `_pick_side` | 2, 8, 14 | `to_numpy(dtype=None)` for `"float64"`: the only production caller, `select_book`, casts the alpha frame to float64 first. |
| `SystematicFactorPod.draft` | 76, 90 | `to_numpy` dtype `None`: the model's alpha frame is float64. |
| `select_book` | 5 | `.astype(None)` for `.astype("float64")`: pandas resolves dtype `None` to float64. Same values, dtypes and errors (checked on int, bool, numeric-string, `None`-holding and float32 frames, and a non-numeric string). |
| `merge_ic` | 13 | the same `.astype(None)` mutant. |
| `SignalJournal.from_dict` | 5 | the same `.astype(None)` mutant; besides, the constructor casts every entry to float64 (`_clean_entry`). |
| `SignalJournal.from_dict` | 11 | `orient="INDEX"`: pandas lower-cases `orient`. |
| `SystematicFactorPod._ic_stats` | 37 | `to_dict("INDEX")`: pandas lower-cases `orient`. |
| `journal_fingerprint` | 4, 5, 6, 9, 10, 11 | `model_dump(mode=None / "XXjsonXX" / "JSON")`: pydantic treats any mode but `"json"` as python mode. The digest `json.dumps` the dump, and the python and JSON dumps of `AlphaMultiFactorConfig` and `FactorsConfig` serialise alike (checked in part 6: equal JSON). |
| `book_fingerprint` | 8, 9, 10 | the same `model_dump` mutants on `StatArbConfig`; equal JSON. |
| `sector_quotas` (run 2) | 39 | `total == 0 and target == 0` for `or`. Counts and caps are ≥ 0 (A9), so `total == 0` implies `target == 0`. With `target == 0` and `total > 0` (`n == 0`, or every cap 0) the mutant goes on, but every floor is 0 (by `n` or by the cap) and the loop adds nothing (`left == 0`): the same all-zero quotas. |
| `_group_of` | 9 | `... if (s in sectors.index) or True else None`: `Series.get` of a missing key returns `None`, the same value. |
| `_pick_side` | 73 | `len(kept) >= total` for `>`: with `len(kept) == total` the trim removes `order[:0]`, nothing. |
| `select_book` | 52, 57, 58 | `side >= 0`, `side <= 0`, `side < 1` for `> 0` / `< 0`: only side 0 differs, and a `PodBook` refuses zero weights, so a held name's side is ±1. |
| `select_book` | 76, 95 | `sign=2` / `-2` for `1` / `-1`: `_pick_side` uses `sign` only as a factor (`sign * e > 0`, `-sign * key[s]`): the same names and orders. |
| `SystematicFactorPod._ic_stats` | 86 | `used == 1.0` for `0.0` before setting reliability 0. With `used == 0` the mean is ≤ 0, so its t-stat is ≤ 0 or NaN, and `min(max(t / t_full, 0), 1)` already gives 0. `used == 1.0` needs every Spearman IC to equal 1, a constant series whose t-stat is NaN, so reliability is 0 either way. |
| `SystematicFactorPod.draft` | 12, 15 | `component_frame(view, config=None / omitted)`: the default is the view's `quant.alpha.multifactor`, which equals the pod's after the fingerprint check at the top of `draft`. |
| `SystematicFactorPod.draft` | 38, 41, 51, 53 | the model's `config=None` / omitted and `weights(view, None / omitted)`: both fall back to the same settings (`self.config or view.config...`). |
| `SystematicFactorPod.draft` | 40, 43 | the factor store dropped from `MultiFactorModel`: the pod calls `predict_components`, which never reads the store (only `predict` does). |
| `journal_ic_history` | 52 | `method` omitted: `ic_history`'s default is `"spearman"`. |
| `StatArbPod.draft` | 49 | `assert start is not None or start.day is not None` for `and`: reached only on the warm branch, where `cold` is false, so `start` and `start.day` are both set. |
| `_advance` | 69 | the re-selected pair's `LivePair(...)` without its p-value argument: the default is NaN, the value passed. |
| `_advance` | 133 | `lo = None` for `max(k - n, 0)`: `latest_zscore` uses only the last `n` values of the spread. |
| `_Panel.rows_before` | 5 | `searchsorted` without `"left"`: the default side is `"left"`. |
| `StatArbPod._replay` | 20–23, 25, 27–29 | the no-member branch's empty frame without its `DatetimeIndex`, its name or its dtype. With no column, `k` is 0 at every session, no formation runs and no pair exists: the same advances. The branch runs in `test_statarb_pod.py` (no members on the day). |
| `StatArbPod._replay` | 34 | `if len(returns.columns) or True`: `member_sectors(view, [])` returns an empty series without raising; with no columns no pair forms. |
| `StatArbPod._replay` | 40 | `pd.Series(dtype=None)` for `dtype="object"`: an empty series; no symbol is ever looked up in it. |

## Tests added from the survivors (all pass on the final code)
- Part 6 (step 2): `test_systematic_edges.py` (21 tests) and `test_statarb_edges.py` (20 tests); what they pin is in the worklog, chat 5.
- Part 7 (steps 3–4), 6 new tests and 2 strengthened:
  - `test_systematic_edges.py::test_a_negative_cap_is_refused` (A9);
  - `::test_the_journal_s_labels_are_dated_on_the_run_s_calendar` (`journal_ic_history` m2);
  - `::test_the_trailing_ic_is_dated_on_the_run_s_calendar` (`_ic_stats` m32);
  - `::test_a_view_with_other_scoring_settings_is_refused_with_the_rule` now matches the whole message (`draft` m5);
  - `test_statarb_edges.py::test_the_pod_counts_its_sessions_on_the_run_s_calendar` (`StatArbPod.draft` m12);
  - `::test_the_pod_reads_formation_rows_before_its_first_replayed_session` (`_replay` m10);
  - `::test_a_restored_book_that_never_formed_reports_no_formation` (`_details` m47);
  - `::test_the_retest_runs_on_exactly_formation_rows_and_needs_both_legs` adds a one-name panel (`_test_pvalue` m5).
