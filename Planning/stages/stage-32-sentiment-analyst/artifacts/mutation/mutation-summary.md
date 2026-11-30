# Stage 32 — mutation testing (parts 4–6)

**Result on the final code: 1,389 of 1,466 mutants killed (94.7%).** The 77 left: 59 equivalent, 2 equivalent in practice, 16 in Stage 12's own functions (recorded in the Backlog). No survivor is an untested edge of Stage 32's code. Killed among the mutants that can be killed: 1,389 of 1,405 (98.9%).

## Setup
- mutmut 3.8.1 as a throwaway tool on a scratch copy of the worktree (`$TMPDIR/s32/mutcopy`), [mutmut-setup.cfg](mutmut-setup.cfg) as its `setup.cfg`; run with the worktree's Python and `PYTHONPATH=<copy>/mutants/src:$TMPDIR/s31/mutlib` (mutmut and its dependencies installed `--target` there in Stage 31).
- Mutated: `src/atlas/agents/tools/sentiment_tools.py`, `src/atlas/agents/research/sentiment.py`, `src/atlas/data/sentiment/aggregate.py` (the whole file; Stage 32 changed `decayed_sentiment`, `_chosen`, `_aggregate`, `detail`).
- Tests: `test_sentiment.py`, `test_sentiment_tools.py`, `test_sentiment_tools_pit.py`, `test_sentiment_config.py`, `tests/unit/data/sentiment` (the live test deselected).
- mutmut's forked workers end with SIGTRAP ("suspicious") on this Mac whenever the tests pass, so every mutant mutmut did not kill was re-run in a plain process by [classify.sh](classify.sh) (run it with `bash`: it uses `export -f`). Exit 1 = killed, 0 = survived.

## Run 1 (part 4, after the re-audit fixes R1–R5; [mutmut-run.txt](mutmut-run.txt), [mutmut-results.txt](mutmut-results.txt))
- 1,456 mutants: 1,322 killed, 2 survived, 132 suspicious. The 134 not killed re-run ([classify-log-1.txt](classify-log-1.txt)): 9 killed, **125 survived** ([survivors-after-classify.txt](survivors-after-classify.txt)).
- Each survivor's diff read ([survivor-diffs-1.txt](survivor-diffs-1.txt)) and classified in part 5 ([survivors-classified-1.tsv](survivors-classified-1.tsv)): equivalent 53, equivalent in practice 2, removed code 4 (R10), gap 48 (tests added, R11), Stage 12 gap 16 (Backlog, R12), defect 2 (`_band`, fixed test-first, R9).

## Run 2 (part 5, on the code after R9–R11; [mutmut-run-2.txt](mutmut-run-2.txt), [mutmut-results-2.txt](mutmut-results-2.txt))
- 1,466 mutants (the new `_band` and `detail` change the count): mutmut killed 1,375, 7 survived, 81 suspicious, 3 timed out.
- The 3 timeouts (`_band` 18, 19, 33: `low = 1`, `low -= 1`, `high += 1`) make the walk-in loop never end: a run that never ends fails, so they count as killed.
- The 88 others re-run ([classify-log-2.txt](classify-log-2.txt)): 9 killed, **79 survived**. Run 2: 1,387 of 1,466 killed (94.6%).

## Classification of the run-2 survivors (part 6; [final-survivors-classified.tsv](final-survivors-classified.tsv))
- Diffs: [survivor-diffs-2.txt](survivor-diffs-2.txt). Each was matched to a run-1 row by its function and its changed lines (not by number). 72 match a run-1 row; 7 are new mutants of the rewritten `_band`.
- **`Sentiment.daily` 46** (`points[0]` → `points[1]` in the news read's start) was a run-1 gap whose part 5 test, `test_every_session_of_the_history_is_that_days_baseline`, did not kill it. Why: the window lost is `[cutoff₀ − 14 d, cutoff₁ − 14 d − 48 h)`, empty unless the oldest session is followed by a gap longer than the 48 h de-duplication margin. On the test's as-of (2024-06-03) the oldest session is a Thursday. The test now also runs on 2024-06-04, whose oldest session is Friday 2024-01-26: the article of Friday 2024-01-12 then falls in the lost window. **Killed** ([classify-log-3.txt](classify-log-3.txt), failing test `[day1]`).
- **`_band` 5** (`<=` → `<` in `inside`): differs only on an exact float tie, `|cents/100 − baseline| == band + SCORE_SLACK`. Such ties exist: with band 0.3 the float baseline −0.800000001 is exactly `0.3 + SCORE_SLACK` below the cent −0.50 (the test finds such baselines with `math.nextafter`). New test `test_a_band_end_exactly_on_the_slack_is_named`: at a tie the validator accepts the cent, so the message must name it. **Killed** ([classify-log-3.txt](classify-log-3.txt)).
- **`_band` 11, 14, 15, 25, 28, 29: equivalent.** 11 and 25 start the walk from `×101` instead of `×100`: further out (the walk comes in to the same cent) or, for `0 ≤ b − band ≤ 0.99` (resp. `−0.99 ≤ b + band ≤ 0`), at most at the first inside cent. 14, 15, 28, 29 change the guard `low/100 < b` (`high/100 > b`), which is never what stops the walk: for a band ≥ 0.01 the cent next to the baseline is inside, so the walk stops on an inside cent first. Checked by brute force: [band_equivalence_check.py](band_equivalence_check.py) → [band-equivalence-check.txt](band-equivalence-check.txt), 125,006 (baseline, band) cases (bands 0.01–2, every cent, 2,000 random baselines, every exact tie), no difference from `_band` for any of the six.
- The other 71 keep their run-1 class and reason (the TSV's "run-1 match" column names the run-1 mutant): equivalent 53, equivalent in practice 2, Stage 12 gap 16. With the six `_band` mutants: equivalent 59.

## Final count
| | mutants |
|---|---|
| total | 1,466 |
| killed by mutmut | 1,375 |
| timed out (endless loop, killed) | 3 |
| killed in the plain-process re-run (run 2) | 9 |
| killed by the part 6 tests | 2 |
| **killed** | **1,389 (94.7%)** |
| equivalent | 59 |
| equivalent in practice (`percentile_bounds` 7, 16: 6 vs 7 rounding places, visible only for an `extreme_percentile` of 8+ significant digits) | 2 |
| Stage 12 gaps (`_as_of`, `_scored`, `daily`; Backlog "Stage 32 → 12") | 16 |
